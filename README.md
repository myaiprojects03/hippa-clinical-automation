# HIPAA Clinical Workflow Orchestrator

An end-to-end MVP that automates a compounding-pharmacy clinic's patient workflow while keeping
protected health information (PHI) behind a hard boundary:

- **Zero-PHI operations board.** Trello cards and audit logs only ever see opaque IDs (`CASE-2026-XXXX`, `PT-XXXXXXXX`). Every write is scanned and blocked if an identifier slips through.
- **Deterministic safety before AI.** Allergy, inactive-excipient, dosage and 90-day bloodwork rules are plain Python, not LLM output.
- **Human-in-the-loop browser automation.** A Playwright agent fills a legacy pharmacy portal, verifies every field against the EMR prescription, screenshots it, and **stops before Submit** until a clinician approves.
- **Lab gating.** An abnormal FHIR `DiagnosticReport` (H/L) automatically pauses the patient's pending orders.
- **SOP copilot.** RAG over clinic SOPs with exact document/section citations.
- **Complete auditability.** An append-only trail from intake webhook to pharmacy confirmation.

All patient data in this repo is synthetic.

---

## Architecture

```mermaid
flowchart LR
    subgraph IN["Inbound"]
        CT["Connecteam form (JSON)"]
        LAB["EMR lab result (FHIR DiagnosticReport)"]
        DOC["Clinician browser"]
    end

    subgraph PHI["PHI-safe zone"]
        N8N["n8n :5678<br/>intake · lab · dispatch webhooks"]
        API["FastAPI :8000"]
        GW["PHI gateway<br/>Presidio + regex · AES-256-GCM vault"]
        GR["Deterministic guardrails"]
        PW["Playwright agent"]
        DB[("Postgres + pgvector<br/>vault · cases · audit · SOP vectors")]
        RD[("Redis<br/>HITL pause state")]
        FHIR["HAPI FHIR R4 :8080"]
        UI["Next.js :3000<br/>dashboard + mock legacy portal"]
    end

    GROQ["Groq LLM<br/>(de-identified text only)"]
    TRELLO["Trello<br/>(CASE IDs only)"]

    CT --> N8N --> API --> GW --> DB
    GW -->|redacted notes| GROQ
    API --> FHIR
    API -->|assert_zero_phi| TRELLO
    LAB --> N8N
    DOC --> UI --> API
    API --> GR -->|pass, legacy| PW -->|fill + screenshot| UI
    PW --> RD
    GR -->|pass, API| API
```

| Module | What it does | Key code |
| :--- | :--- | :--- |
| 1. PHI gateway | Redacts identifiers, encrypts them into `patient_vault`, deduplicates patients by HMAC(last name + DOB) | `security/presidio.py`, `security/encryption.py`, `services/phi_gateway.py` |
| 2. Intake & triage | Groq structures de-identified notes, then FHIR patient dedup + `DocumentReference` + allergies, then a Zero-PHI Trello card | `services/intake_pipeline.py`, `triage_service.py`, `fhir_client.py`, `trello_client.py` |
| 3. Safe dispatch | Guardrails, then Path A (pharmacy API) or Path B (Playwright + HITL) | `services/guardrails.py`, `pharmacy_dispatch.py`, `playwright_agent.py` |
| 4. Labs & SOPs | Abnormal-lab auto-hold; SOP RAG (fastembed + pgvector + Groq) | `services/lab_gating.py`, `services/sop_rag.py` |
| 5. Dashboard | Case queue, verification split-view, audit log viewer, SOP drawer | `frontend/src/app/(dashboard)/` |

Deeper docs: [ARCHITECTURE.md](ARCHITECTURE.md) (zones, ER diagram, HIPAA control matrix, API surface) and [AGENT.md](AGENT.md) (engineering rules).

### Safety rules (deterministic)

| Rule | Blocks when |
| :--- | :--- |
| `formulary` | Formulation is not in the clinic formulary (fails closed) |
| `allergy_active` | An EMR allergy matches an active ingredient (e.g. estradiol) |
| `allergy_excipient` | An EMR allergy matches an inactive excipient (e.g. "peanut" vs peanut oil in a troche) |
| `dosage` | Dose is outside the formulary's inclusive min/max, or the unit differs |
| `lab_recency` | Labs are required and the latest bloodwork is missing, future-dated or more than 90 days old |

