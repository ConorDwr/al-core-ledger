# AL-Core Canonical Application Schema

**Schema version:** 1  
**Naming convention:** `snake_case` for all application, profile, nested object, API request and API response fields. Custom Firestore and Storage Rules helper functions also use `snake_case`.  
**Firestore collection:** `applications`  
**Application document ID:** Firestore-generated ID; exposed by the API as `application_id`.

All AL subsystems must use these exact field names. Do not send camelCase aliases, spaced field names, or duplicate versions of the same value.

## Application document

| Field | Type | Required on submission | Description |
|---|---|---:|---|
| `applicant_name` | string | Derived/optional in request | Applicant's full name; AL-Core falls back to `users/{borrower_id}.full_name` |
| `borrower_id` | string | Server-owned for API; required for direct Firestore create | Firebase Auth UID of applicant |
| `broker_id` | string or null | Server-owned | Assigned broker UID |
| `reference_number` | string | Optional | Human-readable application reference |
| `status` | string | Server-owned | Workflow status |
| `gross_annual_income` | number | Yes | Annual gross income |
| `existing_debt` | number | Yes | Total outstanding existing debt |
| `existing_monthly_debts` | number | Yes | Total monthly repayments on existing debt |
| `deposit` | number | Yes | Applicant's available deposit |
| `first_time_buyer` | boolean | Optional; defaults to `false` | First-time buyer indicator |
| `property_address` | string | Yes | Property address |
| `area` | string | Yes | Locality/area |
| `county` | string | Yes | County |
| `property_type` | string | Yes | Property type |
| `property_size` | number | Yes | Floor area in square metres |
| `ber_rating` | string | Yes | BER rating |
| `number_of_bedrooms` | integer | Yes | Bedroom count |
| `number_of_bathrooms` | integer | Yes | Bathroom count |
| `area_grouped` | string | Yes | Normalised geographic group used by the AI model |
| `asking_price` | number | Yes | Property asking price in EUR |
| `property_value` | number | Yes | Property value / valuation basis in EUR |
| `requested_loan_amount` | number | Yes | Requested loan principal in EUR |
| `interest_rate` | number | Optional; defaults to `4.0` | Annual interest rate in percent |
| `term_years` | integer | Optional; defaults to `30` | Loan term in years |
| `created_at` | Firestore timestamp | Server-owned for API | Creation time |
| `updated_at` | Firestore timestamp | Optional | Last update time |
| `sample_data` | boolean | Server/demo only | Marks a seeded sample record; sample records cannot be settled |
| `demo_valuation` | boolean | Demo only | Identifies a synthetic demonstration valuation |
| `demo_decision` | boolean | Demo only | Identifies a demonstration decision, not a genuine underwriting decision |

### Financial validation

- `property_value` must be greater than zero.
- `asking_price` must be within 2% of `property_value`.
- `deposit + requested_loan_amount` must be within 2% of `property_value`.
- `existing_debt` and `existing_monthly_debts` are separate values and must not be interchanged.
- Monetary values are represented in EUR as numeric values, not formatted strings.

## Workflow fields

| Field | Type | Description |
|---|---|---|
| `ai_result` | object | Complete AI committee response |
| `ai_deliberated_at` | timestamp | Successful AI deliberation time |
| `ai_deliberation_started_at` | timestamp | Time the AI request was reserved |
| `ai_deliberation_error` | string | Error summary when deliberation fails |
| `valuation` | number or object | Valuation returned by the AI process; exact response shape must be agreed with AL-AI |
| `decision` | object | Underwriter decision |
| `decision.outcome` | string | `approved`, `conditionally_approved`, or `declined` |
| `decision.conditions` | string or null | Required for conditional approval; null otherwise |
| `decision_by` | string | Underwriter Firebase UID |
| `decision_at` | timestamp | Decision time |

## Settlement and audit fields

| Field | Type | Description |
|---|---|---|
| `token_id` | string | Minted LoanNote token ID |
| `tx_hash` | string | LoanNote mint transaction hash |
| `audit_bundle` | object | Canonical snapshot used to calculate the audit digest |
| `audit_hash` | string | `0x`-prefixed SHA-256 digest |
| `audit_recorded_at` | timestamp/string | Time the audit record was confirmed on-chain |
| `settlement` | object | Settlement state and blockchain metadata |

The `settlement` object uses snake_case keys: `status`, `started_at`, `token_id`, `loan_note_tx_hash`, `audit_tx_hash`, `audit_hash`, `blockchain_timestamp`, `network`, `chain_id`, `loan_note_contract_address`, `audit_registry_contract_address`, `recipient_address`, and `last_error`.

