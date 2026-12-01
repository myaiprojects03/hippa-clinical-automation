# System Architecture — HIPAA-Compliant Clinical Workflow Orchestrator

> **Architecture Type:** Modular MVP / Enterprise Reference Architecture  
> **Primary Compliance Principle:** Strict **Zero-PHI Boundary** separating encrypted clinical zones from non-PHI operational boards (Trello) and plain-text logs.

---

## 1. Architectural Principles

1. **Hard Zero-PHI Boundary:** Trello and plain-text logs never touch patient names, DOBs, SSNs, phone numbers, emails, addresses, or diagnoses. Only opaque identifiers (`CASE-2026-XXXX`, `PT-XXXXXX`) cross into the Non-PHI Zone.
2. **Deterministic Safety Before AI:** Clinical safety rules (active ingredient allergies, inactive excipient allergies, min/max dosage bounds, and 90-day lab recency) are enforced by deterministic Python code—never delegated to probabilistic LLM outputs.
3. **Human-in-the-Loop (HITL) Control:** Automated browser submissions to legacy compounding pharmacy portals always pause right before clicking **Submit Order**, requiring explicit clinician verification and sign-off via a split-view UI.
4. **Defense-in-Depth Redaction & Encryption:** Direct identifiers are stripped via **Microsoft Presidio + Regex** before any AI inference and stored encrypted with **AES-256-GCM** in PostgreSQL (`patient_vault`).
5. **Swappable Enterprise Providers:** LLM inference is abstracted behind `llm_client.py` (running **Groq API** for the MVP, swappable via config to **Azure OpenAI / AWS Bedrock** with Zero Data Retention).

---

## 2. System Topology & Security Zones

```mermaid
flowchart TB
    subgraph TRIGGERS["Inbound Events"]
        CT["Connecteam Form Webhook (Simulated JSON)"]
        LAB["EMR Lab DiagnosticReport Webhook"]
        CLIN["Clinician Browser (Human-in-the-Loop)"]
    end

    subgraph PHI_ZONE["PHI-SAFE ZONE (Encrypted Storage, Audited Access)"]
        subgraph ORCH["Orchestration Layer"]
            N8N["n8n Workflow Engine (Docker :5678)"]
        end

        subgraph BACKEND["FastAPI Core Service (Python 3.11 :8000)"]
            GW["PHI Gateway: Presidio + Regex + AES-256-GCM"]
            TRIAGE["AI Triage Service (Pydantic Schemas)"]
            GUARD["Deterministic Clinical Guardrails"]
            DISP["Dual-Mode Pharmacy Dispatcher"]
            LABG["Lab-Result Gating Service"]
            RAG["SOP RAG Copilot (fastembed + pgvector)"]
            AUDIT["Immutable Audit Logger (Zero-PHI Enforced)"]
        end

        subgraph DATA["State & EMR Layer (Docker)"]
            PG[("PostgreSQL 16 + pgvector (:5432)")]
            REDIS[("Redis 7 (:6379) - HITL Pause/Resume")]
            FHIR["HAPI FHIR R4 EMR Sandbox (:8080)"]
        end

        subgraph AI_EXT["External LLM (De-identified Text Only)"]
            GROQ["Groq API (openai/gpt-oss-120b)"]
        end

        subgraph FRONTEND["Next.js Web App (:3000)"]
            DASH["Clinician HITL Dashboard + Audit Viewer + SOP Drawer"]
            MOCKP["Mock Legacy Compounding Pharmacy Portal (/mock-pharmacy)"]
        end

        PW["Playwright Browser Worker (Isolated Context)"]
    end

    subgraph NON_PHI["NON-PHI OPERATIONAL ZONE"]
        TRELLO["Trello Board (CASE-XXXX, Queue, Priority Only)"]
    end

    CT --> N8N --> GW
    LAB --> N8N --> LABG
    GW -->|"AES-256 Vault"| PG
    GW -->|"De-identified notes"| TRIAGE --> GROQ
    TRIAGE -->|"FHIR R4 Patient & DocumentReference"| FHIR
    TRIAGE -->|"assert_zero_phi()"| TRELLO

    TRELLO -->|"Approved for Pharmacy"| N8N --> GUARD
    GUARD -->|"Rule Fail -> Hold"| TRELLO
    GUARD -->|"Pass"| DISP
    DISP -->|"Path A: REST API"| BACKEND
    DISP -->|"Path B: Legacy Portal"| PW
    PW -->|"Transient Decrypt"| PG
    PW -->|"Auto-fill + Screenshot"| MOCKP
    PW -->|"Pause State"| REDIS

    CLIN --> DASH --> BACKEND
    DASH -->|"SOP Query"| RAG --> PG
    RAG --> GROQ
    BACKEND -->|"Resume Signal"| REDIS
    PW -->|"Confirm Order"| FHIR
    PW -->|"Completed / Shipped"| TRELLO
    BACKEND --> AUDIT --> PG
```

