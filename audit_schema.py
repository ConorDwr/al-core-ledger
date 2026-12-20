"""Read-only audit for legacy field names in agreed AL-Core Firestore collections.

Run: python audit_schema.py
No Firestore documents are modified. audit_bundle internals are intentionally
excluded because their canonical structure is separately defined and hashed.
"""
import os
import firebase_admin
from firebase_admin import credentials, firestore

CRED_PATH = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "serviceAccountKey.json")

ROOT_LEGACY_FIELDS = {
    "applications": {
        "applicantName", "borrowerId", "brokerId", "referenceNumber",
        "firstTimeBuyer", "grossIncome", "grossAnnualIncome",
        "existingDebt", "monthlyDebtRepayments", "existingMonthlyDebts",
        "propertyValue", "loanAmount", "requestedLoanAmount",
        "propertyAddress", "propertyType", "berRating",
        "bedrooms", "bathrooms", "numberOfBedrooms", "numberOfBathrooms",
        "propertySize", "areaGrouped", "askingPrice", "interestRate",
        "loanTerm", "termYears", "createdAt", "updatedAt",
        "aiResult", "aiDeliberatedAt", "aiDeliberationStartedAt",
        "aiDeliberationError", "decisionBy", "decisionAt",
        "tokenId", "txHash", "auditBundle", "auditHash",
        "auditRecordedAt", "sampleData", "demoValuation", "demoDecision",
    },
    "users": {
        "fullName", "dateOfBirth", "consentGiven", "consentAt",
        "createdAt", "updatedAt",
    },
    "documents": {
        "applicationId", "borrowerId", "ownerId", "owner_id",
        "storagePath", "uploadedAt",
    },
    "messages": {
        "applicationId", "borrowerId", "ownerId", "owner_id",
        "senderId", "fromBorrower", "senderName", "sentAt",
    },
    "supportTickets": {
        "borrowerId", "ownerId", "owner_id", "reference",
        "referenceNumber", "replyEmail", "createdAt",
    },
    "reviews": {
        "borrowerId", "ownerId", "owner_id", "createdAt",
    },
    "brokerAssignments": {
        "borrowerId", "brokerId", "createdAt", "updatedAt",
    },
    "auditRecords": {
        "applicationId", "txHash", "auditHash", "recordedAt",
    },
}

NESTED_LEGACY_FIELDS = {
    "settlement": {
        "startedAt", "tokenId", "loanNoteTxHash", "auditTxHash",
        "auditHash", "blockchainTimestamp", "chainId",
        "loanNoteContractAddress", "auditRegistryContractAddress",
        "recipientAddress", "lastError",
    },
    "payment": {"paymentIntentId", "paidAt"},
}


def main():
    if not firebase_admin._apps:
        firebase_admin.initialize_app(credentials.Certificate(CRED_PATH))
    db = firestore.client()
    total = 0
    affected = 0

    for collection, legacy_fields in ROOT_LEGACY_FIELDS.items():
        docs = list(db.collection(collection).stream())
        total += len(docs)
        print(f"\n{collection}: {len(docs)} documents")
        for doc in docs:
            data = doc.to_dict() or {}
            found = sorted(set(data) & legacy_fields)
            if collection == "applications":
                for nested_name, nested_legacy in NESTED_LEGACY_FIELDS.items():
                    nested = data.get(nested_name)
                    if isinstance(nested, dict):
                        found.extend(f"{nested_name}.{key}" for key in sorted(set(nested) & nested_legacy))
            if found:
                affected += 1
                print(f"  {doc.id}: {', '.join(found)}")

    print(f"\nScanned {total} documents across {len(ROOT_LEGACY_FIELDS)} collections.")
    print(f"Documents containing known legacy aliases: {affected}.")
    print("Read-only audit complete; no Firestore data was changed.")


if __name__ == "__main__":
    main()
