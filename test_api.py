"""
Tests the Core API (token verification and role checks) with real sign-ins.

Start the API first in another terminal:   python app.py
Then run:                                  python test_api.py

It signs in as the three test accounts through the Firebase Auth REST API, calls the
running API with each user's ID token, and saves the results to api_test_results.txt.
Test data is seeded with the Admin SDK and removed at the end.
"""
import datetime
import getpass
import json
import os
import sys

import firebase_admin
import requests
from firebase_admin import auth, credentials, firestore

CRED_PATH = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "serviceAccountKey.json")
API = os.environ.get("API_URL", "http://localhost:5000")
ACCOUNTS = {
    "borrower": "borrower@test.com",
    "broker": "broker@test.com",
    "underwriter": "underwriter@test.com",
}
TEMP_EMAIL = "api-test-new-user@test.com"
OTHER_BORROWER = "someone-else-uid"
OTHER_BROKER = "someone-else-broker"

PAYLOAD = {
    "applicant_name": "API Test Borrower",
    "gross_annual_income": 90000,
    "existing_debt": 0,
    "existing_monthly_debts": 0,
    "deposit": 100000,
    "property_value": 400000,
    "requested_loan_amount": 300000,
    "property_address": "1 Test Road, Cork",
    "area": "Ballincollig",
    "property_type": "Semi-D",
    "county": "Cork",
    "ber_rating": "C2",
    "number_of_bedrooms": 3,
    "number_of_bathrooms": 2,
    "property_size": 100,
    "area_grouped": "ballincollig-cork",
    "asking_price": 400000,
}

results = []


def sign_in(api_key, email, password):
    r = requests.post(
        f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={api_key}",
        json={"email": email, "password": password, "returnSecureToken": True}, timeout=20)
    if r.status_code != 200:
        sys.exit(f"Sign-in failed for {email}: {r.json().get('error', {}).get('message', r.text)}")
    d = r.json()
    return d["idToken"], d["localId"]


def call(method, path, token=None, **kwargs):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return requests.request(method, API + path, headers=headers, timeout=20, **kwargs)


def check(tc, desc, expected, resp, extra=True, note=""):
    status = resp.status_code if hasattr(resp, "status_code") else resp
    ok = status == expected and extra
    outcome = "PASS" if ok else "FAIL"
    line = f"{outcome}  {tc:<8} {desc:<64} expected HTTP {expected} got {status}{' ' + note if note and not ok else ''}"
    print(line)
    if status == 401:
        print(f"         API response: {resp.text}")
    results.append((outcome, line))


