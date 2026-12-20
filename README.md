# AL-Core & Ledger

**Agentic Lender — Core Backend and Blockchain Subsystem**  
MTU Year 3 Group Project — 2026

AL-Core & Ledger is the backend and blockchain subsystem of the Agentic Lender mortgage platform. It provides the central API, manages mortgage application data, enforces access control, integrates with the AI underwriting engine and records loan settlement activity on the Ethereum blockchain.

It acts as the integration layer between AL-Mobile, AL-Web, AL-AI, Firebase and the blockchain.

## 1. System Overview

AL-Core & Ledger is responsible for:

- **Core API:** Flask-based REST API for mortgage application management and communication between project subsystems.
- **Authentication and authorisation:** Firebase Authentication ID token verification and role-based access control.
- **Database:** Cloud Firestore storage for applications, user profiles, workflow information and audit-related data.
- **Security rules:** Firestore and Firebase Storage rules to restrict access to authorised users.
- **AI integration:** Communication with the AL-AI Engine to perform mortgage affordability, property valuation and underwriting deliberation.
- **Decision workflow:** Management of underwriting decisions and application status transitions.
- **Blockchain settlement:** Integration with Ethereum Sepolia to represent settled loans as tokenised loan notes and record audit hashes.
- **Audit integrity:** SHA-256 hashing of relevant application and decision information before recording verification data on-chain.

Personal and sensitive applicant information remains off-chain in Firebase. The blockchain is used for the loan note and audit verification rather than storing full mortgage application records.

## 2. Architecture

The subsystem integrates with the other Agentic Lender components:

| Component | Responsibility |
|---|---|
| AL-Mobile | Borrower-facing mobile application |
| AL-Web | Broker and underwriter web application |
| AL-Core & Ledger | API, application management, authentication, workflow and settlement |
| AL-AI Engine | AI-powered affordability assessment, valuation and underwriting analysis |
| Firebase Authentication | User authentication and role claims |
| Cloud Firestore | Application and user data storage |
| Firebase Storage | Supporting application documents |
| Ethereum Sepolia | Loan note and audit record verification |

### Application workflow

1. A borrower authenticates through Firebase and submits a mortgage application.
2. AL-Core verifies the Firebase ID token, validates the request and stores the application in Firestore.
3. The application is assigned to the default broker.
4. An authorised underwriter can request AI deliberation through AL-Core.
5. AL-Core communicates with AL-AI and stores the returned deliberation and valuation.
6. The underwriter makes a formal decision independently of the AI recommendation.
7. Once the application is eligible for settlement, AL-Core prepares the audit bundle and blockchain transactions.
8. The loan note and audit record are submitted to Ethereum Sepolia, with settlement information saved in Firestore.

## 3. Repository Structure

| Path | Description |
|---|---|
| `app.py` | Main Flask API and application management |
| `blockchain_routes.py` | Blockchain settlement and audit integration |
| `SCHEMA.md` | Canonical application and API data schema |
| `audit_data.py` | Audit data preparation |
| `audit_schema.py` | Audit data structure and validation |
| `audit_ai_data.py` | AI-related audit data handling |
| `bundle_hash.py` | Audit bundle hashing utilities |
| `assign_roles.py` | Firebase user role assignment utility |
| `create_test_application.py` | Test application creation utility |
| `seed_sample_data.py` | Sample data seeding utility |
| `firestore.rules` | Firestore security rules |
| `storage.rules` | Firebase Storage security rules |
| `contracts/` | Solidity smart contracts |
| `contract_abis/` | Contract ABI files used for integration |
| `ignition/modules/` | Hardhat deployment modules |
| `ignition/deployments/` | Local and Sepolia deployment records |
| `test/` | Hardhat smart contract tests |
| `test_*.py` | Python API, schema and workflow tests |
| `test-messaging-rules.mjs` | Firestore messaging security rules tests |
| `requirements.txt` | Python dependencies |
| `package.json` | Node.js and Hardhat dependencies |
| `Dockerfile` | Container configuration |
| `docker-compose.yml` | Local blockchain development environment |

## 4. Technologies

- Python
- Flask
- Firebase Authentication
- Firebase Admin SDK
- Cloud Firestore
- Firebase Storage
- Solidity 0.8.28
- Hardhat
- OpenZeppelin Contracts
- Web3.py
- Ethereum Sepolia
- Docker
- Pytest

## 5. Authentication and Security

AL-Core uses Firebase Authentication to verify users and Firebase custom claims to determine their roles.

The supported roles are:

| Role | Access |
|---|---|
| `borrower` | Access to their own mortgage applications |
| `broker` | Access to applications assigned to them |
| `underwriter` | Access to applications requiring underwriting oversight |

