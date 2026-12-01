# Free demo deployment (Vercel)

Live: dashboard https://hipaa-frontend-two.vercel.app, API https://hipaa-backend.vercel.app (`/docs`).

| Part | Host |
| :--- | :--- |
| Frontend: dashboard, mock pharmacy portal, browser agent (`/api/portal-agent`, serverless Chromium) | Vercel project `hipaa-frontend`, root `frontend/` |
| Backend: FastAPI | Vercel project `hipaa-backend`, root `backend/` (Python 3.12, `app/main.py` auto-detected) |
| Postgres + pgvector | Neon (Vercel Marketplace, free) |
| Redis (HITL state, screenshots, rotated Trello tokens) | Upstash (Vercel Marketplace, free) |
| FHIR R4 | Public HAPI test server `https://hapi.fhir.org/baseR4` (anyone can read it) |
| n8n | Not hosted. The dashboard's **Send Test Data** page posts to the same backend endpoints the n8n webhooks call. |

Synthetic data only: none of these free tiers sign a HIPAA BAA, and the public FHIR server is world-readable.

## How the HITL pause works without a long-lived server

Dispatch runs the browser agent once: it fills the portal, the backend checks every review field against the
EMR prescription, and a screenshot is stored in Redis. The browser then closes. On **Approve**, the agent fills
the portal again from the same prescription, re-checks every field, and clicks Submit only if all of them still
match.

## Environment variables

**hipaa-backend**

| Variable | Value |
| :--- | :--- |
| `DATABASE_URL` | Neon **unpooled** URL rewritten as `postgresql+asyncpg://USER:PASS@HOST/DB?ssl=require` (asyncpg rejects `sslmode`/`channel_binding`) |
| `REDIS_URL` | Upstash `rediss://default:TOKEN@HOST:6379` |
| `FHIR_BASE_URL` | `https://hapi.fhir.org/baseR4` |
| `FRONTEND_URL` | `https://<frontend>.vercel.app` (CORS) |
| `MOCK_PHARMACY_URL` | `https://<frontend>.vercel.app/mock-pharmacy` |
| `PORTAL_AGENT_URL` | `https://<frontend>.vercel.app/api/portal-agent` |
| `PORTAL_AGENT_SECRET` | random string, same value as in the frontend |
| `PHARMACY_API_URL` | `https://<backend>.vercel.app/api/v1/pharmacy/mock-api/orders` |
| `PHI_AES256_KEY`, `GROQ_*`, `TRELLO_*` | as in `.env` |

**hipaa-frontend**: `NEXT_PUBLIC_API_URL=https://<backend>.vercel.app` and `PORTAL_AGENT_SECRET`.

Local runs of the agent need `CHROME_EXECUTABLE_PATH` (any Chromium) and `PORTAL_AGENT_SECRET` in
`frontend/.env.local`.

## Deploy

```bash
cd backend  && vercel deploy --prod
cd frontend && vercel deploy --prod
```

Tables and SOP embeddings are created on the backend's first start (FastAPI lifespan).
