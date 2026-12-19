"""Local/production blockchain settlement and audit routes for AL-Core."""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from flask import Blueprint, current_app, jsonify
from firebase_admin import firestore as fb_firestore
from web3 import Web3
from web3.exceptions import TransactionNotFound

from bundle_hash import audit_hash


def _json_safe(value):
    """Convert Firestore/Python values into stable JSON-compatible values."""
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.hex()
    return value

def _loan_terms(application):
    """Convert canonical snake_case loan fields into smart-contract units."""
    loan_amount = application.get("requested_loan_amount")
    interest_rate = application.get("interest_rate", 4.0)
    term_years = application.get("term_years", 30)

    if loan_amount is None:
        raise ValueError("Application is missing requested_loan_amount")

    principal_cents = int(round(float(loan_amount) * 100))
    apr_bps = int(round(float(interest_rate) * 100))
    term_months = int(round(float(term_years) * 12))

    if principal_cents <= 0 or not (1 <= apr_bps <= 10000) or term_months <= 0:
        raise ValueError("Loan principal, interest rate or term is outside contract limits")

    return principal_cents, apr_bps, term_months

def _settlement_eligibility_error(application):
    """Return an error for applications that cannot be settled."""
    if (
        application.get("sample_data") is True
        or application.get("sampleData") is True
    ):
        return "Sample applications cannot be settled on the blockchain"

    decision = application.get("decision")

    if (
        application.get("status") != "Underwriter Approved"
        or not isinstance(decision, dict)
        or decision.get("outcome") != "approved"
    ):
        return "Only outright underwriter-approved applications can be settled"

    return None

