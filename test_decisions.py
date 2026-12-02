"""
Tests the underwriter decision endpoint using the same Firebase test accounts
and Firestore project as test_api.py.

Start the API in another terminal:
    python app.py

Then run:
    python test_decisions.py

Uses the existing borrower, broker and underwriter test accounts.
The script seeds temporary applications and removes them at the end.
"""
import getpass
import os
import sys

import firebase_admin
import requests
from firebase_admin import credentials, firestore

CRED_PATH = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "serviceAccountKey.json")
API = os.environ.get("API_URL", "http://127.0.0.1:5000")
ACCOUNTS = {
    "borrower": "borrower@test.com",
    "broker": "broker@test.com",
    "underwriter": "underwriter@test.com",
}

TEST_IDS = [
    "decision_test_approved",
    "decision_test_conditional",
    "decision_test_declined",
    "decision_test_wrong_status",
    "decision_test_validation",
]

results = []


def sign_in(api_key, email, password):
    response = requests.post(
        f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={api_key}",
        json={"email": email, "password": password, "returnSecureToken": True},
        timeout=20,
    )
    if response.status_code != 200:
        message = response.json().get("error", {}).get("message", response.text)
        sys.exit(f"Sign-in failed for {email}: {message}")
    data = response.json()
    return data["idToken"], data["localId"]


def call(method, path, token=None, **kwargs):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return requests.request(method, API + path, headers=headers, timeout=20, **kwargs)


def check(test_id, description, expected_status, response, condition=True):
    actual_status = response.status_code
    passed = actual_status == expected_status and condition
    result = "PASS" if passed else "FAIL"
    line = (
        f"{result}  {test_id:<8} {description:<66} "
        f"expected HTTP {expected_status} got {actual_status}"
    )
    print(line)
    if not passed:
        try:
            print("         Response:", response.text[:1000])
        except Exception:
            pass
    results.append((passed, line))


def main():
    try:
        health = requests.get(API + "/health", timeout=5)
        if health.status_code != 200:
            sys.exit(f"API health check failed: HTTP {health.status_code}")
    except requests.exceptions.ConnectionError:
        sys.exit(f"Cannot reach API at {API}. Start it with: python app.py")

    api_key = os.environ.get("FIREBASE_API_KEY") or input("Firebase web apiKey: ").strip()
    password = os.environ.get("TEST_PASSWORD") or getpass.getpass(
        "Password for the test accounts: "
    )

    if not firebase_admin._apps:
        firebase_admin.initialize_app(credentials.Certificate(CRED_PATH))
    db = firestore.client()

    tokens = {}
    uids = {}
    for role, email in ACCOUNTS.items():
        tokens[role], uids[role] = sign_in(api_key, email, password)

    borrower_token = tokens["borrower"]
    broker_token = tokens["broker"]
    underwriter_token = tokens["underwriter"]

    seeded_refs = [db.collection("applications").document(doc_id) for doc_id in TEST_IDS]

    try:
        # Start each test application in the state required by the endpoint.
        for ref in seeded_refs:
            ref.set({
                "borrower_id": "decision-test-borrower",
                "broker_id": uids["broker"],
                "status": "AI Deliberated",
                "requested_loan_amount": 100000,
            })

        wrong_status_ref = db.collection("applications").document(
            "decision_test_wrong_status"
        )
        wrong_status_ref.update({"status": "Applied"})

        base = "/applications/"

        # --- Role permissions
        check(
            "DEC-1",
            "Borrower cannot submit an underwriter decision",
            403,
            call(
                "POST",
                base + "decision_test_approved/decision",
                borrower_token,
                json={"outcome": "approved", "conditions": None},
            ),
        )
        check(
            "DEC-2",
            "Broker cannot submit an underwriter decision",
            403,
            call(
                "POST",
                base + "decision_test_approved/decision",
                broker_token,
                json={"outcome": "approved", "conditions": None},
            ),
        )

        # --- Input validation
        check(
            "DEC-3",
            "Invalid decision outcome is rejected",
            400,
            call(
                "POST",
                base + "decision_test_validation/decision",
                underwriter_token,
                json={"outcome": "maybe", "conditions": None},
            ),
        )
        check(
            "DEC-4",
            "Conditional approval without conditions is rejected",
            400,
            call(
                "POST",
                base + "decision_test_validation/decision",
                underwriter_token,
                json={"outcome": "conditionally_approved", "conditions": None},
            ),
        )
        check(
            "DEC-5",
            "Empty conditional approval description is rejected",
            400,
            call(
                "POST",
                base + "decision_test_validation/decision",
                underwriter_token,
                json={"outcome": "conditionally_approved", "conditions": "   "},
            ),
        )
        check(
            "DEC-6",
            "Conditions are rejected for outright approval",
            400,
            call(
                "POST",
                base + "decision_test_validation/decision",
                underwriter_token,
                json={"outcome": "approved", "conditions": "Not allowed here"},
            ),
        )

        # --- Application state and missing application
        check(
            "DEC-7",
            "Decision is blocked unless status is AI Deliberated",
            409,
            call(
                "POST",
                base + "decision_test_wrong_status/decision",
                underwriter_token,
                json={"outcome": "approved", "conditions": None},
            ),
        )
        check(
            "DEC-8",
            "Decision for an unknown application returns 404",
            404,
            call(
                "POST",
                base + "decision_test_does_not_exist/decision",
                underwriter_token,
                json={"outcome": "approved", "conditions": None},
            ),
        )

        # --- Successful outcomes
        response = call(
            "POST",
            base + "decision_test_approved/decision",
            underwriter_token,
            json={"outcome": "approved", "conditions": None},
        )
        check(
            "DEC-9",
            "Underwriter can approve an AI Deliberated application",
            200,
            response,
            response.status_code == 200
            and response.json().get("status") == "Underwriter Approved",
        )
        approved_doc = db.collection("applications").document(
            "decision_test_approved"
        ).get().to_dict() or {}
        approved_decision = approved_doc.get("decision", {})
        check(
            "DEC-10",
            "Approval stores outcome, underwriter UID and timestamp",
            200,
            response,
            approved_decision.get("outcome") == "approved"
            and approved_doc.get("decision_by") == uids["underwriter"]
            and approved_doc.get("decision_at") is not None,
        )

        response = call(
            "POST",
            base + "decision_test_conditional/decision",
            underwriter_token,
            json={
                "outcome": "conditionally_approved",
                "conditions": "Provide updated proof of income",
            },
        )
        check(
            "DEC-11",
            "Underwriter can conditionally approve with a description",
            200,
            response,
            response.status_code == 200
            and response.json().get("status") == "Conditionally Approved"
            and response.json().get("decision", {}).get("conditions")
            == "Provide updated proof of income",
        )

        response = call(
            "POST",
            base + "decision_test_declined/decision",
            underwriter_token,
            json={"outcome": "declined", "conditions": None},
        )
        check(
            "DEC-12",
            "Underwriter can decline an AI Deliberated application",
            200,
            response,
            response.status_code == 200
            and response.json().get("status") == "Declined",
        )

    finally:
        for ref in seeded_refs:
            ref.delete()
        print("\nDecision test applications removed.")

    passed = sum(1 for ok, _ in results if ok)
    summary = f"\n{passed}/{len(results)} checks passed"
    print(summary)

    with open("decision_test_results.txt", "w", encoding="utf-8") as output:
        output.write("Underwriter decision endpoint test results\n\n")
        for _, line in results:
            output.write(line + "\n")
        output.write(summary + "\n")
    print("Saved to decision_test_results.txt")


if __name__ == "__main__":
    main()
