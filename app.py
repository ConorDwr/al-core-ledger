"""
AL-Core API (Flask).

Every route except /health needs a Firebase ID token:
    Authorization: Bearer <ID token>
Roles (borrower, broker, underwriter, admin) come from the custom claim in that token.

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
from flask_cors import CORS, cross_origin
from blockchain_routes import register_blockchain_routes

CRED_PATH = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "serviceAccountKey.json")
firebase_admin.initialize_app(credentials.Certificate(CRED_PATH))
db = firestore.client()

# AL-AI Engine configuration
AI_ENGINE_URL = os.environ.get("AI_ENGINE_URL", "").rstrip("/")
AI_ENGINE_TIMEOUT = 600

app = Flask(__name__)
CORS(app)

ALL_ROLES = ("borrower", "broker", "underwriter")
ADMIN_ROLES = ("borrower", "broker", "underwriter", "admin")
ADMIN_CORS_ORIGINS = [
    "http://localhost:5173",
    "https://al-web-drab.vercel.app",
]

# Required application fields, following SCHEMA.md and the AL-AI Engine contract.
REQUIRED_FIELDS = [
    "requested_loan_amount",
    "property_value",
    "property_address",
    "property_type",
    "property_size",
    "ber_rating",
    "asking_price",
    "gross_annual_income",
    "existing_debt",
    "existing_monthly_debts",
    "deposit",
    "term_years",
    "county",
    "area_grouped",
    "number_of_bedrooms",
    "number_of_bathrooms",
]

# Fields that must contain numeric values.
NUMERIC_FIELDS = [
    "requested_loan_amount",
    "property_value",
    "property_size",
    "asking_price",
    "gross_annual_income",
    "existing_debt",
    "existing_monthly_debts",
    "deposit",
    "term_years",
]

# Required text fields.
STRING_FIELDS = [
    "property_address",
    "property_type",
    "county",
    "ber_rating",
    "area_grouped",
]

OPTIONAL_NUMERIC_FIELDS = ["interest_rate"]

OPTIONAL_INTEGER_FIELDS = []

OPTIONAL_BOOLEAN_FIELDS = ["first_time_buyer"]

OPTIONAL_STRING_FIELDS = [
    "applicant_name",
    "reference_number",
    "area",
]

INTEGER_FIELDS = [
    "term_years",
    "number_of_bedrooms",
    "number_of_bathrooms",
]

# Fields only the server may set. Clients that send them get a 400.
PROTECTED_FIELDS = {
    "borrower_id",
    "broker_id",
    "status",
    "created_at",
    "updated_at",
    "ai_result",
    "ai_deliberated_at",
    "ai_deliberation_started_at",
    "ai_deliberation_error",
    "valuation",
    "decision",
    "decision_by",
    "decision_at",
    "token_id",
    "tx_hash",
    "audit_bundle",
    "audit_hash",
    "audit_recorded_at",
    "settlement",
    "payment",
    "sample_data",
    "demo_valuation",
    "demo_decision",
}

CLIENT_FIELDS = (
    set(REQUIRED_FIELDS)
    | set(STRING_FIELDS)
    | set(OPTIONAL_NUMERIC_FIELDS)
    | set(OPTIONAL_BOOLEAN_FIELDS)
    | set(OPTIONAL_STRING_FIELDS)
)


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
    """Return an application document with an application_id and ISO timestamps."""

    def convert(value):
        if isinstance(value, dict):
            return {key: convert(item) for key, item in value.items()}
        if isinstance(value, list):
            return [convert(item) for item in value]
        if hasattr(value, "isoformat"):
            return value.isoformat()
        return value

    data = convert(doc.to_dict() or {})
    data["application_id"] = doc.id
    return data


def can_read(application):
    user = g.user
    if user["role"] == "underwriter":
        return True
    if user["role"] == "borrower":
        return application.get("borrower_id") == user["uid"]
    if user["role"] == "broker":
        return application.get("broker_id") == user["uid"]
    return False


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def timestamp_to_iso(value):
    """Convert Firestore datetimes or Firebase Auth millisecond timestamps to ISO 8601."""
    if value is None:
        return None
    from datetime import datetime, timezone
    if isinstance(value, (int, float)):
        value = datetime.fromtimestamp(value / 1000, tz=timezone.utc)
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return None


def admin_user_payload(user):
    """Build the public, snake_case user representation returned to AL-Web."""
    profile_snapshot = db.collection("users").document(user.uid).get()
    profile = (profile_snapshot.to_dict() or {}) if profile_snapshot.exists else {}
    metadata = user.user_metadata
    claims = user.custom_claims or {}

    created_at = profile.get("created_at")
    if created_at is None:
        created_at = getattr(metadata, "creation_timestamp", None)
    last_sign_in_at = getattr(metadata, "last_sign_in_timestamp", None)

    return {
        "uid": user.uid,
        "email": user.email,
        "full_name": profile.get("full_name") or user.display_name,
        "role": claims.get("role"),
        "disabled": bool(user.disabled),
        "created_at": timestamp_to_iso(created_at),
        "last_sign_in_at": timestamp_to_iso(last_sign_in_at),
    }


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


@app.get("/admin/users")
@cross_origin(
    origins=ADMIN_CORS_ORIGINS,
    methods=["GET", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)
@require_auth(roles=("admin",))
def list_admin_users():
    """List Firebase Auth users, optionally filtered by their role claim."""
    role_filter = request.args.get("role")
    if role_filter is not None and role_filter not in ADMIN_ROLES:
        return jsonify({
            "error": "Invalid role filter. Choose borrower, broker, underwriter or admin"
        }), 400

    try:
        users = []
        for user in auth.list_users().iterate_all():
            user_role = (user.custom_claims or {}).get("role")
            if role_filter is None or user_role == role_filter:
                users.append(admin_user_payload(user))
        return jsonify(users), 200
    except Exception:
        app.logger.exception("Unable to list admin users")
        return jsonify({"error": "Unable to list users"}), 500


@app.patch("/admin/users/<uid>/status")
@cross_origin(
    origins=ADMIN_CORS_ORIGINS,
    methods=["PATCH", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)
@require_auth(roles=("admin",))
def update_admin_user_status(uid):
    """Enable or disable a Firebase user; admins cannot disable themselves."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get("disabled"), bool):
        return jsonify({"error": "Request body must contain a boolean 'disabled' field"}), 400

    disabled = body["disabled"]
    if disabled and uid == g.user["uid"]:
        return jsonify({"error": "You cannot deactivate your own account"}), 400

    try:
        updated_user = auth.update_user(uid, disabled=disabled)
        if disabled:
            auth.revoke_refresh_tokens(uid)
        return jsonify(admin_user_payload(updated_user)), 200
    except auth.UserNotFoundError:
        return jsonify({"error": "User not found"}), 404
    except Exception:
        app.logger.exception("Unable to update user status for uid %s", uid)
        return jsonify({"error": "Unable to update user status"}), 500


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

    body = dict(body)
    custom_id = body.pop("application_id", None) if "application_id" in body else None

    if custom_id is not None:
        if (
            not isinstance(custom_id, str)
            or not custom_id
            or custom_id.strip() != custom_id
            or len(custom_id) > 128
            or not all(c.isalnum() or c in "_-" for c in custom_id)
        ):
            return jsonify({"error": "Invalid application_id"}), 400

    blocked = sorted(PROTECTED_FIELDS & body.keys())
    if blocked:
        return jsonify({"error": "These fields are set by the server: " + ", ".join(blocked)}), 400

    unknown = sorted(set(body) - CLIENT_FIELDS)
    if unknown:
        return jsonify({"error": "Unknown application fields: " + ", ".join(unknown)}), 400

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

    invalid_integers = [
        f for f in INTEGER_FIELDS
        if not isinstance(body[f], int) or isinstance(body[f], bool)
    ]
    if invalid_integers:
        return jsonify({
            "error": "These fields must be integers: " + ", ".join(invalid_integers)
        }), 400

    invalid_optional_integers = [
        f for f in OPTIONAL_INTEGER_FIELDS
        if f in body and (not isinstance(body[f], int) or isinstance(body[f], bool))
    ]
    if invalid_optional_integers:
        return jsonify({
            "error": "These optional fields must be integers: "
            + ", ".join(invalid_optional_integers)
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

    invalid_optional_strings = [
        field for field in OPTIONAL_STRING_FIELDS
        if field in body and (
            not isinstance(body[field], str) or not body[field].strip()
        )
    ]
    if invalid_optional_strings:
        return jsonify({
            "error": "These optional fields must be non-empty strings: "
            + ", ".join(invalid_optional_strings)
        }), 400

    property_value = body["property_value"]
    asking_price = body["asking_price"]
    deposit = body["deposit"]
    loan_amount = body["requested_loan_amount"]

    if property_value <= 0:
        return jsonify({"error": "property_value must be greater than zero"}), 400

    non_negative_fields = [
        "gross_annual_income", "existing_debt", "existing_monthly_debts",
        "deposit", "requested_loan_amount", "asking_price",
        "number_of_bedrooms", "number_of_bathrooms", "property_size",
    ]
    negative_fields = [field for field in non_negative_fields if body[field] < 0]
    if negative_fields:
        return jsonify({
            "error": "These fields cannot be negative: " + ", ".join(negative_fields)
        }), 400

    interest_rate = body.get("interest_rate", 4.0)
    term_years = body.get("term_years", 30)
    if not 0 < interest_rate <= 100:
        return jsonify({"error": "interest_rate must be greater than 0 and at most 100"}), 400
    if term_years <= 0:
        return jsonify({"error": "term_years must be greater than zero"}), 400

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
    if "applicant_name" not in application:
        profile = db.collection("users").document(uid).get()
        if profile.exists and profile.to_dict().get("full_name"):
            application["applicant_name"] = profile.to_dict()["full_name"]

    if not isinstance(application.get("applicant_name"), str) or not application["applicant_name"].strip():
        return jsonify({"error": "applicant_name is required or must exist in the user profile"}), 400

    application.setdefault("interest_rate", 4.0)
    application.setdefault("term_years", 30)
    application.setdefault("first_time_buyer", False)
    # The server decides who owns the application and where it starts, not the client.
    application["borrower_id"] = uid
    application["broker_id"] = "LDRqeSgyDKT8aFFOTSbapvisSK22"
    application["status"] = "Applied"
    application["created_at"] = firestore.SERVER_TIMESTAMP

    applications = db.collection("applications")

    if custom_id is not None:
        ref = applications.document(custom_id)

        if ref.get().exists:
            return jsonify({"error": "Application ID already exists"}), 409

        ref.set(application)
    else:
        _, ref = applications.add(application)

    return jsonify({"application_id": ref.id, "status": "Applied"}), 201


@app.get("/applications")
@require_auth(roles=ALL_ROLES)
def list_applications():
    role, uid = g.user["role"], g.user["uid"]
    col = db.collection("applications")
    if role == "borrower":
        query = col.where("borrower_id", "==", uid)
    elif role == "broker":
        query = col.where("broker_id", "==", uid)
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
            "decision_by": g.user["uid"],
            "decision_at": firestore.SERVER_TIMESTAMP,
        })

    try:
        apply_decision(db.transaction())
    except LookupError:
        return jsonify({"error": "Application not found"}), 404
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 409

    return jsonify({
        "application_id": app_id,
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

    app_id = body.get("application_id")
    if not isinstance(app_id, str) or not app_id.strip():
        return jsonify({"error": "application_id is required"}), 400

    secret_key = os.environ.get("STRIPE_SECRET_KEY")
    if not secret_key:
        return jsonify({"error": "Payment service is not configured"}), 503

    uid = g.user["uid"]
    application_ref = db.collection("applications").document(app_id.strip())
    application_doc = application_ref.get()

    if not application_doc.exists:
        return jsonify({"error": "Application not found"}), 404

    application = application_doc.to_dict() or {}

    if application.get("borrower_id") != uid:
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
                "application_id": app_id.strip(),
                "borrower_id": uid,
            },
            idempotency_key=f"appraisal-{app_id.strip()}-{uid}",
        )

        application_ref.update({
            "payment": {
                "status": "pending",
                "amount": 4900,
                "currency": "eur",
                "payment_intent_id": intent.id,
            }
        })

        return jsonify({
            "client_secret": intent.client_secret,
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
    app_id = metadata.application_id
    borrower_id = metadata.borrower_id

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
    if application.get("borrower_id") != borrower_id:
        return jsonify({"error": "Borrower mismatch"}), 400

    if payment.get("payment_intent_id") != intent.id:
        return jsonify({"error": "PaymentIntent mismatch"}), 400

    # Repeated delivery of the same successful event is safe.
    if payment.get("status") == "paid":
        return jsonify({"received": True}), 200

    application_ref.update({
        "payment.status": "paid",
        "payment.paid_at": firestore.SERVER_TIMESTAMP,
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

        if application.get("ai_result"):
            return "already_processed"

        transaction.update(application_ref, {
            "status": "AI Deliberating",
            "ai_deliberation_started_at": firestore.SERVER_TIMESTAMP,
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
            "ai_deliberation_error": "AI Engine is not configured",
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
        "property_type",
        "county",
        "ber_rating",
        "number_of_bedrooms",
        "number_of_bathrooms",
        "property_size",
        "area_grouped",
        "asking_price",
    ]

    missing_fields = [
        field for field in required_ai_fields
        if field not in application or application[field] is None
    ]

    if missing_fields:
        application_ref.update({
            "status": "AI Deliberation Failed",
            "ai_deliberation_error": "Missing required AI fields",
        })
        return jsonify({
            "error": "Application is missing required AI fields",
            "missing_fields": missing_fields,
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
        app.logger.warning("AI Engine URL: %s/committee", AI_ENGINE_URL)
        app.logger.warning("AI payload fields: %s", sorted(payload.keys()))

        response = requests.post(
            f"{AI_ENGINE_URL}/committee",
            json=payload,
            timeout=AI_ENGINE_TIMEOUT,
        )

        app.logger.warning("AI response status: %s", response.status_code)
        app.logger.warning("AI response body: %s", response.text)

        if response.status_code != 200:
            app.logger.error(
                "AI Engine returned HTTP %s: %s",
                response.status_code,
                response.text
            )
            application_ref.update({
                "status": "AI Deliberation Failed",
                "ai_deliberation_error": "AI Engine request failed",
            })
            return jsonify({
                "error": "AI Engine could not complete deliberation",
                "ai_engine_status": response.status_code,
            }), 502

        ai_result = response.json()

        if not isinstance(ai_result, dict):
            raise ValueError("AI Engine returned an invalid response")

    except requests.exceptions.Timeout:
        app.logger.exception("AI Engine timed out for application %s", app_id)
        application_ref.update({
            "status": "AI Deliberation Failed",
            "ai_deliberation_error": "AI Engine request timed out",
        })
        return jsonify({"error": "AI Engine request timed out"}), 504

    except requests.exceptions.RequestException:
        app.logger.exception("AI Engine request failed for %s", app_id)
        application_ref.update({
            "status": "AI Deliberation Failed",
            "ai_deliberation_error": "Could not contact AI Engine",
        })
        return jsonify({"error": "Could not contact AI Engine"}), 502

    except (ValueError, requests.exceptions.JSONDecodeError):
        app.logger.exception("Invalid AI Engine response for %s", app_id)
        application_ref.update({
            "status": "AI Deliberation Failed",
            "ai_deliberation_error": "Invalid AI Engine response",
        })
        return jsonify({"error": "AI Engine returned an invalid response"}), 502

    # Save the complete AI result. Do not rerun the committee once saved.
    update_data = {
        "ai_result": ai_result,
        "valuation": ai_result.get("valuation"),
        "ai_deliberated_at": firestore.SERVER_TIMESTAMP,
        "status": "AI Deliberated",
    }

    application_ref.update(update_data)

    return jsonify({
        "application_id": app_id,
        "status": "AI Deliberated",
        "ai_result": ai_result,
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
