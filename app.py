"""
AL-Core API (Flask).

Every route except /health needs a Firebase ID token:
    Authorization: Bearer <ID token>
Roles (borrower, broker, underwriter) come from the custom claim in that token.

    401  missing, invalid or expired token
    403  signed in, but the role is not allowed for this route
"""
import os
from functools import wraps

import stripe
import requests

import firebase_admin
from firebase_admin import auth, credentials, firestore
from flask import Flask, g, jsonify, request
from flask_cors import CORS
from blockchain_routes import register_blockchain_routes

CRED_PATH = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "serviceAccountKey.json")
firebase_admin.initialize_app(credentials.Certificate(CRED_PATH))
db = firestore.client()

# AL-AI Engine configuration
AI_ENGINE_URL = os.environ.get("AI_ENGINE_URL", "").rstrip("/")
AI_ENGINE_TIMEOUT = 150

app = Flask(__name__)
CORS(app)

ALL_ROLES = ("borrower", "broker", "underwriter")

# Required application fields, following the AL-AI Engine schema.
REQUIRED_FIELDS = [
    "gross_annual_income",
    "existing_monthly_debts",
    "deposit",
    "property_value",
    "requested_loan_amount",
    "propertyAddress",
    "Property Type",
    "County",
    "BER Rating",
    "Number of Bedrooms",
    "Number of Bathrooms",
    "Floor Area (m2)",
    "Area_grouped",
    "asking_price",
]

# Fields that must contain numeric values.
NUMERIC_FIELDS = [
    "gross_annual_income",
    "existing_monthly_debts",
    "deposit",
    "property_value",
    "requested_loan_amount",
    "Number of Bedrooms",
    "Number of Bathrooms",
    "Floor Area (m2)",
    "asking_price",
]

# Fields that must contain text values.
STRING_FIELDS = [
    "propertyAddress",
    "Property Type",
    "County",
    "BER Rating",
    "Area_grouped",
]

OPTIONAL_NUMERIC_FIELDS = [
    "interest_rate",
    "term_years",
]

OPTIONAL_BOOLEAN_FIELDS = [
    "first_time_buyer",
]

# Fields only the server may set. Clients that send them get a 400.
PROTECTED_FIELDS = {
    "brokerId", "valuation", "aiResult", "decision", "decisionBy",
    "decisionAt", "tokenId", "txHash", "settlement", "auditBundle",
    "auditHash", "auditRecordedAt"
}


# ------------------------------------------------------------------ auth
def require_auth(roles=None):
    """Verify the Firebase ID token. If roles is given, the user's role must be one of them."""

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            header = request.headers.get("Authorization", "")
            if not header.startswith("Bearer "):
                return jsonify({"error": "Missing bearer token"}), 401
            try:
                decoded = auth.verify_id_token(header[7:].strip())
            except auth.ExpiredIdTokenError:
                return jsonify({"error": "Token expired"}), 401
            except Exception:
                return jsonify({"error": "Invalid token"}), 401

            role = decoded.get("role")
            if roles is not None and role not in roles:
                return jsonify({"error": "Your role is not allowed to do this"}), 403

            g.user = {"uid": decoded["uid"], "email": decoded.get("email"), "role": role}
            return fn(*args, **kwargs)

        return wrapper

    return decorator


# ------------------------------------------------------------------ helpers
def serialise(doc):
    data = doc.to_dict() or {}
    data["id"] = doc.id
    for key, value in data.items():
        if hasattr(value, "isoformat"):
            data[key] = value.isoformat()
    return data


def can_read(application):
    user = g.user
    if user["role"] == "underwriter":
        return True
    if user["role"] == "borrower":
        return application.get("borrowerId") == user["uid"]
    if user["role"] == "broker":
        return application.get("brokerId") == user["uid"]
    return False


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)

register_blockchain_routes(app, db, require_auth, can_read)


# ------------------------------------------------------------------ routes
@app.get("/health")
def health():
    return jsonify({"status": "ok"})