Protected API endpoints require an HTTP Bearer token containing a valid Firebase ID token.

The API returns:
- `401 Unauthorized` when authentication is missing or invalid.
- `403 Forbidden` when the authenticated user's role does not permit the requested action.

Additional security measures include:

- Server-side ownership and broker assignment.
- Validation of incoming application data.
- Protection of server-managed application fields.
- Firestore security rules restricting direct client access.
- Storage rules controlling access to uploaded documents.
- Separation of borrower submissions, AI recommendations and formal underwriting decisions.

The Firebase Admin SDK is used by AL-Core for privileged backend operations. Admin credentials must never be committed to the repository.

## 6. Canonical Data Schema

`SCHEMA.md` is the authoritative reference for the data exchanged between AL-Mobile, AL-Web, AL-Core and AL-AI.

All project-owned application and API fields use `snake_case`.

Important application fields include:

- `applicant_name`
- `borrower_id`
- `broker_id`
- `gross_annual_income`
- `existing_debt`
- `existing_monthly_debts`
- `deposit`
- `property_address`
- `property_value`
- `requested_loan_amount`
- `interest_rate`
- `term_years`
- `status`

AI and underwriting information is stored using fields such as `ai_result`, `valuation` and `decision`.

Blockchain settlement information includes `token_id`, `tx_hash`, `audit_bundle`, `audit_hash` and `settlement`.

Server-managed fields cannot be supplied or overridden by borrower application submissions.

Refer to `SCHEMA.md` for the complete field definitions, validation requirements, workflow statuses and example request.

## 7. AI Integration

AL-Core acts as the intermediary between the application workflow and the AL-AI Engine.

Rather than requiring the web application to communicate directly with the AI service, the underwriter initiates deliberation through the AL-Core API.

AL-Core:
1. Checks the user's authentication and authorisation.
2. Retrieves the relevant application from Firestore.
3. Sends the required application information to AL-AI.
4. Receives the AI deliberation and valuation response.
5. Persists the results in Firestore.
6. Updates the application workflow status.

The AI recommendation does not automatically constitute a formal mortgage approval. The underwriter retains responsibility for the final decision.

The AI service URL is configured using the `AI_ENGINE_URL` environment variable. The request timeout can be configured using `AI_ENGINE_TIMEOUT`.

## 8. Blockchain and Loan Settlement

The blockchain component provides a verifiable record of loan settlement and audit integrity.

Two Solidity contracts are included:

### LoanNote

An ERC-721-based smart contract representing a tokenised mortgage loan note.

It supports:
- Loan note minting.
- Role-restricted contract operations.
- Loan lifecycle state management.
- Tracking of loan states such as approved, funded and closed.

### AuditRegistry

A smart contract used to record audit hashes on-chain.

Rather than storing full applicant records on the blockchain, AL-Core generates a SHA-256 digest of the relevant audit bundle. The resulting hash can be used to verify the integrity of the corresponding off-chain information.

### Settlement process

The settlement workflow involves:

1. Preparing a canonical audit bundle.
2. Generating its SHA-256 hash.
3. Submitting the loan note transaction.
4. Recording the audit hash through the AuditRegistry contract.
5. Saving transaction hashes, token information, contract addresses and settlement metadata in Firestore.

The project includes deployment records for the local Hardhat network and Ethereum Sepolia.

**Sepolia deployment**

| Contract | Address |
|---|---|
| LoanNote | `0x26eB9107Ff8c82b6722cE30423f94758E48eE3cb` |
| AuditRegistry | `0x346Ce3eA4FDb552a3179F085Bd213745B8faa84C` |

Network: Ethereum Sepolia  
Chain ID: `11155111`

## 9. API Overview

The Flask API provides endpoints for authentication, application management, AI deliberation, payments and blockchain settlement.

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | API health check |
| `GET` | `/me` | Retrieve authenticated user information |
| `POST` | `/auth/register-borrower` | Register a new borrower role |
| `POST` | `/applications` | Submit a mortgage application |
| `GET` | `/applications` | Retrieve applications accessible to the authenticated user |
| `GET` | `/applications/{application_id}` | Retrieve a specific application |
| `POST` | `/applications/{application_id}/deliberate` | Initiate AI deliberation |
| `POST` | `/applications/{application_id}/settle` | Initiate blockchain settlement |
| `POST` | `/payments/intent` | Create a Stripe payment intent |

All protected endpoints require an appropriate Firebase ID token and role.

For exact request and response structures, consult `SCHEMA.md` and the relevant route implementations in `app.py` and `blockchain_routes.py`.