def register_blockchain_routes(app, db, require_auth, can_read):
    """Register settlement and audit endpoints on the existing Flask app."""
    bp = Blueprint("blockchain", __name__)

    def _config():
        rpc_url = os.environ.get("BLOCKCHAIN_RPC_URL", "http://127.0.0.1:8545")
        private_key = os.environ.get("BLOCKCHAIN_PRIVATE_KEY")
        recipient = os.environ.get("BLOCKCHAIN_RECIPIENT_ADDRESS")
        loan_address = os.environ.get("LOAN_NOTE_CONTRACT_ADDRESS")
        audit_address = os.environ.get("AUDIT_REGISTRY_CONTRACT_ADDRESS")
        network = os.environ.get("BLOCKCHAIN_NETWORK", "hardhat-local")
        if not all((private_key, recipient, loan_address, audit_address)):
            raise RuntimeError("Blockchain configuration is incomplete")

        w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 30}))
        if not w3.is_connected():
            raise RuntimeError("Blockchain RPC is unavailable")
        expected_chain_id = int(os.environ.get("BLOCKCHAIN_CHAIN_ID", "31337"))
        if w3.eth.chain_id != expected_chain_id:
            raise RuntimeError(
                f"Unexpected blockchain chain ID: {w3.eth.chain_id}; expected {expected_chain_id}"
            )

        account = w3.eth.account.from_key(private_key)
        recipient = Web3.to_checksum_address(recipient)
        loan_address = Web3.to_checksum_address(loan_address)
        audit_address = Web3.to_checksum_address(audit_address)
        root = Path(__file__).resolve().parent
        loan_artifact = root / "contract_abis" / "LoanNote.json"
        audit_artifact = root / "contract_abis" / "AuditRegistry.json"
        if not loan_artifact.is_file() or not audit_artifact.is_file():
            raise RuntimeError("Contract ABI files are missing; check the contract_abis folder")
        with loan_artifact.open(encoding="utf-8") as f:
            loan_abi = json.load(f)["abi"]
        with audit_artifact.open(encoding="utf-8") as f:
            audit_abi = json.load(f)["abi"]

        loan = w3.eth.contract(address=loan_address, abi=loan_abi)
        audit = w3.eth.contract(address=audit_address, abi=audit_abi)
        return w3, account, recipient, loan, audit, network

    def _send_and_wait(w3, account, contract_function):
        nonce = w3.eth.get_transaction_count(account.address, "pending")
        tx = contract_function.build_transaction({
            "from": account.address,
            "nonce": nonce,
            "chain_id": w3.eth.chain_id,
            "gasPrice": w3.eth.gas_price,
        })
        tx.setdefault("gas", int(w3.eth.estimate_gas(tx) * 1.20))
        signed = account.sign_transaction(tx)
        tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
        tx_hash_hex = tx_hash.hex()
        # Persisting the hash before waiting lets a later request resume receipt processing.
        return tx_hash_hex, w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)

    def _receipt_for(w3, tx_hash):
        try:
            return w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)
        except TransactionNotFound:
            raise RuntimeError("Previously submitted blockchain transaction was not found")

    def _block_timestamp(w3, block_number):
        block = w3.eth.get_block(block_number)
        return datetime.fromtimestamp(block.timestamp, tz=timezone.utc).isoformat()

    @bp.post("/applications/<app_id>/settle")
    @require_auth(roles=("underwriter",))
    def settle_application(app_id):
        ref = db.collection("applications").document(app_id)
        snap = ref.get()
        if not snap.exists:
            return jsonify({"error": "Application not found"}), 404
        application = snap.to_dict() or {}

        eligibility_error = _settlement_eligibility_error(application)

        if eligibility_error:
            status_code = 403 if (
                application.get("sample_data") is True
                or application.get("sampleData") is True
            ) else 409

            return jsonify({"error": eligibility_error}), status_code

        old_settlement = application.get("settlement") or {}
        old_status = old_settlement.get("status")
        if old_status == "settled":
            return jsonify({"application_id": app_id, "settlement": _json_safe(old_settlement), "audit_hash": old_settlement.get("audit_hash"), "message": "Application already settled"}), 200
        if old_status == "processing":
            return jsonify({"error": "Settlement is already processing; check again shortly"}), 409

        # Reuse the original bundle on retries so its fingerprint never changes.
        bundle = application.get("audit_bundle")
        if not isinstance(bundle, dict):
            bundle = {
                "schema_version": 1,
                "application_id": app_id,
                "application": _json_safe({
                    k: v for k, v in application.items()
                    if k not in ("settlement", "audit_bundle", "audit_hash")
                }),
                "ai_committee": _json_safe(application.get("ai_result") or {}),
                "valuation": _json_safe(application.get("valuation")),
                "underwriter_decision": _json_safe({
                    "decision": application.get("decision"),
                    "decision_by": application.get("decision_by"),
                    "decision_at": application.get("decision_at"),
                    "application_status": application.get("status"),
                }),
            }
        bundle = _json_safe(bundle)
        digest = application.get("audit_hash") or audit_hash(bundle)

        # Atomically claim settlement. Previously completed stages are retained for recovery.
        @fb_firestore.transactional
        def reserve(transaction):
            latest = ref.get(transaction=transaction)
            if not latest.exists:
                return "not_found"
            current = latest.to_dict() or {}
            eligibility_error = _settlement_eligibility_error(current)

            if eligibility_error:
                return "sample_data" if (
                    current.get("sample_data") is True
                    or current.get("sampleData") is True
                ) else "not_eligible"

            state = current.get("settlement") or {}
            if state.get("status") == "settled":
                return "settled"
            if state.get("status") == "processing":
                return "processing"
            transaction.update(ref, {
                "audit_bundle": bundle,
                "audit_hash": digest,
                "settlement.status": "processing",
                "settlement.started_at": __import__("firebase_admin").firestore.SERVER_TIMESTAMP,
            })
            return "reserved"

        result = reserve(db.transaction())
        if result == "sample_data":
            return jsonify({"error": "Sample applications cannot be settled on the blockchain"}), 403
        if result == "not_found":
            return jsonify({"error": "Application not found"}), 404
        if result == "not_eligible":
            return jsonify({"error": "Application is no longer eligible for settlement"}), 409
        if result == "processing":
            return jsonify({"error": "Settlement is already processing"}), 409
        if result == "settled":
            latest = ref.get().to_dict() or {}
            return jsonify({"application_id": app_id, "settlement": _json_safe(latest.get("settlement") or {}), "message": "Application already settled"}), 200

        try:
            w3, account, recipient, loan, audit, network = _config()
            state = (ref.get().to_dict() or {}).get("settlement") or {}
            application_id_hash = Web3.keccak(text=app_id)
            borrower_id_hash = Web3.keccak(text=str(application.get("borrower_id", "")))

            # Stage 1: mint once. A stored tx hash is resumed instead of minting again.
            token_id = state.get("token_id")
            loan_tx_hash = state.get("loan_note_tx_hash")
            if not token_id:
                principal_cents, apr_bps, term_months = _loan_terms(application)

                if loan_tx_hash:
                    receipt = _receipt_for(w3, loan_tx_hash)
                else:
                    nonce = w3.eth.get_transaction_count(account.address, "pending")
                    tx = loan.functions.mintLoan(
                        recipient, borrower_id_hash, principal_cents, apr_bps, term_months
                    ).build_transaction({
                        "from": account.address,
                        "nonce": nonce,
                        "chain_id": w3.eth.chain_id,
                        "gasPrice": w3.eth.gas_price,
                    })
                    tx.setdefault("gas", int(w3.eth.estimate_gas(tx) * 1.20))
                    signed = account.sign_transaction(tx)
                    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
                    loan_tx_hash = tx_hash.hex()
                    ref.update({"settlement.loan_note_tx_hash": loan_tx_hash})
                    receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)
                if receipt.status != 1:
                    raise RuntimeError("LoanNote mint transaction failed on-chain")
                events = loan.events.LoanMinted().process_receipt(receipt)
                if not events:
                    raise RuntimeError("LoanNote transaction succeeded but LoanMinted event was not found")
                token_id = int(events[0]["args"]["tokenId"])
                ref.update({
                    "settlement.status": "loan_minted",
                    "settlement.token_id": str(token_id),
                    "settlement.loan_note_tx_hash": loan_tx_hash,
                })

            # Stage 2: record audit hash. Check the registry first to make retries safe.
            state = (ref.get().to_dict() or {}).get("settlement") or {}
            audit_tx_hash = state.get("audit_tx_hash")
            if audit.functions.isRecorded(application_id_hash).call():
                record = audit.functions.getRecord(application_id_hash).call()
                if Web3.to_hex(record[0]).lower() != digest.lower():
                    raise RuntimeError("An audit record already exists on-chain with a different hash")
                audit_block_timestamp = int(record[1])
            else:
                if audit_tx_hash:
                    audit_receipt = _receipt_for(w3, audit_tx_hash)
                else:
                    nonce = w3.eth.get_transaction_count(account.address, "pending")
                    tx = audit.functions.record(application_id_hash, bytes.fromhex(digest[2:])).build_transaction({
                        "from": account.address,
                        "nonce": nonce,
                        "chain_id": w3.eth.chain_id,
                        "gasPrice": w3.eth.gas_price,
                    })
                    tx.setdefault("gas", int(w3.eth.estimate_gas(tx) * 1.20))
                    signed = account.sign_transaction(tx)
                    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
                    audit_tx_hash = tx_hash.hex()
                    ref.update({"settlement.audit_tx_hash": audit_tx_hash})
                    audit_receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)
                if audit_receipt.status != 1:
                    raise RuntimeError("AuditRegistry transaction failed on-chain")
                record = audit.functions.getRecord(application_id_hash).call()
                if Web3.to_hex(record[0]).lower() != digest.lower():
                    raise RuntimeError("On-chain audit hash does not match the saved bundle")
                audit_block_timestamp = int(record[1])

            audit_timestamp = datetime.fromtimestamp(audit_block_timestamp, tz=timezone.utc).isoformat()
            settlement = {
                "status": "settled",
                "token_id": str(token_id),
                "loan_note_tx_hash": loan_tx_hash,
                "audit_tx_hash": audit_tx_hash,
                "audit_hash": digest,
                "blockchain_timestamp": audit_timestamp,
                "network": network,
                "chain_id": w3.eth.chain_id,
                "loan_note_contract_address": loan.address,
                "audit_registry_contract_address": audit.address,
                "recipient_address": recipient,
            }
            ref.update({
                "settlement": settlement,
                "token_id": str(token_id),
                "tx_hash": loan_tx_hash,
                "audit_recorded_at": audit_timestamp,
            })
            return jsonify({
                "application_id": app_id,
                "settlement_status": "settled",
                "loan_token_id": str(token_id),
                "loan_note_tx_hash": loan_tx_hash,
                "audit_tx_hash": audit_tx_hash,
                "audit_hash": digest,
                "blockchain_timestamp": audit_timestamp,
                "network": network,
                "chain_id": w3.eth.chain_id,
                "loan_note_contract_address": loan.address,
                "audit_registry_contract_address": audit.address,
            }), 200

        except Exception as exc:
            current_app.logger.exception("Settlement failed for application %s", app_id)
            # Keep any already-mined stage data. A retry resumes from token/tx fields.
            ref.update({
                "settlement.status": "failed",
                "settlement.last_error": str(exc)[:500],
            })
            return jsonify({"error": "Settlement failed", "details": str(exc)}), 502

    @bp.get("/applications/<app_id>/audit")
    @require_auth(roles=("borrower", "broker", "underwriter"))
    def get_application_audit(app_id):
        ref = db.collection("applications").document(app_id)
        snap = ref.get()
        if not snap.exists:
            return jsonify({"error": "Application not found"}), 404
        application = snap.to_dict() or {}
        if not can_read(application):
            return jsonify({"error": "You cannot access this application"}), 403

        bundle = application.get("audit_bundle")
        digest = application.get("audit_hash")
        settlement = application.get("settlement") or {}
        if not isinstance(bundle, dict) or not digest:
            return jsonify({"error": "No audit bundle is available for this application"}), 404

        try:
            local_digest = audit_hash(bundle)
            w3, _account, _recipient, _loan, audit, network = _config()
            app_hash = Web3.keccak(text=app_id)
            recorded = audit.functions.isRecorded(app_hash).call()
            on_chain_hash = None
            on_chain_timestamp = None
            verified = False
            if recorded:
                record = audit.functions.getRecord(app_hash).call()
                on_chain_hash = Web3.to_hex(record[0])
                on_chain_timestamp = datetime.fromtimestamp(int(record[1]), tz=timezone.utc).isoformat()
                verified = (
                    local_digest.lower() == digest.lower()
                    and on_chain_hash.lower() == digest.lower()
                    and audit.functions.verify(app_hash, bytes.fromhex(digest[2:])).call()
                )
            return jsonify({
                "application_id": app_id,
                "audit_bundle": _json_safe(bundle),
                "audit_hash": digest,
                "local_hash": local_digest,
                "verification": {
                    "recorded_on_chain": recorded,
                    "verified": bool(verified),
                    "on_chain_hash": on_chain_hash,
                    "blockchain_timestamp": on_chain_timestamp,
                    "network": network,
                },
                "settlement": _json_safe(settlement),
            }), 200
        except Exception as exc:
            current_app.logger.exception("Audit verification failed for application %s", app_id)
            return jsonify({"error": "Unable to verify audit record", "details": str(exc)}), 502

    app.register_blueprint(bp)

