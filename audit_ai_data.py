import os

import firebase_admin
from firebase_admin import credentials, firestore

CRED_PATH = os.environ.get(
    "GOOGLE_APPLICATION_CREDENTIALS",
    "serviceAccountKey.json"
)

LEGACY_IDS = {
    "96z7NJ161Ns5mFTyPHIC",
    "AcxerH1435HaHw0Dyw9i",
    "eYGkGzyVG0wK50HIe9x5",
    "oA5WROHr3ucQdruMxxig",
    "zgUjrn2rYC4191QTUCeA",
}

REQUIRED_FIELDS = [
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

NUMERIC_FIELDS = [
    "gross_annual_income",
    "existing_monthly_debts",
    "deposit",
    "property_value",
    "requested_loan_amount",
    "number_of_bedrooms",
    "number_of_bathrooms",
    "property_size",
    "asking_price",
]


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def check_application(data):
    problems = []

    missing = [
        field for field in REQUIRED_FIELDS
        if field not in data
    ]

    if missing:
        problems.append(
            "Missing fields: " + ", ".join(missing)
        )

    wrong_types = [
        field for field in NUMERIC_FIELDS
        if field in data and not is_number(data[field])
    ]

    if wrong_types:
        problems.append(
            "Fields not stored as numbers: "
            + ", ".join(wrong_types)
        )

    if all(
        field in data and is_number(data[field])
        for field in ["property_value", "asking_price"]
    ):
        value = data["property_value"]
        asking = data["asking_price"]

        if value <= 0 or abs(value - asking) / value > 0.02:
            problems.append(
                "Property value and asking price differ by more than 2%"
            )

    if all(
        field in data and is_number(data[field])
        for field in [
            "deposit",
            "requested_loan_amount",
            "property_value",
        ]
    ):
        total = data["deposit"] + data["requested_loan_amount"]
        value = data["property_value"]

        if value <= 0 or abs(total - value) / value > 0.02:
            problems.append(
                "Deposit + loan amount differs from property value "
                "by more than 2%"
            )

    return problems


def main():
    firebase_admin.initialize_app(
        credentials.Certificate(CRED_PATH)
    )
    db = firestore.client()

    applications = list(
        db.collection("applications").stream()
    )

    print(f"Found {len(applications)} applications.\n")

    counts = {
        "valid": 0,
        "legacy": 0,
        "issues": 0,
    }

    for document in applications:
        app_id = document.id
        data = document.to_dict() or {}

        if app_id in LEGACY_IDS:
            counts["legacy"] += 1
            print(f"[{app_id}] LEGACY - skipped")
            continue

        problems = check_application(data)

        if problems:
            counts["issues"] += 1
            print(f"[{app_id}] NEEDS ATTENTION")

            for problem in problems:
                print(f"  - {problem}")
        else:
            counts["valid"] += 1
            print(f"[{app_id}] AI fields and financial checks OK")

    print("\n========== AUDIT SUMMARY ==========")
    print(f"Valid applications: {counts['valid']}")
    print(f"Legacy applications skipped: {counts['legacy']}")
    print(f"Applications needing attention: {counts['issues']}")
    print("\nRead-only audit. No Firestore data was changed.")


if __name__ == "__main__":
    main()
