"""
Adds clearly marked SAMPLE applications to Firestore so AL-Web (and the security
rules) have realistic data to work with before AL-Mobile can submit applications.

Every sample document has sample_data: true and an ID starting with "sample-".
Running it again just overwrites the same documents.

    python seed_sample_data.py            # add / refresh the sample data
    python seed_sample_data.py --remove   # delete these six sample applications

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
    ("AL-1042", "Sarah Murphy", BROKER_A, "Cork", "Ballincollig", "Semi-D",
     3, 2, 105, "C2", 395000, 395000, 316000, 79000, 92000, 6000, 250,
     30, True, "Applied", 372000, 9),

    ("AL-1043", "John Walsh", BROKER_A, "Cork", "Douglas", "Detached",
     4, 3, 160, "B3", 585000, 585000, 468000, 117000, 140000, 12000, 400,
     30, False, "Applied", None, 6),

    ("AL-1044", "Aoife Kelly", BROKER_A, "Limerick", "Castletroy", "Apartment",
     2, 1, 68, "B2", 245000, 245000, 220500, 24500, 62000, 0, 0,
     35, True, "Underwriter Approved", 238000, 21),

    ("AL-1045", "Liam Byrne", BROKER_B, "Waterford", "Tramore", "Terrace",
     3, 2, 95, "D1", 265000, 265000, 212000, 53000, 70000, 4500, 180,
     30, False, "Conditionally Approved", None, 3),

    ("AL-1046", "Emma O'Brien", BROKER_A, "Cork", "Carrigaline", "Semi-D",
     3, 2, 110, "C1", 365000, 365000, 292000, 73000, 98000, 0, 0,
     30, True, "Declined", 358000, 45),

    ("AL-1047", "Declan Ryan", BROKER_B, "Galway", "Salthill", "Apartment",
     2, 2, 74, "C3", 310000, 310000, 248000, 62000, 52000, 30000, 1100,
     30, False, "Applied", 305000, 90),
]


def uid_for(email):
    return auth.get_user_by_email(email).uid


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--remove", action="store_true", help="delete the six applications created by this script")
    args = parser.parse_args()

    firebase_admin.initialize_app(credentials.Certificate(CRED_PATH))
    db = firestore.client()

    if args.remove:
        removed = 0
        for sample in SAMPLES:
            doc_id = f"sample-{sample[0]}"
            doc_ref = db.collection("applications").document(doc_id)

            if doc_ref.get().exists:
                doc_ref.delete()
                removed += 1

        print(f"Removed {removed} applications created by this sample script.")
        return

    borrower_uid = uid_for(BORROWER_EMAIL)
    broker_uids = {BROKER_A: uid_for(BROKER_A), BROKER_B: uid_for(BROKER_B)}
    now = datetime.datetime.now(datetime.timezone.utc)

    # Profile for the test borrower, so applications have a matching users/{uid} document
    profile_ref = db.collection("users").document(borrower_uid)
    if not profile_ref.get().exists:
        profile_ref.set({
            "full_name": "Test Borrower", "email": BORROWER_EMAIL, "phone": "0830000000",
            "address": "1 Sample Street, Cork", "date_of_birth": "1990-01-01",
            "created_at": now, "updated_at": now, "consent_given": True, "consent_at": now,
        })
        print(f"Created sample profile users/{borrower_uid}")

    for (ref, name, broker, county, area, ptype, beds, baths, size, ber, asking, value, loan,
         deposit, income, debt, monthly, term, ftb, status, valuation, days_ago) in SAMPLES:
        area_group = {
            "Ballincollig": "ballincollig-cork",
            "Douglas": "douglas-cork",
            "Castletroy": "castletroy-limerick",
            "Tramore": "tramore-waterford",
            "Carrigaline": "carrigaline-cork",
            "Salthill": "salthill-galway",
        }.get(area, "other")

        doc = {
            "borrower_id": borrower_uid,
            "broker_id": broker_uids[broker],
            "applicant_name": name,
            "reference_number": ref,
            "status": status,

            "gross_annual_income": income,
            "existing_debt": debt,
            "existing_monthly_debts": monthly,
            "deposit": deposit,
            "first_time_buyer": ftb,

            "property_address": f"{area}, Co. {county}",
            "area": area,
            "county": county,
            "property_type": ptype,
            "property_size": size,
            "ber_rating": ber,
            "number_of_bedrooms": beds,
            "number_of_bathrooms": baths,
            "area_grouped": area_group,
            "asking_price": asking,
            "property_value": value,

            "requested_loan_amount": loan,
            "interest_rate": 4.0,
            "term_years": term,

            "created_at": now - datetime.timedelta(days=days_ago),
            "updated_at": now - datetime.timedelta(days=days_ago),
            "sample_data": True,
        }

        # Synthetic valuations are explicitly marked as demonstration data.
        if valuation is not None:
            doc["valuation"] = valuation
            doc["demo_valuation"] = True

        # Demonstration decisions only — not genuine AI or underwriting outcomes.
        if ref == "AL-1044":
            doc["decision"] = {
                "outcome": "approved",
                "conditions": None,
            }
            doc["demo_decision"] = True

        elif ref == "AL-1045":
            doc["decision"] = {
                "outcome": "conditionally_approved",
                "conditions": "Provide evidence of additional savings before completion.",
            }
            doc["demo_decision"] = True

        elif ref == "AL-1046":
            doc["decision"] = {
                "outcome": "declined",
                "conditions": None,
            }
            doc["demo_decision"] = True

        db.collection("applications").document(f"sample-{ref}").set(doc)
        print(f"  {ref}  {name:<14} {status:<21} broker={broker}")

    print(f"\nAdded {len(SAMPLES)} sample applications (all owned by {BORROWER_EMAIL}).")
    print("Remove them later with: python seed_sample_data.py --remove")


if __name__ == "__main__":
    main()