## 10. Installation and Setup

### Prerequisites

- Python 3.10 or later
- Node.js and npm
- Docker Desktop (for the local blockchain environment)
- Access to the Firebase project
- Appropriate blockchain RPC and wallet configuration for blockchain operations

### Clone the repository

```powershell
git clone https://github.com/ConorDwr/al-core-ledger.git
cd al-core-ledger
```

### Configure Firebase credentials

AL-Core requires Firebase Admin SDK credentials.

Obtain an appropriate service account key through the Firebase project administrator.

Save the key securely outside the repository and configure:

```powershell
$env:GOOGLE_APPLICATION_CREDENTIALS="C:\path\to\serviceAccountKey.json"
```

Do not commit service account keys or other private credentials.

### Install Python dependencies

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### Install Node.js dependencies

```powershell
npm install
```

### Configure environment variables

Set the required environment variables for the services being used.

For AI integration:

```powershell
$env:AI_ENGINE_URL="https://al-ai-engine.onrender.com"
$env:AI_ENGINE_TIMEOUT="600"
```

Blockchain operations also require the appropriate RPC endpoint, network configuration and authorised wallet credentials. These must be configured securely and must not be committed to GitHub.

## 11. Running AL-Core

Start the Flask development server:

```powershell
python app.py
```

The API is available at:

```text
http://localhost:5000
```

Check that the service is running:

```powershell
Invoke-RestMethod http://localhost:5000/health
```

A successful response returns:

```json
{
  "status": "ok"
}
```

For production deployment, the application uses Gunicorn rather than Flask's development server.

## 12. Smart Contract Development

Compile the Solidity contracts:

```powershell
npx hardhat compile
```

Run the smart contract tests:

```powershell
npx hardhat test
```

The Hardhat configuration uses Solidity `0.8.28` and the Cancun EVM target.

### Local blockchain

Start the local blockchain environment using Docker:

```powershell
docker compose up -d --build
```

The local node is available at:

```text
http://localhost:8545
```

The local Hardhat network uses chain ID `31337`.

View logs:

```powershell
docker compose logs
```

Stop the environment:

```powershell
docker compose down
```

Deploy the contracts to the local network using the relevant Hardhat Ignition modules:

```powershell
npx hardhat ignition deploy ./ignition/modules/LoanNote.js --network localhost
npx hardhat ignition deploy ./ignition/modules/AuditRegistry.js --network localhost
```

The local development blockchain is separate from Ethereum Sepolia. Local deployments do not represent production or public testnet deployments.

## 13. Testing

AL-Core includes tests covering API functionality, schema validation, application decisions, loan terms, Firebase security rules and smart contract behaviour.

### Python tests

Run the Python test suite:

```powershell
python -m pytest -q
```

### Smart contract tests

```powershell
npx hardhat test
```

### Firestore security rules tests

The Firestore emulator is used to test messaging security rules:

```powershell
firebase emulators:exec --only firestore --project agentic-lender-be30f "node test-messaging-rules.mjs"
```

The test suite checks authorised and unauthorised access, including participant permissions and message ownership.

Some legacy test files interact with live Firebase services. Review their contents and side effects before running them against the shared project.

## 14. Deployment

The Core API is deployed through Render:

`https://al-core-ledger.onrender.com`

The AL-AI Engine is deployed separately:

`https://al-ai-engine.onrender.com`

The production API uses Gunicorn:

```text
gunicorn app:app --timeout 600
```

Firebase, AI service and blockchain configuration must be supplied through the deployment environment rather than committed configuration files.

## 15. Security and Data Handling

The system separates application data from blockchain verification data.

- Applicant personal information is stored off-chain.
- Firebase ID tokens are verified by the backend.
- Role-based authorisation is applied to protected operations.
- Clients cannot override server-managed application fields.
- Firestore and Storage rules restrict direct client access.
- Blockchain transactions are performed using authorised credentials.
- Private keys, service account credentials, API secrets and environment files must remain outside source control.

The `.gitignore` file excludes sensitive credentials, local environments, generated dependencies, logs and temporary development files.

## 16. Team Responsibilities

| Subsystem | Developer |
|---|---|
| AL-Core & Ledger | Conor Dwyer |
| AL-Mobile | Oisín McCarthy |
| AL-Web | Emmet Casey |
| AL-AI Engine | Ben Geary |

AL-Core provides the backend and blockchain infrastructure connecting the other subsystems into the Agentic Lender platform.

---

**Repository:** https://github.com/ConorDwr/al-core-ledger

**Canonical schema:** [`SCHEMA.md`](SCHEMA.md)