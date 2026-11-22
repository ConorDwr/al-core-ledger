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

import firebase_admin
from firebase_admin import auth, credentials, firestore
from flask import Flask, g, jsonify, request
from flask_cors import CORS

CRED_PATH = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "serviceAccountKey.json")
firebase_admin.initialize_app(credentials.Certificate(CRED_PATH))
db = firestore.client()

app = Flask(__name__)
CORS(app)

ALL_ROLES = ("borrower", "broker", "underwriter")

# Fields every new application must contain (the schema agreed with AL-Web).
REQUIRED_FIELDS = [
    "loanAmount", "propertyValue", "propertyAddress", "propertyType", "propertySize",
    "berRating", "askingPrice", "grossIncome", "existingDebt", "monthlyDebtRepayments",
    "deposit", "loanTerm",
]
NUMERIC_FIELDS = [
    "loanAmount", "propertyValue", "propertySize", "askingPrice", "grossIncome",
    "existingDebt", "monthlyDebtRepayments", "deposit", "loanTerm",
]
# Fields only the server may set. Clients that send them get a 400.
PROTECTED_FIELDS = {"brokerId", "valuation", "aiResult", "decision", "tokenId", "txHash"}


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

    uid = g.user["uid"]
    application = dict(body)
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