---

## 3. Component Breakdown

| Component | Runtime / Port | Responsibility |
| :--- | :--- | :--- |
| **FastAPI Backend** (`backend/`) | Python 3.11 (`uv`), `:8000` | PHI redaction & AES-256 vault, Groq triage wrapper, HAPI FHIR client, deterministic guardrails, dual-mode pharmacy execution, lab gating, SOP RAG API, audit log API |
| **n8n Orchestrator** (`n8n/`) | Docker (`n8nio/n8n`), `:5678` | Visual workflow orchestration: receives Connecteam/Lab webhooks, routes through FastAPI, monitors/syncs Trello board transitions, handles retries |
| **Next.js App** (`frontend/`) | Node 20, `:3000` | Hosts both the **Clinician HITL Approval Dashboard** (`/`, `/cases/[caseId]`, `/audit`) and the **Mock Legacy Compounding Pharmacy Portal** (`/mock-pharmacy/*`) |
| **Portal browser agent** | Next.js route `/api/portal-agent` (puppeteer-core + serverless Chromium), driven by `playwright_agent.py` | Logs into `/mock-pharmacy` with demographics from `patient_vault`, fills multi-ingredient formulations; FastAPI checks the review page against the EMR Rx, stores the screenshot in Redis and pauses. On approval it fills again, re-verifies, then submits |
| **PostgreSQL + `pgvector`** | Docker (`pgvector/pgvector:pg16`), `:5432` | Stores encrypted `patient_vault`, operational `clinical_cases`, append-only `audit_logs`, and 384-dim `sop_chunks` embeddings |
| **Redis** | Docker (`redis:7-alpine`), `:6379` | Stores HITL pause/resume state (`hitl:{case_id}`), clinician decisions, pre-submit screenshots and rotated Trello OAuth tokens |
| **HAPI FHIR R4** | Docker (`hapiproject/hapi`), `:8080` | Local HL7/FHIR R4 EMR sandbox supporting `Patient`, `DocumentReference`, `MedicationRequest`, and `DiagnosticReport` |
| **Trello (Free Tier)** | Cloud REST API | Non-PHI Kanban board (`Clinical Triage`, `Refill Queue`, `Urgent Escalation`, `Approved for Pharmacy`, `Hold - Clinical Review`, `Lab Review Required`, `Completed / Shipped`) |

---

## 4. Data Architecture (ER Diagram)

```mermaid
erDiagram
    PATIENT_VAULT ||--o{ CLINICAL_CASES : "maps via patient_token"
    CLINICAL_CASES ||--o{ AUDIT_LOGS : "tracked by case_id"

    PATIENT_VAULT {
        uuid id PK
        string patient_token UK
        string fhir_patient_id
        string dedup_hash UK "HMAC-SHA256(last_name + dob)"
        text encrypted_payload "AES-256-GCM JSON ciphertext"
        timestamp created_at
    }

    CLINICAL_CASES {
        string case_id PK "CASE-2026-XXXX"
        string patient_token FK
        string form_type "new_intake | refill_request | symptom_checkin"
        text sanitized_summary "De-identified clinical text"
        jsonb triage_json "Validated ClinicalTriageResult"
        int urgency_score "1 to 5"
        string status "triaged | hold_clinical_review | lab_review_required | awaiting_hitl | dispatched | completed | rejected"
        string trello_card_id
        string trello_list
        string fhir_doc_id
        string fhir_med_request_id
        jsonb guardrail_report_json
        string pharmacy_mode "api | legacy_portal"
        string pharmacy_order_id
        string screenshot_path
        timestamp created_at
        timestamp updated_at
    }

    AUDIT_LOGS {
        bigint id PK
        timestamp timestamp
        string service_name
        string action
        string case_id
        string patient_token
        string status "success | blocked | error | paused | approved | rejected"
        jsonb details_json "Zero-PHI validated metadata"
    }

    SOP_CHUNKS {
        int id PK
        string doc_title
        string section
        string source_file
        text content
        vector embedding "384-dim fastembed BGE-small"
    }
```

### Redis Key Schema (HITL State)
- `hitl:{case_id}` → JSON `{status, screenshot_path, portal_url, expected_fields, dom_verified, created_at}` (TTL: 24h)
- `hitl:{case_id}:decision` → JSON `{decision: "approved" | "rejected", clinician_note, decided_at}`

