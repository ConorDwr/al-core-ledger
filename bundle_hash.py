"""Canonical JSON and SHA-256 hashing for the audit bundle."""
import hashlib
import json


def canonical_json(bundle: dict) -> bytes:
    """The same data always gives the same bytes: sorted keys, no spaces, UTF-8."""
    return json.dumps(bundle, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def audit_hash(bundle: dict) -> str:
    """SHA-256 of the canonical bundle as a 0x-prefixed 32-byte hex string (fits bytes32 on-chain)."""
    return "0x" + hashlib.sha256(canonical_json(bundle)).hexdigest()


if __name__ == "__main__":
    a = {"application_id": "sample-AL-1042", "valuation": 372000, "decision_outcome": "approved"}
    b = {"decision_outcome": "approved", "valuation": 372000, "application_id": "sample-AL-1042"}  # same data, different order
    c = {**a, "valuation": 472000}  # tampered

    assert audit_hash(a) == audit_hash(b), "key order must not change the hash"
    assert audit_hash(a) != audit_hash(c), "a changed value must change the hash"
    assert len(audit_hash(a)) == 66
    print("bundle_hash checks passed:", audit_hash(a))