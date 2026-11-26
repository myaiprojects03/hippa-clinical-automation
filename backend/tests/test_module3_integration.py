"""Live Module 3: guardrail block, Path A API, Path B Playwright HITL approve/reject.

Needs Docker stack (Postgres, Redis, HAPI FHIR), Trello creds, and the Next.js portal on :3000.
Seeds cases directly (no Groq) so it's fast and deterministic.
"""

import json
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app.db.session import AsyncSessionLocal, redis_client
from app.main import app
from app.schemas.pharmacy import PrescriptionOrder
from app.services.pharmacy_dispatch import dispatch_order
from app.services.playwright_agent import (
    PortalAgentError,
    hitl_key,
    resume_portal_submission,
)
from tests.helpers import (
    BIEST,
    assert_trail_zero_phi,
    portal_up,
    seed_case,
    settings,
    trello,
    trello_list_of,
)


async def test_excipient_allergy_blocks_and_holds() -> None:
    case_id, patient = await seed_case(mode="api", allergies=["peanut"], lab_days_ago=5)
    order = {**BIEST, "formulation_code": "PROG-TROCHE", "dose": 100}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post(f"/api/v1/pharmacy/dispatch/{case_id}", json=order)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "hold_clinical_review"
    assert [ch["rule"] for ch in body["guardrail_report"]["checks"] if not ch["passed"]] == [
        "allergy_excipient"
    ]
    assert await trello_list_of(case_id) == trello.get_list_id("Hold - Clinical Review")
    assert "guardrails_evaluated" in await assert_trail_zero_phi(case_id, patient)


async def test_path_a_api_pharmacy_dispatch() -> None:
    case_id, patient = await seed_case(mode="api", allergies=[], lab_days_ago=None)
    order = PrescriptionOrder(**{**BIEST, "formulation_code": "LDN-CAP", "dose": 4.5})
    async with (
        AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http,
        AsyncSessionLocal() as db,
    ):
        res = await dispatch_order(db, case_id, order, redis=redis_client, pharmacy_http=http)
    assert res.status == "dispatched" and res.pharmacy_order_id.startswith("APIRX-")
    async with httpx.AsyncClient() as h:
        mr = await h.get(f"{settings.fhir_base_url}/MedicationRequest/{res.fhir_med_request_id}")
    assert mr.json()["status"] == "active"
    assert await trello_list_of(case_id) == trello.get_list_id("Completed / Shipped")
    actions = await assert_trail_zero_phi(case_id, patient)
    assert actions[-2:] == ["guardrails_evaluated", "pharmacy_order_submitted"]


@pytest.mark.skipif(not portal_up(), reason="Next.js mock portal not running on :3000")
@pytest.mark.parametrize("decision", ["approved", "rejected"])
async def test_path_b_playwright_hitl(decision: str) -> None:
    case_id, patient = await seed_case(mode="legacy_portal", allergies=["sulfa"], lab_days_ago=10)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post(f"/api/v1/pharmacy/dispatch/{case_id}", json=BIEST)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "awaiting_hitl" and body["dom_verified"] is True
        assert Path(body["screenshot_path"]).stat().st_size > 0
        state = json.loads(await redis_client.get(hitl_key(case_id)))
        assert state["status"] == "awaiting_hitl"

        # HITL gate: no decision recorded -> agent refuses to click Submit
        with pytest.raises(PortalAgentError, match="No clinician decision"):
            await resume_portal_submission(case_id, redis_client)

        r = await c.post(
            f"/api/v1/pharmacy/hitl/{case_id}/decide",
            json={"decision": decision, "clinician_id": "DR-0042"},
        )
    assert r.status_code == 200, r.text
    out = r.json()
    assert await redis_client.get(hitl_key(case_id)) is None
    actions = await assert_trail_zero_phi(case_id, patient)
    if decision == "approved":
        assert out["status"] == "dispatched" and out["pharmacy_order_id"].startswith("LRX-")
        assert await trello_list_of(case_id) == trello.get_list_id("Completed / Shipped")
        assert actions[-1] == "pharmacy_order_submitted"
    else:
        assert out["status"] == "rejected" and out["pharmacy_order_id"] is None
        assert await trello_list_of(case_id) == trello.get_list_id("Hold - Clinical Review")
        assert actions[-1] == "hitl_decision"