Every rule runs, so the clinician sees all violations at once. A failure puts the FHIR `MedicationRequest` on hold and moves the card to **Hold - Clinical Review**.

### Case lifecycle

`triaged` → *guardrails* → `hold_clinical_review` | `dispatched` (API) | `awaiting_hitl` (portal) → `dispatched` / `rejected`
An abnormal lab moves any pending case to `lab_review_required`.

---

## Running it

Hosted demo on Vercel: see [DEPLOY.md](DEPLOY.md).

**Prerequisites:** Docker, Python 3.11 + [uv](https://docs.astral.sh/uv/), Node 20, a Groq API key, and a Trello board with the 7 lists below.

```bash
cp .env.example .env               # fill in keys, Trello list IDs, and a 32-byte base64 PHI_AES256_KEY
docker compose up -d               # postgres, redis, hapi-fhir, n8n

cd backend
uv sync
uv run uvicorn app.main:app --port 8000

cd ../frontend
npm install
npm run dev                        # http://localhost:3000
# frontend/.env.local: PORTAL_AGENT_SECRET (same as .env) and CHROME_EXECUTABLE_PATH (any Chromium)
```

Import the n8n workflows once (they call the backend at `host.docker.internal:8000`):

```bash
for f in n8n/workflows/*.json; do
  docker cp "$f" hipaa-n8n:/tmp/ && docker exec hipaa-n8n n8n import:workflow --input=/tmp/$(basename "$f")
done
# then activate each one in the n8n editor (or: n8n update:workflow --id=<id> --active=true) and restart n8n
```

**Trello lists:** `Clinical Triage`, `Refill Queue`, `Urgent Escalation`, `Approved for Pharmacy`, `Hold - Clinical Review`, `Lab Review Required`, `Completed / Shipped`.

### Webhooks

| n8n webhook | Body | Backend |
| :--- | :--- | :--- |
| `POST /webhook/connecteam-intake` | Connecteam form (`form_type`, `patient`, `clinical_notes`, …) | `POST /api/v1/intake/connecteam` |
| `POST /webhook/lab-diagnostic-report` | FHIR `DiagnosticReport` with contained Observations | `POST /api/v1/labs/webhook` |
| `POST /webhook/pharmacy-dispatch` | `{case_id, order}` | `POST /api/v1/pharmacy/dispatch/{case_id}` |

Full API reference: `http://localhost:8000/docs`.

---

## Demo walkthrough (about 3.5 minutes)

1. **Intake.** Post a refill form to the n8n intake webhook. The queue shows a new `CASE-…`. The audit log shows `phi_redacted_and_vaulted` → `ai_triage_completed` → `emr_synced` → `trello_card_created`, with no names in any row.
2. **n8n.** Open the three workflows in the n8n editor (webhook → FastAPI → respond).
3. **Labs.** Post a normal hormone panel to the lab webhook. It is filed in FHIR and now satisfies the 90-day rule.
4. **Dispatch (legacy portal).** On the case page pick *Bi-Est 80/20*, dose 2.5 mg/day, and click **Run guardrails & dispatch**. All five checks PASS, the agent fills the mock portal, and the pre-submit screenshot appears.
5. **Approve.** Click **Approve & Dispatch**. The agent clicks Submit, the `LRX-…` confirmation is recorded, the EMR order becomes `active`, and the Trello card moves to Completed / Shipped.
6. **Blocked order.** A patient allergic to peanut orders a progesterone troche. The excipient rule FAILs, the order is held, and the agent is never launched.
7. **Abnormal lab.** Post an `H` result for a patient with a pending refill. The case jumps to Lab Review Required.
8. **SOP copilot.** Ask "How recent must bloodwork be?" The answer cites *SOP-03 § Rule*.
9. **Audit.** Filter by case to show the unbroken chain.

**Recorded walkthrough:** [`demo/hipaa-orchestrator-demo.mp4`](demo/hipaa-orchestrator-demo.mp4) (3.5 min, 1440×1000).
It is generated against the live stack by `backend/scripts/record_demo.py`. The script drives the
dashboard with on-screen captions, shows the n8n canvases and executions, and replays the headless
portal agent's own session video. To regenerate it:

```bash
# backend must run with portal recording on (videos contain vault demographics, so keep them local)
PLAYWRIGHT_VIDEO_DIR=/tmp/demo/bot uv run uvicorn app.main:app --port 8000 --workers 1
# n8n login happens in an unrecorded browser, so the account email never appears on screen
N8N_DEMO_EMAIL=... N8N_DEMO_PASSWORD=... uv run python -m scripts.record_demo \
    --work /tmp/demo --bot-video-dir /tmp/demo/bot --out ../demo/hipaa-orchestrator-demo.mp4
```

---

## Tests & verification

```bash
cd backend
uv run ruff check . && uv run ruff format --check .
uv run pytest tests/ -v            # needs the Docker stack, Groq, Trello, and the portal on :3000
cd ../frontend && npm run lint && npx tsc --noEmit && npm run build
```

| Suite | Covers |
| :--- | :--- |
| `test_zero_phi.py` | Presidio/regex detection, `assert_zero_phi` blocking Trello & audit leaks |
| `test_guardrails.py` | Every guardrail rule, bounds inclusivity, fail-closed formulary |
| `test_phi_gateway_integration.py`, `test_module2_*` | Vault encryption, dedup, live intake → Groq → FHIR → Trello |
| `test_module3_integration.py` | Guardrail hold, Path A, Playwright HITL approve/reject, the HITL gate refusing without a decision |
| `test_module4_integration.py` | Lab gating, lab recency via webhook, SOP retrieval & grounded answers |
| `test_e2e_scenarios.py` | **15 synthetic scenarios** (`backend/data/synthetic_patients.json`), each asserting final status, blocked rules, Trello list, Zero-PHI, and the exact audit trail |
| `test_zero_phi_sweep.py` | Re-scans **every** audit row and Trello card for PHI and for any vaulted identifier |

### The 15 scenarios

| ID | Scenario | Outcome |
| :--- | :--- | :--- |
| S01 | New intake → API pharmacy (LDN) | dispatched `APIRX-…` |
| S02 | Refill → legacy portal → clinician approves | dispatched `LRX-…` |
| S03 | Refill → legacy portal → clinician rejects | rejected, Hold |
| S04 | Same patient submits twice | one vault entry, one FHIR patient |
| S05 | Estradiol allergy + Bi-Est | blocked `allergy_active` |
| S06 | Peanut allergy + progesterone troche (peanut oil) | blocked `allergy_excipient` |
| S07 | Testosterone 250 mg/day | blocked `dosage` |
| S08 | Bi-Est in mg/week | blocked `dosage` |
| S09 | Bloodwork 120 days old | blocked `lab_recency` |
| S10 | No bloodwork on file | blocked `lab_recency` |
| S11 | Non-formulary DHEA cream | blocked `formulary` |
| S12 | Abnormal lab (H) after triage | Lab Review Required |
| S13 | Abnormal lab (L) while awaiting approval | Lab Review Required, portal session closed |
| S14 | Fresh labs via webhook, then order | dispatched |
| S15 | Chest pain symptom check-in | Urgent Escalation |

---

## MVP choices vs production

| Concern | MVP | Production path |
| :--- | :--- | :--- |
| LLM | Groq (`openai/gpt-oss-120b`) on de-identified text | Azure OpenAI / Bedrock under a BAA with zero data retention (`llm_client.py` is provider-agnostic) |
| Clinician auth | Mock clinician ID `DR-0042` | OIDC/SSO + RBAC; signed clinician identity on HITL decisions |
| HITL sessions | Paused browser kept in the API process (single worker) | Dedicated browser worker pool with durable session handoff |
| Formulary | In-code dict (4 formulations) | DB table owned by pharmacy |
| Secrets | `.env` | Vault / KMS with rotation |
| Transport | Local HTTP | TLS everywhere |
| Lab hold release | Not implemented (paused cases stay paused) | Clinician "release" action after review |
