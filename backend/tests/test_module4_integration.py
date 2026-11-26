"""Live Module 4: lab gating (abnormal pause, normal unblocks lab recency) + SOP RAG copilot."""

from datetime import UTC, datetime, timedelta

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.db.models import ClinicalCase, PatientVault
from app.db.session import AsyncSessionLocal, redis_client
from app.main import app
from app.schemas.pharmacy import PrescriptionOrder
from app.services.pharmacy_dispatch import dispatch_order
from app.services.sop_rag import SOP_DIR, chunk_markdown, ingest_sops, query_sop_copilot, retrieve
from tests.helpers import BIEST, assert_trail_zero_phi, seed_case, trello, trello_list_of


async def _fhir_pid(case_id: str) -> str:
    async with AsyncSessionLocal() as db:
        case = await db.scalar(select(ClinicalCase).where(ClinicalCase.case_id == case_id))
        assert case
        vault = await db.scalar(
            select(PatientVault).where(PatientVault.patient_token == case.patient_token)
        )
    assert vault and vault.fhir_patient_id
    return vault.fhir_patient_id


def _report(fhir_pid: str, flag: str, days_ago: int = 1) -> dict:
    return {
        "resourceType": "DiagnosticReport",
        "status": "final",
        "code": {"text": "Hormone panel"},
        "subject": {"reference": f"Patient/{fhir_pid}"},
        "effectiveDateTime": (datetime.now(UTC) - timedelta(days=days_ago)).date().isoformat(),
        "contained": [
            {
                "resourceType": "Observation",
                "id": "hct",
                "status": "final",
                "code": {"text": "Hematocrit"},
                "valueQuantity": {"value": 55 if flag == "H" else 44, "unit": "%"},
                "interpretation": [
                    {
                        "coding": [
                            {
                                "system": "http://terminology.hl7.org/CodeSystem/v3-ObservationInterpretation",
                                "code": flag,
                            }
                        ]
                    }
                ],
            }
        ],
        "result": [{"reference": "#hct"}],
    }


async def test_abnormal_lab_pauses_pending_order_and_blocks_dispatch() -> None:
    case_id, patient = await seed_case(mode="api", allergies=[], lab_days_ago=10)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post("/api/v1/labs/webhook", json=_report(await _fhir_pid(case_id), "H"))
        assert r.status_code == 200, r.text
        assert r.json()["abnormal_flags"] == ["H"]
        assert r.json()["paused_case_ids"] == [case_id]

        r = await c.post(f"/api/v1/pharmacy/dispatch/{case_id}", json=BIEST)
        assert r.status_code == 409  # paused cases cannot be dispatched

        detail = (await c.get(f"/api/v1/cases/{case_id}")).json()
        assert detail["status"] == "lab_review_required"
    assert await trello_list_of(case_id) == trello.get_list_id("Lab Review Required")
    assert (await assert_trail_zero_phi(case_id, patient))[-1] == "lab_gating_hold"


async def test_normal_lab_is_filed_and_satisfies_lab_recency() -> None:
    case_id, _ = await seed_case(mode="api", allergies=[], lab_days_ago=None)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        r = await http.post("/api/v1/labs/webhook", json=_report(await _fhir_pid(case_id), "N", 3))
        assert r.status_code == 200, r.text
        assert r.json()["paused_case_ids"] == []

        # The filed report is what the 90-day guardrail now sees.
        async with AsyncSessionLocal() as db:
            res = await dispatch_order(
                db, case_id, PrescriptionOrder(**BIEST), redis=redis_client, pharmacy_http=http
            )
    assert res.guardrail_report.passed, res.guardrail_report
    assert res.status == "dispatched"


async def test_lab_webhook_unknown_patient_404() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post("/api/v1/labs/webhook", json=_report("does-not-exist", "H"))
    assert r.status_code == 404


def test_chunk_markdown_splits_sections() -> None:
    title, sections = chunk_markdown((SOP_DIR / "03_lab_recency_requirements.md").read_text())
    assert title == "SOP-03 Bloodwork Recency Requirements"
    assert [s for s, _ in sections][:2] == ["Rule", "Exempt Formulations"]


async def test_sop_ingest_retrieve_and_grounded_answer() -> None:
    async with AsyncSessionLocal() as db:
        assert await ingest_sops(db) >= 40
        top = await retrieve(db, "How old can bloodwork be before a hormone order is blocked?")
        assert top[0].source_file == "03_lab_recency_requirements.md"

        ans = await query_sop_copilot(db, "What is the maximum age of bloodwork for Bi-Est cream?")
    assert "90" in ans.answer
    assert any(c.source_file == "03_lab_recency_requirements.md" for c in ans.citations)

    async with AsyncSessionLocal() as db:
        off_topic = await query_sop_copilot(db, "What is the clinic's parking policy?")
    assert "do not cover" in off_topic.answer.lower()