def main():
    try:
        requests.get(API + "/health", timeout=5)
    except requests.exceptions.ConnectionError:
        sys.exit(f"Cannot reach the API at {API}. Start it with: python app.py")

    api_key = os.environ.get("FIREBASE_API_KEY") or input("Firebase web apiKey: ").strip()
    password = os.environ.get("TEST_PASSWORD") or getpass.getpass("Password for the test accounts: ")

    firebase_admin.initialize_app(credentials.Certificate(CRED_PATH))
    db = firestore.client()

    tokens, uids = {}, {}
    for role, email in ACCOUNTS.items():
        tokens[role], uids[role] = sign_in(api_key, email, password)
    b, br, u = tokens["borrower"], tokens["broker"], tokens["underwriter"]

    seeded = ["api_test_assigned", "api_test_other"]
    created_id = None
    temp_uid = None
    try:
        db.collection("applications").document("api_test_assigned").set(
            {"borrower_id": OTHER_BORROWER, "broker_id": uids["broker"], "status": "Applied", "requested_loan_amount": 1})
        db.collection("applications").document("api_test_other").set(
            {"borrower_id": OTHER_BORROWER, "broker_id": OTHER_BROKER, "status": "Applied", "requested_loan_amount": 1})

        # --- tokens
        check("API-1", "No token", 401, call("GET", "/applications"))
        check("API-2", "Invalid token", 401, call("GET", "/applications", "not-a-real-token"))
        r = call("GET", "/me", b)
        check("API-3", "Borrower /me returns their role", 200, r, r.status_code == 200 and r.json().get("role") == "borrower")

        # --- creating applications
        r = call("POST", "/applications", b, json=PAYLOAD)
        check("API-4a", "Borrower creates a valid application", 201, r)
        if r.status_code == 201:
            created_id = r.json()["application_id"]
            doc = call("GET", f"/applications/{created_id}", b).json()
            check("API-4b", "Server sets borrower_id to the caller and status to Applied", 200,
                  200, doc.get("borrower_id") == uids["borrower"] and doc.get("status") == "Applied",
                  note=f"(borrower_id={doc.get('borrower_id')}, status={doc.get('status')})")
        missing = {k: v for k, v in PAYLOAD.items() if k != "requested_loan_amount"}
        check("API-5", "Missing required field", 400, call("POST", "/applications", b, json=missing))
        check("API-6", "Client sends a server-owned field (tx_hash)", 400, call("POST", "/applications", b, json={**PAYLOAD, "tx_hash": "0x1"}))
        check("API-6b", "Client cannot assign borrower_id", 400,
              call("POST", "/applications", b, json={**PAYLOAD, "borrower_id": "someone-else"}))
        check("API-7", "Number sent as text", 400, call("POST", "/applications", b, json={**PAYLOAD, "gross_annual_income": "abc"}))
        check("API-7b", "Legacy camelCase field is rejected", 400,
              call("POST", "/applications", b, json={**PAYLOAD, "loanAmount": 300000}))
        check("API-8", "Broker cannot create applications", 403, call("POST", "/applications", br, json=PAYLOAD))
        check("API-9", "Underwriter cannot create applications", 403, call("POST", "/applications", u, json=PAYLOAD))

        # --- reading as a borrower
        r = call("GET", "/applications", b)
        rows = r.json() if r.status_code == 200 else []
        check("API-10", "Borrower lists only their own applications", 200, r, all(x.get("borrower_id") == uids["borrower"] for x in rows))
        check("API-11", "Borrower reads someone else's application", 403, call("GET", "/applications/api_test_other", b))

        # --- reading as a broker
        r = call("GET", "/applications", br)
        rows = r.json() if r.status_code == 200 else []
        ids = [x["application_id"] for x in rows]
        check("API-12", "Broker lists only their assigned applications", 200, r,
              "api_test_assigned" in ids and "api_test_other" not in ids and all(x.get("broker_id") == uids["broker"] for x in rows))
        check("API-13a", "Broker reads an assigned application", 200, call("GET", "/applications/api_test_assigned", br))
        check("API-13b", "Broker reads an unassigned application", 403, call("GET", "/applications/api_test_other", br))

        # --- reading as an underwriter
        r = call("GET", "/applications", u)
        ids = [x["application_id"] for x in r.json()] if r.status_code == 200 else []
        check("API-14a", "Underwriter lists all applications", 200, r, "api_test_assigned" in ids and "api_test_other" in ids)
        check("API-14b", "Underwriter reads any application", 200, call("GET", "/applications/api_test_other", u))
        check("API-15", "Unknown application id", 404, call("GET", "/applications/does-not-exist", u))

        # --- new account without a role
        try:
            auth.delete_user(auth.get_user_by_email(TEMP_EMAIL).uid)
        except auth.UserNotFoundError:
            pass
        temp = auth.create_user(email=TEMP_EMAIL, password=password)
        temp_uid = temp.uid
        t_token, _ = sign_in(api_key, TEMP_EMAIL, password)
        check("API-16", "Account with no role cannot read applications", 403, call("GET", "/applications", t_token))
        r = call("POST", "/auth/register-borrower", t_token)
        claims = auth.get_user(temp_uid).custom_claims or {}
        check("API-17a", "register-borrower gives a new account the borrower role", 200, r,
              r.status_code == 200 and r.json().get("changed") is True and claims.get("role") == "borrower")
        t_token, _ = sign_in(api_key, TEMP_EMAIL, password)
        r = call("POST", "/auth/register-borrower", t_token)
        check("API-17b", "Calling it again changes nothing", 200, r, r.status_code == 200 and r.json().get("changed") is False)
        r = call("POST", "/auth/register-borrower", br)
        claims = auth.get_user(uids["broker"]).custom_claims or {}
        check("API-18", "A broker cannot turn themselves into a borrower", 200, r,
              r.status_code == 200 and r.json().get("changed") is False and claims.get("role") == "broker")
    finally:
        for doc_id in seeded + ([created_id] if created_id else []):
            db.collection("applications").document(doc_id).delete()
        if temp_uid:
            auth.delete_user(temp_uid)
        print("\nTest data removed.")

    passed = sum(1 for o, _ in results if o == "PASS")
    summary = f"\n{passed}/{len(results)} checks passed"
    print(summary)
    with open("api_test_results.txt", "w", encoding="utf-8") as f:
        f.write("Core API test (token verification and role checks)\n")
        f.write(f"Run: {datetime.datetime.now():%Y-%m-%d %H:%M}   API: {API}\n\n")
        for _, line in results:
            f.write(line + "\n")
        f.write(summary + "\n")
    print("Saved to api_test_results.txt")


if __name__ == "__main__":
    main()