@app.get("/me")
@require_auth()
def me():
    """Who the API thinks you are. Useful for checking a token and role."""
    return jsonify(g.user)


@app.post("/auth/register-borrower")
@require_auth()
def register_borrower():
    """
    Called by AL-Mobile right after sign-up. Gives a new account the borrower role.
    Accounts that already have a role are left alone, so nobody can change their own role.
    The app must refresh its token afterwards: getIdToken(true).
    """
    if g.user["role"]:
        return jsonify({"role": g.user["role"], "changed": False})
    auth.set_custom_user_claims(g.user["uid"], {"role": "borrower"})
    return jsonify({"role": "borrower", "changed": True})


@app.post("/applications")
@require_auth(roles=("borrower",))
def create_application():
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not body:
        return jsonify({"error": "Request body must be a JSON object"}), 400

    blocked = sorted(PROTECTED_FIELDS & body.keys())
    if blocked:
        return jsonify({"error": "These fields are set by the server: " + ", ".join(blocked)}), 400

    missing = [f for f in REQUIRED_FIELDS if f not in body]
    if missing:
        return jsonify({"error": "Missing fields: " + ", ".join(missing)}), 400

    not_numbers = [f for f in NUMERIC_FIELDS if not is_number(body[f])]
    if not_numbers:
        return jsonify({"error": "These fields must be numbers: " + ", ".join(not_numbers)}), 400

    invalid_optional_numbers = [
        f for f in OPTIONAL_NUMERIC_FIELDS
        if f in body and not is_number(body[f])
    ]
    if invalid_optional_numbers:
        return jsonify({
            "error": "These optional fields must be numbers: "
            + ", ".join(invalid_optional_numbers)
        }), 400

    invalid_optional_booleans = [
        f for f in OPTIONAL_BOOLEAN_FIELDS
        if f in body and not isinstance(body[f], bool)
    ]
    if invalid_optional_booleans:
        return jsonify({
            "error": "These optional fields must be true or false: "
            + ", ".join(invalid_optional_booleans)
        }), 400

    not_strings = [
        f for f in STRING_FIELDS
        if not isinstance(body[f], str) or not body[f].strip()
    ]
    if not_strings:
        return jsonify({
            "error": "These fields must be non-empty strings: " + ", ".join(not_strings)
        }), 400

    property_value = body["property_value"]
    asking_price = body["asking_price"]
    deposit = body["deposit"]
    loan_amount = body["requested_loan_amount"]

    if property_value <= 0:
        return jsonify({"error": "property_value must be greater than zero"}), 400

    if abs(property_value - asking_price) / property_value > 0.02:
        return jsonify({
            "error": "property_value and asking_price must be within 2% of each other"
        }), 400

    if abs((deposit + loan_amount) - property_value) / property_value > 0.02:
        return jsonify({
            "error": "deposit and requested_loan_amount must total within 2% of property_value"
        }), 400

    uid = g.user["uid"]
    application = dict(body)
    application.setdefault("interest_rate", 4.0)
    application.setdefault("term_years", 30)
    application.setdefault("first_time_buyer", False)
    # The server decides who owns the application and where it starts, not the client.
    application["borrowerId"] = uid
    application["status"] = "Applied"
    application["createdAt"] = firestore.SERVER_TIMESTAMP

    if "applicantName" not in application:
        profile = db.collection("users").document(uid).get()
        if profile.exists and profile.to_dict().get("fullName"):
            application["applicantName"] = profile.to_dict()["fullName"]

    _, ref = db.collection("applications").add(application)
    return jsonify({"id": ref.id, "status": "Applied"}), 201


@app.get("/applications")
@require_auth(roles=ALL_ROLES)
def list_applications():
    role, uid = g.user["role"], g.user["uid"]
    col = db.collection("applications")
    if role == "borrower":
        query = col.where("borrowerId", "==", uid)
    elif role == "broker":
        query = col.where("brokerId", "==", uid)
    else:
        query = col
    return jsonify([serialise(d) for d in query.stream()])