## Payment fields

The `payment` object uses `status`, `amount`, `currency`, `payment_intent_id`, and `paid_at`.

Stripe metadata sent by AL-Core uses `application_id` and `borrower_id`. AL-Core returns `client_secret` in snake_case.

## User profile (`users/{uid}`)

- `full_name` (string)
- `email` (string)
- `phone` (string)
- `date_of_birth` (string)
- `address` (string)
- `consent_given` (boolean)
- `consent_at` (timestamp)
- `created_at` (timestamp)
- `updated_at` (timestamp)

Roles remain Firebase custom claims (`role`), not profile fields.

## Additional client collections

The following collection fields were agreed from the AL-Mobile integration proposal. Collection names remain unchanged.

### `documents`

- `application_id` (string)
- `borrower_id` (string; Firebase Auth UID of the borrower associated with the application)
- `type` (`photo_id`, `payslips`, `bank_statements`, or `property_documents`)
- `storage_path` (string)
- `uploaded_at` (timestamp)

### `messages`

- `application_id` (string)
- `borrower_id` (string; Firebase Auth UID of the borrower associated with the application)
- `sender_id` (string; authenticated sender UID)
- `from_borrower` (boolean)
- `sender_name` (string)
- `text` (string)
- `sent_at` (timestamp)

### `supportTickets`

- `borrower_id` (string; Firebase Auth UID of the borrower who submitted the support ticket)
- `reference_number` (string)
- `topic` (string)
- `subject` (string)
- `message` (string)
- `reply_email` (string)
- `status` (string; new tickets start as `Open`)
- `created_at` (timestamp)

### `reviews`

- `borrower_id` (string; Firebase Auth UID of the borrower who submitted the review)
- `stars` (integer from 1 to 5)
- `comment` (string)
- `created_at` (timestamp)

## API conventions

- Application create/list/read/decision/settlement/audit responses identify the document using `application_id`.
- Application field names in JSON bodies and responses are snake_case.
- Unknown or legacy camelCase application submission fields are rejected.
- `status`, `outcome`, and role values are controlled enum values; their human-readable values are not field names.
- Project-owned helper functions and local variables use `snake_case` where this does not change an external interface.
- Required Firebase SDK/REST property names, Firestore Rules built-ins, Hardhat configuration keys, and existing Solidity contract methods/ABI component names retain their platform-defined spelling for compatibility.
- Existing collection names remain unchanged in this version to avoid an unnecessary collection-path migration. This includes `applications`, `users`, `brokerAssignments`, `messages`, `documents`, `supportTickets`, `reviews`, and `auditRecords`. These are established Firestore collection paths, not field names; changing them would require a coordinated migration across AL-Mobile, AL-Web, AL-AI and existing Firestore data.

## Status values

The Core workflow uses these exact status strings:

- `Draft`
- `Applied`
- `AI Deliberating`
- `AI Deliberation Failed`
- `AI Deliberated`
- `Underwriter Approved`
- `Conditionally Approved`
- `Declined`
- `Funded`
- `Closed`

Do not create alternative spellings or casing for these values.

## Client submission example

```json
{
  "applicant_name": "Sarah Murphy",
  "gross_annual_income": 92000,
  "existing_debt": 6000,
  "existing_monthly_debts": 250,
  "deposit": 79000,
  "first_time_buyer": true,
  "property_address": "Ballincollig, Co. Cork",
  "area": "Ballincollig",
  "county": "Cork",
  "property_type": "Semi-D",
  "property_size": 105,
  "ber_rating": "C2",
  "number_of_bedrooms": 3,
  "number_of_bathrooms": 2,
  "area_grouped": "ballincollig-cork",
  "asking_price": 395000,
  "property_value": 395000,
  "requested_loan_amount": 316000,
  "interest_rate": 4.0,
  "term_years": 30
}
```

## Server-managed fields

Clients must not set `borrower_id`, `broker_id`, `status`, `created_at`, `updated_at`, `ai_result`, `ai_deliberated_at`, `ai_deliberation_started_at`, `ai_deliberation_error`, `valuation`, `decision`, `decision_by`, `decision_at`, `token_id`, `tx_hash`, `settlement`, `audit_bundle`, `audit_hash`, `audit_recorded_at`, `payment`, `sample_data`, `demo_valuation`, or `demo_decision` through the AL-Core application submission endpoint.
