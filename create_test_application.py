"""Create one test application using the canonical AL-Core snake_case schema.

Set API_URL to a local or approved test deployment. This script does not initiate
payments or perform blockchain settlement.
"""
import getpass
import os
import requests

api_url = os.environ.get("API_URL", "http://127.0.0.1:5000").rstrip("/")
api_key = os.environ.get("FIREBASE_API_KEY") or input("Firebase Web API key: ").strip()
password = getpass.getpass("Test borrower password: ")

login = requests.post(
    f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={api_key}",
    json={
        "email": "borrower@test.com",
        "password": password,
        "returnSecureToken": True,
    },
    timeout=20,
)
login.raise_for_status()
token = login.json()["idToken"]

payload = {
    "applicant_name": "Test Borrower",
    "gross_annual_income": 90000,
    "existing_debt": 0,
    "existing_monthly_debts": 0,
    "deposit": 100000,
    "first_time_buyer": True,
    "property_address": "1 Test Road, Cork",
    "area": "Ballincollig",
    "county": "Cork",
    "property_type": "Semi-D",
    "property_size": 100,
    "ber_rating": "C2",
    "number_of_bedrooms": 3,
    "number_of_bathrooms": 2,
    "area_grouped": "ballincollig-cork",
    "asking_price": 400000,
    "property_value": 400000,
    "requested_loan_amount": 300000,
    "interest_rate": 4.0,
    "term_years": 30,
}

response = requests.post(
    f"{api_url}/applications",
    headers={"Authorization": f"Bearer {token}"},
    json=payload,
    timeout=30,
)

print("HTTP:", response.status_code)
try:
    result = response.json()
except ValueError:
    print(response.text)
    raise

print(result)
if response.status_code == 201:
    print("Created application:", result.get("application_id"))