---

## 5. HIPAA Security & Compliance Control Matrix

| Risk / Requirement | Control Implemented | Enforcement Point |
| :--- | :--- | :--- |
| **PHI Leaking to Trello** | Hard `assert_zero_phi()` scan (Presidio + regex) rejects any Trello title/description containing PII/PHI | `backend/app/services/trello_client.py` |
| **PHI Exposed in Plain-Text Logs** | `log_audit_event()` validates non-PHI schema & strips/blocks raw identifiers; table is append-only (no `UPDATE`/`DELETE` endpoints) | `backend/app/security/audit.py` |
| **PHI at Rest in Database** | All direct identifiers encrypted with **AES-256-GCM** using a 32-byte key from `.env`; deterministic lookup uses salted `HMAC-SHA256` (`dedup_hash`) | `backend/app/security/encryption.py` |
| **PHI Sent to External LLM** | `redact_phi()` (Microsoft Presidio + custom regex) strips `PERSON`, `DATE_TIME`/DOB, `US_SSN`, `PHONE_NUMBER`, `EMAIL_ADDRESS`, `LOCATION` before calling Groq | `backend/app/security/presidio.py` |
| **Unsafe Compounding Order** | Deterministic Python guardrails check active ingredients + inactive excipients vs. EMR allergies, dosage min/max bounds, and bloodwork recency (`<= 90 days`) | `backend/app/services/guardrails.py` |
| **Unverified Bot Submission** | Playwright runs DOM assertions against EMR prescription, captures pre-submit screenshot, and halts in Redis until human clicks **Approve & Dispatch** | `backend/app/services/playwright_agent.py` |

---

## 6. API Surface Overview (FastAPI `:8000`)

| Endpoint | Method | Purpose |
| :--- | :--- | :--- |
| `/health` | `GET` | Health & connectivity check (PostgreSQL, Redis, HAPI FHIR) |
| `/api/v1/intake/connecteam` | `POST` | Module 1 + 2: Redact PHI, encrypt vault, AI triage (Groq), sync HAPI FHIR, create Zero-PHI Trello card |
| `/api/v1/pharmacy/dispatch/{case_id}` | `POST` | Module 3: Run deterministic guardrails → Path A (API) or Path B (Playwright HITL pause) |
| `/api/v1/pharmacy/hitl/{case_id}/decide` | `POST` | Module 3/5: Clinician `approve` or `reject` → resumes Playwright submission or moves card to Hold |
| `/api/v1/pharmacy/mock-api/orders` | `POST` | Path A mock API-enabled pharmacy receiver returning confirmation ID & status |
| `/api/v1/labs/webhook` | `POST` | Module 4A: Processes FHIR `DiagnosticReport`; abnormal `H`/`L` flags auto-pause refills & flag Trello |
| `/api/v1/chat/sop` | `POST` | Module 4B: RAG query against `pgvector` SOP chunks returning grounded answer + exact citations |
| `/api/v1/cases` & `/api/v1/cases/{case_id}` | `GET` | Module 5: Feeds Clinician HITL Dashboard queue & split-view details (EMR Rx from FHIR MedicationRequest) |
| `/api/v1/cases/{case_id}/screenshot` | `GET` | Module 5: Playwright pre-submission screenshot (PHI, `Cache-Control: no-store`) |
| `/api/v1/pharmacy/formulary` | `GET` | Module 5: Formulary + dose bounds for the dashboard dispatch form |
| `/api/v1/audit-logs` | `GET` | Module 5: Filterable compliance audit trail (`case_id`, `service_name`, `status`) |

---

## 7. MVP Scope vs. Enterprise Production Path

| Concern | MVP Choice (5-Day Build) | Production / Enterprise Upgrade |
| :--- | :--- | :--- |
| **LLM Endpoint** | Groq API (`llama-3.3-70b-versatile`) with pre-redacted text | Swap `LLM_PROVIDER` in `.env` to Azure OpenAI or AWS Bedrock with BAA + Zero Data Retention |
| **Transport Security** | Local HTTP behind Docker network (`localhost`) | TLS 1.3 everywhere (reverse proxy / service mesh / mTLS) |
| **Secret Management** | `.env` file (gitignored) | AWS Secrets Manager / Azure Key Vault / HashiCorp Vault with KMS key rotation |
| **Clinician Auth** | Lightweight demo clinician header | OIDC / SSO (Okta / Entra ID) with RBAC and signed clinician JWTs |
| **Schema Migrations** | Idempotent `init_db.py` startup creation | Versioned Alembic migrations in CI/CD |