@app.get("/applications/<app_id>")
@require_auth(roles=ALL_ROLES)
def get_application(app_id):
    doc = db.collection("applications").document(app_id).get()
    if not doc.exists:
        return jsonify({"error": "Application not found"}), 404
    if not can_read(doc.to_dict()):
        return jsonify({"error": "You cannot access this application"}), 403
    return jsonify(serialise(doc))


@app.post("/applications/<app_id>/decision")
@require_auth(roles=("underwriter",))
def submit_decision(app_id):
    """Record an underwriter decision, but only after AI deliberation is complete."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "Request body must be a JSON object"}), 400

    outcome = body.get("outcome")
    conditions = body.get("conditions")

    status_by_outcome = {
        "approved": "Underwriter Approved",
        "conditionally_approved": "Conditionally Approved",
        "declined": "Declined",
    }

    if outcome not in status_by_outcome:
        return jsonify({
            "error": "Invalid outcome. Choose approved, conditionally_approved or declined"
        }), 400

    if outcome == "conditionally_approved":
        if not isinstance(conditions, str) or not conditions.strip():
            return jsonify({
                "error": "A non-empty conditions description is required for conditional approval"
            }), 400
        conditions = conditions.strip()
    elif conditions is not None:
        return jsonify({
            "error": "Conditions must be null unless the outcome is conditionally_approved"
        }), 400

    application_ref = db.collection("applications").document(app_id)

    # Use a transaction so two requests cannot both decide the same application.
    @firestore.transactional
    def apply_decision(transaction):
        snapshot = application_ref.get(transaction=transaction)

        if not snapshot.exists:
            raise LookupError("Application not found")

        application = snapshot.to_dict() or {}
        if application.get("status") != "AI Deliberated":
            raise RuntimeError("Application must have status 'AI Deliberated' before a decision")

        transaction.update(application_ref, {
            "status": status_by_outcome[outcome],
            "decision": {
                "outcome": outcome,
                "conditions": conditions,
            },
            "decisionBy": g.user["uid"],
            "decisionAt": firestore.SERVER_TIMESTAMP,
        })

    try:
        apply_decision(db.transaction())
    except LookupError:
        return jsonify({"error": "Application not found"}), 404
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 409

    return jsonify({
        "id": app_id,
        "status": status_by_outcome[outcome],
        "decision": {
            "outcome": outcome,
            "conditions": conditions,
        },
        "message": "Decision recorded",
    }), 200

# ------------------------------------------------------------------ Stripe payments
@app.post("/payments/intent")
@require_auth(roles=("borrower",))
def create_payment_intent():
    """Create a €49 Stripe PaymentIntent for an application owned by the borrower."""

    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "Request body must be a JSON object"}), 400

    app_id = body.get("applicationId")
    if not isinstance(app_id, str) or not app_id.strip():
        return jsonify({"error": "applicationId is required"}), 400

    secret_key = os.environ.get("STRIPE_SECRET_KEY")
    if not secret_key:
        return jsonify({"error": "Payment service is not configured"}), 503

    uid = g.user["uid"]
    application_ref = db.collection("applications").document(app_id.strip())
    application_doc = application_ref.get()

    if not application_doc.exists:
        return jsonify({"error": "Application not found"}), 404

    application = application_doc.to_dict() or {}

    if application.get("borrowerId") != uid:
        return jsonify({"error": "You cannot pay for this application"}), 403

    payment = application.get("payment") or {}
    if payment.get("status") == "paid":
        return jsonify({"error": "This application has already been paid"}), 409

    try:
        stripe.api_key = secret_key

        intent = stripe.PaymentIntent.create(
            amount=4900,  # €49.00, enforced by the server
            currency="eur",
            automatic_payment_methods={"enabled": True},
            metadata={
                "applicationId": app_id.strip(),
                "borrowerId": uid,
            },
            idempotency_key=f"appraisal-{app_id.strip()}-{uid}",
        )

        application_ref.update({
            "payment": {
                "status": "pending",
                "amount": 4900,
                "currency": "eur",
                "paymentIntentId": intent.id,
            }
        })

        return jsonify({
            "clientSecret": intent.client_secret,
        }), 200

    except stripe.StripeError:
        app.logger.exception("Stripe payment intent creation failed")
        return jsonify({"error": "Unable to create payment"}), 502
    except Exception:
        app.logger.exception("Payment intent processing failed")
        return jsonify({"error": "Unable to process payment"}), 500

# ------------------------------------------------------------------ Stripe webhooks
@app.post("/webhooks/stripe")
def stripe_webhook():
    """Handle Stripe payment events and update the matching application."""

    webhook_secret = os.environ.get("STRIPE_WEBHOOK_SECRET")
    if not webhook_secret:
        return jsonify({"error": "Webhook is not configured"}), 503

    signature = request.headers.get("Stripe-Signature")
    if not signature:
        return jsonify({"error": "Missing Stripe signature"}), 400

    try:
        event = stripe.Webhook.construct_event(
            request.get_data(),
            signature,
            webhook_secret,
        )
    except (ValueError, stripe.SignatureVerificationError):
        return jsonify({"error": "Invalid webhook"}), 400

    if event["type"] != "payment_intent.succeeded":
        return jsonify({"received": True}), 200

    intent = event["data"]["object"]

    # Verify the payment details against the server-side fee.
    if intent.amount != 4900 or intent.currency != "eur":
        app.logger.warning("Stripe webhook received unexpected payment amount or currency")
        return jsonify({"error": "Unexpected payment details"}), 400

    metadata = intent.metadata
    app_id = metadata.applicationId
    borrower_id = metadata.borrowerId

    if not app_id or not borrower_id:
        app.logger.warning("Stripe webhook is missing application metadata")
        return jsonify({"error": "Missing payment metadata"}), 400

    application_ref = db.collection("applications").document(app_id)
    application_doc = application_ref.get()

    if not application_doc.exists:
        app.logger.warning("Stripe webhook references an unknown application")
        return jsonify({"error": "Application not found"}), 404

    application = application_doc.to_dict() or {}
    payment = application.get("payment") or {}

    # Ensure this is the exact PaymentIntent created for this application.
    if application.get("borrowerId") != borrower_id:
        return jsonify({"error": "Borrower mismatch"}), 400

    if payment.get("paymentIntentId") != intent.id:
        return jsonify({"error": "PaymentIntent mismatch"}), 400

    # Repeated delivery of the same successful event is safe.
    if payment.get("status") == "paid":
        return jsonify({"received": True}), 200

    application_ref.update({
        "payment.status": "paid",
        "payment.paidAt": firestore.SERVER_TIMESTAMP,
    })

    return jsonify({"received": True}), 200

# ------------------------------------------------------------------ AI deliberation
@app.post("/applications/<app_id>/deliberate")
@require_auth(roles=("underwriter",))
def deliberate_application(app_id):
    """Send an application to the AL-AI Engine for committee deliberation."""

    application_ref = db.collection("applications").document(app_id)

    # Reserve the application transactionally to prevent duplicate requests.
    transaction = db.transaction()

    @firestore.transactional
    def reserve_application(transaction):
        snapshot = application_ref.get(transaction=transaction)

        if not snapshot.exists:
            return "not_found"

        application = snapshot.to_dict() or {}

        if not can_read(application):
            return "forbidden"

        if application.get("status") not in (
            "Applied",
            "AI Deliberation Failed",
        ):
            return "already_processed"

        if application.get("aiResult"):
            return "already_processed"

        transaction.update(application_ref, {
            "status": "AI Deliberating",
            "aiDeliberationStartedAt": firestore.SERVER_TIMESTAMP,
        })

        return "reserved"

    reservation = reserve_application(transaction)

    if reservation == "not_found":
        return jsonify({"error": "Application not found"}), 404

    if reservation == "forbidden":
        return jsonify({"error": "You cannot access this application"}), 403

    if reservation == "already_processed":
        return jsonify({
            "error": "Application cannot be deliberated in its current state"
        }), 409

    if not AI_ENGINE_URL:
        application_ref.update({
            "status": "AI Deliberation Failed",
            "aiDeliberationError": "AI Engine is not configured",
        })
        return jsonify({"error": "AI Engine is not configured"}), 503

    # Retrieve the application data reserved above.
    application = application_ref.get().to_dict() or {}

    required_ai_fields = [
        "gross_annual_income",
        "existing_monthly_debts",
        "deposit",
        "property_value",
        "requested_loan_amount",
        "Property Type",
        "County",
        "BER Rating",
        "Number of Bedrooms",
        "Number of Bathrooms",
        "Floor Area (m2)",
        "Area_grouped",
        "asking_price",
    ]

    missing_fields = [
        field for field in required_ai_fields
        if field not in application or application[field] is None
    ]

    if missing_fields:
        application_ref.update({
            "status": "AI Deliberation Failed",
            "aiDeliberationError": "Missing required AI fields",
        })
        return jsonify({
            "error": "Application is missing required AI fields",
            "missingFields": missing_fields,
        }), 400

    # Use Ben's exact AI Engine field names.
    payload = {
        field: application[field]
        for field in required_ai_fields
    }

    # Include optional AI fields, using Ben's documented defaults.
    payload["interest_rate"] = application.get("interest_rate", 4.0)
    payload["term_years"] = application.get("term_years", 30)
    payload["first_time_buyer"] = application.get(
        "first_time_buyer", False
    )

    try:
        response = requests.post(
            f"{AI_ENGINE_URL}/committee",
            json=payload,
            timeout=AI_ENGINE_TIMEOUT,
        )

        if response.status_code != 200:
            app.logger.error(
                "AI Engine returned HTTP %s for application %s",
                response.status_code,
                app_id,
            )
            application_ref.update({
                "status": "AI Deliberation Failed",
                "aiDeliberationError": "AI Engine request failed",
            })
            return jsonify({
                "error": "AI Engine could not complete deliberation",
                "aiEngineStatus": response.status_code,
            }), 502

        ai_result = response.json()

        if not isinstance(ai_result, dict):
            raise ValueError("AI Engine returned an invalid response")

    except requests.exceptions.Timeout:
        app.logger.exception("AI Engine timed out for application %s", app_id)
        application_ref.update({
            "status": "AI Deliberation Failed",
            "aiDeliberationError": "AI Engine request timed out",
        })
        return jsonify({"error": "AI Engine request timed out"}), 504

    except requests.exceptions.RequestException:
        app.logger.exception("AI Engine request failed for %s", app_id)
        application_ref.update({
            "status": "AI Deliberation Failed",
            "aiDeliberationError": "Could not contact AI Engine",
        })
        return jsonify({"error": "Could not contact AI Engine"}), 502

    except (ValueError, requests.exceptions.JSONDecodeError):
        app.logger.exception("Invalid AI Engine response for %s", app_id)
        application_ref.update({
            "status": "AI Deliberation Failed",
            "aiDeliberationError": "Invalid AI Engine response",
        })
        return jsonify({"error": "AI Engine returned an invalid response"}), 502

    # Save the complete AI result. Do not rerun the committee once saved.
    update_data = {
        "aiResult": ai_result,
        "valuation": ai_result.get("valuation"),
        "aiDeliberatedAt": firestore.SERVER_TIMESTAMP,
        "status": "AI Deliberated",
    }

    application_ref.update(update_data)

    return jsonify({
        "id": app_id,
        "status": "AI Deliberated",
        "aiResult": ai_result,
    }), 200

# ------------------------------------------------------------------ JSON errors
@app.errorhandler(404)
def not_found(_):
    return jsonify({"error": "Not found"}), 404


@app.errorhandler(405)
def not_allowed(_):
    return jsonify({"error": "Method not allowed"}), 405


@app.errorhandler(500)
def server_error(_):
    return jsonify({"error": "Server error"}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", debug=True, port=5000)
