# AGENT.md — Project Engineering Standards, Rules & Reference Index

This file defines the coding standards, HIPAA privacy constraints, verification gates, and reference documentation for the **HIPAA Clinical Workflow Orchestrator** project. Every contributor (human or AI agent) must follow these rules before writing or committing code.

---

## 1. Reference Index (Project Documentation)

| Document | Path | Purpose | Tracked in Git? |
| :--- | :--- | :--- | :--- |
| **Original Requirements Spec** | [Medical workflow automation.docx](file:///home/hamza/hipaa/docs/Medical%20workflow%20automation.docx) | Source brief from team lead (5 modules, HIPAA rules, acceptance criteria) | No (`.gitignore`) |
| **System Architecture** | [ARCHITECTURE.md](file:///home/hamza/hipaa/ARCHITECTURE.md) | Zone boundaries, component topology, ER diagram, HIPAA security matrix, API surface | Yes |
| **5-Day MVP Implementation Plan** | [IMPLEMENTATION_PLAN.md](file:///home/hamza/hipaa/IMPLEMENTATION_PLAN.md) | Architecture, DB schema, Trello setup, Day 1–5 sprint tasks | No (`.gitignore`) |
| **Interactive System Flow** | [FLOW.md](file:///home/hamza/hipaa/FLOW.md) | Visual Mermaid diagrams & file-by-file, function-by-function call flow | No (`.gitignore`) |
| **Progress & Decisions Log** | [progress.md](file:///home/hamza/hipaa/progress.md) | Completed milestones, how features were built, and plan change log | No (`.gitignore`) |
| **Infrastructure Compose** | [docker-compose.yml](file:///home/hamza/hipaa/docker-compose.yml) | PostgreSQL (`pgvector`), Redis, HAPI FHIR R4, and n8n | Yes |
| **Environment Template** | [.env.example](file:///home/hamza/hipaa/.env.example) | Required environment variables (never commit `.env`) | Yes |

> **Living Documentation Rule:** Whenever you complete a task, change an architecture decision, or add/rename a key module/function, update [progress.md](file:///home/hamza/hipaa/progress.md) and [FLOW.md](file:///home/hamza/hipaa/FLOW.md) in the same work session.

---

## 2. Non-Negotiable HIPAA & Security Rules

1. **Zero-PHI Boundary (Hard Rule):**
   - **Never** send patient names, DOBs, SSNs, phone numbers, emails, street addresses, or raw diagnoses to Trello, external logging services, or plain-text `audit_logs`.
   - Every Trello write MUST pass through `assert_zero_phi()` in `backend/app/services/trello_client.py`.
   - Every `audit_logs` write MUST pass through `log_audit_event()` in `backend/app/security/audit.py`, which rejects payloads containing raw PHI patterns.
2. **Encryption at Rest:**
   - All direct patient identifiers MUST be encrypted with **AES-256-GCM** (`backend/app/security/encryption.py`) before storage in `patient_vault`.
   - Never hardcode encryption keys, API keys, or credentials in code; read strictly via `backend/app/config.py` from `.env`.
3. **LLM Privacy Boundary:**
   - Always run `redact_phi()` (`backend/app/security/presidio.py`) **before** sending clinical text to Groq (`llm_client.py`).
   - Keep `llm_client.py` provider-agnostic so Groq can be swapped to Azure OpenAI / AWS Bedrock with Zero Data Retention (ZDR) via config.
4. **Deterministic Safety Before AI:**
   - Clinical safety checks (allergies, inactive excipients, min/max dosage thresholds, 90-day lab recency) MUST be **100% deterministic Python rules** in `guardrails.py`—never delegated to an LLM.
5. **Mandatory HITL Gate for Legacy Portal Submissions:**
   - Playwright MUST pause before clicking **Submit Order**, store the pre-submission screenshot + state in Redis, and resume **only** after an explicit clinician approval event from the dashboard.

---

## 3. Coding & Writing Style

### Python (`backend/`)
- **Runtime & Packaging:** Python 3.11+ managed via `uv`.
- **Typing:** Strict type annotations on all function signatures, return types, and Pydantic v2 models. Avoid `Any` unless interfacing with untyped third-party JSON.
- **Formatting & Linting:** `ruff format` and `ruff check` (line length 100, clean imports, no unused variables).
- **Structure:**
  - `routers/` handle HTTP parsing, auth/validation, and response serialization only (thin controllers).
  - `services/` contain all business logic and external integrations.
  - `security/` isolates encryption, Presidio redaction, and audit logging.
  - `schemas/` hold Pydantic request/response and LLM structured-output contracts.
- **Error Handling:** Fail explicitly with typed HTTP exceptions (`HTTPException`) and log structured, non-PHI errors to `audit_logs`. Never swallow exceptions silently.
- **Async:** Use `async def` with `httpx.AsyncClient` and async SQLAlchemy sessions for I/O-bound paths.

### TypeScript / Next.js (`frontend/`)
- **Framework:** Next.js App Router + TypeScript strict mode + Tailwind CSS.
- **Components:** Small, modular functional components with explicit prop interfaces. Keep API client calls centralized in `frontend/src/lib/api.ts`.
- **UX Clarity:** Every clinician action (Approve, Reject, Hold) must show clear status feedback, loading states, and deterministic guardrail badges (Pass/Fail with exact reason).
- **Mock Pharmacy Portal:** Use stable `data-testid` attributes on every form input, validation field, and submit button so Playwright assertions are reliable and self-documenting.

### Documentation & Commits
- Write clear, concise markdown without fluff.
- Commit messages follow conventional prefixes: `feat:`, `fix:`, `chore:`, `docs:`, `test:`.
- Never commit `.env`, `docs/`, `progress.md`, `FLOW.md`, `IMPLEMENTATION_PLAN.md`, or runtime screenshots.

---

## 4. Verification & Validation Rules (Mandatory Before Marking Any Task Done)

Do **not** mark a module or milestone complete until all applicable checks pass:

### A. Static Checks
- **Backend:**
  - `uv run ruff check .` (0 errors)
  - `uv run ruff format --check .`
- **Frontend:**
  - `npm run lint` (0 errors)
  - `npx tsc --noEmit` (0 type errors)
  - `npm run build` (clean production build)

### B. Automated Tests
- **Zero-PHI Gate:** `uv run pytest tests/test_zero_phi.py` — confirms Presidio + regex catches all PII/PHI types and `assert_zero_phi()` blocks leaks to Trello and `audit_logs`.
- **Deterministic Guardrails:** `uv run pytest tests/test_guardrails.py` — confirms active ingredient allergy, excipient allergy, dosage limit, and >90-day lab checks deterministically block dispatch.
- **End-to-End Scenarios:** `uv run pytest tests/test_e2e_scenarios.py` — runs all 15 synthetic patient scenarios and verifies unbroken `audit_logs` chains.

### C. Runtime & Visual Verification
- Verify `docker compose ps` shows healthy containers (`postgres`, `redis`, `hapi-fhir`, `n8n`).
- Verify `GET http://localhost:8000/health` returns `200 OK` with DB, Redis, and FHIR connectivity checks.
- Verify Playwright live flow: login → fill compound → DOM assertion pass → screenshot visible in Next.js Split-View → Approve → final order confirmation synced to FHIR + Trello.

### D. Git Safety Check Before Push
- Run `git status` and confirm **none** of the following appear as staged/untracked-to-push:
  - `docs/`
  - `progress.md`
  - `FLOW.md`
  - `IMPLEMENTATION_PLAN.md`
  - `.env`
