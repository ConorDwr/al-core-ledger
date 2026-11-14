"""
Adds clearly marked SAMPLE applications to Firestore so AL-Web (and the security
rules) have realistic data to work with before AL-Mobile can submit applications.

Every sample document has sampleData: true and an ID starting with "sample-".
Running it again just overwrites the same documents.

    python seed_sample_data.py            # add / refresh the sample data
    python seed_sample_data.py --remove   # delete all sample data

Uses the three test accounts: borrower@test.com (owns every sample application),
webbroker@test.com and broker@test.com (assigned brokers).
"""
import argparse
import datetime
import os

import firebase_admin
from firebase_admin import auth, credentials, firestore

CRED_PATH = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "serviceAccountKey.json")

BORROWER_EMAIL = "borrower@test.com"
BROKER_A = "webbroker@test.com"
BROKER_B = "broker@test.com"

# ref, applicant, broker, county, area, type, beds, baths, size m2, ber, asking, value,
# loan, deposit, income, existing debt, monthly debt, term (years), first-time buyer, status, valuation, days ago
SAMPLES = [
    ("AL-1042", "Sarah Murphy", BROKER_A, "Cork", "Ballincollig", "Semi-detached House", 3, 2, 105, "C2",
     395000, 385000, 316000, 79000, 92000, 6000, 250, 30, True, "AI Deliberated", 372000, 9),
    ("AL-1043", "John Walsh", BROKER_A, "Cork", "Douglas", "Detached House", 4, 3, 160, "B3",
     585000, 585000, 468000, 117000, 140000, 12000, 400, 30, False, "Applied", None, 6),
    ("AL-1044", "Aoife Kelly", BROKER_A, "Limerick", "Castletroy", "Apartment", 2, 1, 68, "B2",
     245000, 245000, 220500, 24500, 62000, 0, 0, 35, True, "Underwriter Approved", 238000, 21),
    ("AL-1045", "Liam Byrne", BROKER_B, "Waterford", "Tramore", "Terraced House", 3, 2, 95, "D1",
     265000, 265000, 212000, 53000, 70000, 4500, 180, 30, False, "Applied", None, 3),
    ("AL-1046", "Emma O'Brien", BROKER_A, "Cork", "Carrigaline", "Semi-detached House", 3, 2, 110, "C1",
     365000, 365000, 292000, 73000, 98000, 0, 0, 30, True, "Funded", 358000, 45),
    ("AL-1047", "Declan Ryan", BROKER_B, "Galway", "Salthill", "Apartment", 2, 2, 74, "C3",
     310000, 310000, 248000, 62000, 78000, 3000, 120, 30, False, "Closed", 305000, 90),
]


def uid_for(email):
    return auth.get_user_by_email(email).uid


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--remove", action="store_true", help="delete all sample data")
    args = parser.parse_args()

    firebase_admin.initialize_app(credentials.Certificate(CRED_PATH))
    db = firestore.client()

    if args.remove:
        removed = 0
        for doc in db.collection("applications").where("sampleData", "==", True).stream():
            doc.reference.delete()
            removed += 1
        for doc in db.collection("users").where("sampleData", "==", True).stream():
            doc.reference.delete()
        print(f"Removed {removed} sample applications (and any sample profile).")
        return

    borrower_uid = uid_for(BORROWER_EMAIL)
    broker_uids = {BROKER_A: uid_for(BROKER_A), BROKER_B: uid_for(BROKER_B)}
    now = datetime.datetime.now(datetime.timezone.utc)

    # Profile for the test borrower, so applications have a matching users/{uid} document
    profile_ref = db.collection("users").document(borrower_uid)
    if not profile_ref.get().exists:
        profile_ref.set({
            "fullName": "Test Borrower", "email": BORROWER_EMAIL, "phone": "0830000000",
            "address": "1 Sample Street, Cork", "dateOfBirth": "1990-01-01",
            "createdAt": now, "updatedAt": now, "consentGiven": True, "consentAt": now,
            "sampleData": True,
        })
        print(f"Created sample profile users/{borrower_uid}")

    for (ref, name, broker, county, area, ptype, beds, baths, size, ber, asking, value, loan,
         deposit, income, debt, monthly, term, ftb, status, valuation, days_ago) in SAMPLES:
        doc = {
            "borrowerId": borrower_uid,
            "brokerId": broker_uids[broker],
            "applicantName": name,
            "referenceNumber": ref,
            "status": status,
            "firstTimeBuyer": ftb,
            "county": county,
            "area": area,
            "propertyAddress": f"{area}, Co. {county}",
            "propertyType": ptype,
            "bedrooms": beds,
            "bathrooms": baths,
            "propertySize": size,
            "berRating": ber,
            "askingPrice": asking,
            "propertyValue": value,
            "loanAmount": loan,
            "deposit": deposit,
            "grossIncome": income,
            "existingDebt": debt,
            "monthlyDebtRepayments": monthly,
            "loanTerm": term,
            "createdAt": now - datetime.timedelta(days=days_ago),
            "sampleData": True,
        }
        # Placeholder values the Core API will own later (shapes still to be agreed)
        if valuation is not None:
            doc["valuation"] = valuation
        if status in ("Underwriter Approved", "Funded", "Closed"):
            doc["decision"] = "Approve"

        db.collection("applications").document(f"sample-{ref}").set(doc)
        print(f"  {ref}  {name:<14} {status:<21} broker={broker}")

    print(f"\nAdded {len(SAMPLES)} sample applications (all owned by {BORROWER_EMAIL}).")
    print("Remove them later with: python seed_sample_data.py --remove")


if __name__ == "__main__":
    main()
