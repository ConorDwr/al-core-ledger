"""
Audits the applications and users collections in Firestore.

Checks every application for:
  - a borrower_id that is a real Firebase Auth UID
  - a matching users/{uid} profile document
  - a valid status
  - the canonical snake_case application fields, with numbers stored as numbers

Checks every users document for the agreed profile fields.

Run (read-only):
    python audit_data.py

This script is read-only and never modifies Firestore.
"""
import os

import firebase_admin
from firebase_admin import auth, credentials, firestore

CRED_PATH = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "serviceAccountKey.json")

ALLOWED_STATUSES = [
    "Draft",
    "Applied",
    "AI Deliberating",
    "AI Deliberation Failed",
    "AI Deliberated",
    "Underwriter Approved",
    "Conditionally Approved",
    "Declined",
    "Funded",
    "Closed",
]

APP_FIELDS = [
    "borrower_id", "created_at", "status", "applicant_name",
    "requested_loan_amount", "interest_rate", "term_years", "property_value",
    "property_address", "area", "property_type", "county", "property_size",
    "ber_rating", "number_of_bedrooms", "number_of_bathrooms", "area_grouped",
    "asking_price", "gross_annual_income", "existing_debt",
    "existing_monthly_debts", "deposit", "first_time_buyer",
]
NUMERIC_FIELDS = [
    "requested_loan_amount", "property_value", "property_size", "asking_price",
    "gross_annual_income", "existing_debt", "existing_monthly_debts",
    "deposit", "interest_rate", "term_years", "number_of_bedrooms",
    "number_of_bathrooms",
]
USER_FIELDS = [
    "full_name", "email", "phone", "address", "date_of_birth", "created_at",
    "updated_at", "consent_given", "consent_at",
]

_auth_cache = {}


def is_real_uid(uid):
    if not isinstance(uid, str) or not uid.strip():
        return False
    if uid not in _auth_cache:
        try:
            auth.get_user(uid)
            _auth_cache[uid] = True
        except (auth.UserNotFoundError, ValueError):
            _auth_cache[uid] = False
    return _auth_cache[uid]


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def main():
    # Read-only audit: production Firestore records are never changed.
    firebase_admin.initialize_app(credentials.Certificate(CRED_PATH))
    db = firestore.client()

    users = {d.id: d.to_dict() for d in db.collection("users").stream()}
    apps = list(db.collection("applications").stream())

    print(f"Found {len(apps)} applications and {len(users)} user profiles.\n")

    issue_count = 0
    print("APPLICATIONS")
    for doc in apps:
        d = doc.to_dict() or {}
        problems = []
        uid = d.get("borrower_id")

        if not isinstance(uid, str) or not uid.strip():
            problems.append("borrower_id is missing or empty")
        elif not is_real_uid(uid):
            problems.append(f"borrower_id '{uid}' is not a real Firebase Auth UID")
        elif uid not in users:
            problems.append("no users/{uid} profile document for this borrower")

        status = d.get("status")
        if status not in ALLOWED_STATUSES:
            problems.append(f"status '{status}' is not one of {ALLOWED_STATUSES}")

        missing = [f for f in APP_FIELDS if f not in d]
        if missing:
            problems.append("missing fields: " + ", ".join(missing))

        wrong = [f for f in NUMERIC_FIELDS if f in d and not is_number(d[f])]
        if wrong:
            problems.append("not stored as numbers: " + ", ".join(wrong))

        if problems:
            issue_count += 1
            print(f"  [{doc.id}] status={status}")
            for p in problems:
                print(f"      - {p}")
        else:
            print(f"  [{doc.id}] OK")

    print("\nUSER PROFILES")
    for uid, d in users.items():
        problems = []
        if not is_real_uid(uid):
            problems.append("document ID is not a real Firebase Auth UID")
        missing = [f for f in USER_FIELDS if f not in (d or {})]
        if missing:
            problems.append("missing fields: " + ", ".join(missing))
        if "role" in (d or {}):
            problems.append("contains a role field (roles belong in custom claims)")
        if problems:
            issue_count += 1
            print(f"  [{uid}] {d.get('email', '')}")
            for p in problems:
                print(f"      - {p}")
        else:
            print(f"  [{uid}] OK")

    print(f"\n{issue_count} documents with issues.")

    print("\nRead-only audit complete. No Firestore records were changed.")


if __name__ == "__main__":
    main()
