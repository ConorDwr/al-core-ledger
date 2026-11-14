"""
Audits the applications and users collections in Firestore.

Checks every application for:
  - a borrowerId that is a real Firebase Auth UID
  - a matching users/{uid} profile document
  - a valid status
  - the fields AL-Web needs, with numbers stored as numbers

Checks every users document for the agreed profile fields.

Run (read-only):
    python audit_data.py

Remove applications whose borrowerId is empty or not a real Auth user
(for example the old test123 test data). Asks for confirmation first:
    python audit_data.py --delete-bad
"""
import argparse
import os

import firebase_admin
from firebase_admin import auth, credentials, firestore

CRED_PATH = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "serviceAccountKey.json")

STATUSES = ["Applied", "AI Deliberated", "Underwriter Approved", "Funded", "Closed"]
ALLOWED_STATUSES = STATUSES + ["Draft"]

APP_FIELDS = [
    "borrowerId", "createdAt", "status", "loanAmount", "propertyValue", "propertyAddress",
    "propertyType", "propertySize", "berRating", "askingPrice", "grossIncome",
    "existingDebt", "monthlyDebtRepayments", "deposit", "loanTerm",
]
NUMERIC_FIELDS = [
    "loanAmount", "propertyValue", "propertySize", "askingPrice", "grossIncome",
    "existingDebt", "monthlyDebtRepayments", "deposit", "loanTerm",
]
USER_FIELDS = [
    "fullName", "email", "phone", "address", "dateOfBirth", "createdAt",
    "updatedAt", "consentGiven", "consentAt",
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
    parser = argparse.ArgumentParser()
    parser.add_argument("--delete-bad", action="store_true",
                        help="delete applications with an empty or non-existent borrowerId")
    args = parser.parse_args()

    firebase_admin.initialize_app(credentials.Certificate(CRED_PATH))
    db = firestore.client()

    users = {d.id: d.to_dict() for d in db.collection("users").stream()}
    apps = list(db.collection("applications").stream())

    print(f"Found {len(apps)} applications and {len(users)} user profiles.\n")

    bad_ids = []
    issue_count = 0
    print("APPLICATIONS")
    for doc in apps:
        d = doc.to_dict() or {}
        problems = []
        uid = d.get("borrowerId")

        if not isinstance(uid, str) or not uid.strip():
            problems.append("borrowerId is missing or empty")
            bad_ids.append(doc.id)
        elif not is_real_uid(uid):
            problems.append(f"borrowerId '{uid}' is not a real Firebase Auth UID")
            bad_ids.append(doc.id)
        elif uid not in users:
            problems.append("no users/{uid} profile document for this borrower")

        status = d.get("status")
        if status not in ALLOWED_STATUSES:
            problems.append(f"status '{status}' is not one of {STATUSES}")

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

    if args.delete_bad:
        if not bad_ids:
            print("No applications with a bad borrowerId to delete.")
            return
        print("\nApplications that would be deleted:", ", ".join(bad_ids))
        if input("Type 'yes' to delete them: ").strip().lower() == "yes":
            for doc_id in bad_ids:
                db.collection("applications").document(doc_id).delete()
            print(f"Deleted {len(bad_ids)} applications.")
        else:
            print("Nothing deleted.")
    elif bad_ids:
        print("\nRun again with --delete-bad to remove the applications with a bad borrowerId.")


if __name__ == "__main__":
    main()
