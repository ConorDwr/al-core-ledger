"""
Tests the PUBLISHED Firebase Storage rules with real sign-ins (Storage REST API).

    pip install requests
    python test_storage.py

Asks for the web apiKey and the test account password. If these checks pass but the
Android app still cannot upload, the problem is in the app (path, content type,
google-services.json or sign-in), not in Firebase.
"""
import base64
import getpass
import os
import sys
import urllib.parse
import uuid

import requests

BUCKET = os.environ.get("STORAGE_BUCKET", "agentic-lender-be30f.firebasestorage.app")
APPLICATION_ID = os.environ.get("TEST_APPLICATION_ID", "96z7NJ161Ns5mFTyPHIC")
ACCOUNTS = {"borrower": "borrower@test.com", "broker": "broker@test.com", "underwriter": "underwriter@test.com"}
# a valid 1x1 JPEG
JPEG = base64.b64decode("/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////2wBDAf//////////////////////////////////////////////////////////////////////////////////////wAARCAABAAEDASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAb/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFQEBAQAAAAAAAAAAAAAAAAAAAAX/xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oADAMBAAIRAxEAPwCdAB//2Q==")
results = []


def sign_in(api_key, email, password):
    r = requests.post(
        f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={api_key}",
        json={"email": email, "password": password, "returnSecureToken": True}, timeout=20)
    if r.status_code != 200:
        sys.exit(f"Sign-in failed for {email}: {r.json().get('error', {}).get('message', r.text)}")
    d = r.json()
    return d["idToken"], d["localId"]


def url(path):
    return f"https://firebasestorage.googleapis.com/v0/b/{BUCKET}/o"


def upload(path, token, content_type="image/jpeg", data=JPEG):
    headers = {"Content-Type": content_type}
    if token:
        headers["Authorization"] = f"Firebase {token}"
    return requests.post(url(path), params={"name": path}, headers=headers, data=data, timeout=30).status_code


def read(path, token):
    headers = {"Authorization": f"Firebase {token}"} if token else {}
    return requests.get(f"{url(path)}/{urllib.parse.quote(path, safe='')}", params={"alt": "media"},
                        headers=headers, timeout=30).status_code


def delete(path, token):
    return requests.delete(f"{url(path)}/{urllib.parse.quote(path, safe='')}",
                           headers={"Authorization": f"Firebase {token}"}, timeout=30).status_code


def check(tc, desc, expect_ok, status, ok_codes=(200, 204)):
    got = "ALLOW" if status in ok_codes else ("DENY" if status in (401, 403) else "ERROR")
    exp = "ALLOW" if expect_ok else "DENY"
    outcome = "PASS" if got == exp else "FAIL"
    line = f"{outcome}  {tc:<5} {desc:<62} expected {exp:<5} got {got:<5} (HTTP {status})"
    print(line)
    results.append(outcome)


def main():
    api_key = os.environ.get("FIREBASE_API_KEY") or input("Firebase web apiKey: ").strip()
    password = os.environ.get("TEST_PASSWORD") or getpass.getpass("Password for the test accounts: ")
    tokens, uids = {}, {}
    for role, email in ACCOUNTS.items():
        tokens[role], uids[role] = sign_in(api_key, email, password)
    b, br, u = tokens["borrower"], tokens["broker"], tokens["underwriter"]
    app = APPLICATION_ID
    run_id = uuid.uuid4().hex[:10]
    mine = f"documents/{uids['borrower']}/{app}/photoId_test_{run_id}.jpg"

    check("S1", "Borrower uploads a JPEG to their own application folder", True, upload(mine, b))
    check("S2", "Borrower uploads with a content type that is not JPEG or PDF", False,
          upload(f"documents/{uids['borrower']}/{app}/bad.txt", b, "text/plain", b"hello"))
    check("S3", "Borrower uploads into someone else's folder", False,
          upload(f"documents/{uids['broker']}/{app}/x.jpg", b))
    check("S4", "Broker uploads into the borrower's folder", False, upload(f"documents/{uids['borrower']}/{app}/y.jpg", br))
    check("S5", "Unauthenticated upload", False, upload(f"documents/{uids['borrower']}/{app}/z.jpg", None))
    check("S6", "Borrower reads their own file", True, read(mine, b))
    check("S7", "Unassigned broker cannot read the borrower's file", False, read(mine, br))
    check("S8", "Underwriter reads the borrower's file", True, read(mine, u))
    check("S9", "Unauthenticated read", False, read(mine, None))
    check("S10", "Borrower deletes their own file", True, delete(mine, b))

    print(f"\n{results.count('PASS')}/{len(results)} checks passed")


if __name__ == "__main__":
    main()
