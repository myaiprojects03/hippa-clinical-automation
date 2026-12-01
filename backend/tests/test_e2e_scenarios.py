"""15 synthetic end-to-end scenarios (backend/data/synthetic_patients.json).

Each runs the real path: intake (Groq triage) -> lab webhook -> guardrails + dispatch
(API or Playwright portal) -> HITL decision -> lab gating, then asserts final status,
blocked rules, Trello list, Zero-PHI everywhere, and the exact unbroken audit trail.
Needs the Docker stack, Groq + Trello creds, and the Next.js portal on :3000.
"""

import copy
import json
import random
import string
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.db.models import ClinicalCase
from app.db.session import AsyncSessionLocal, redis_client
from app.main import app
from app.schemas.pharmacy import PrescriptionOrder
from app.services.pharmacy_dispatch import dispatch_order
from app.services.playwright_agent import hitl_key
from tests.helpers import assert_trail_zero_phi, created_cards, portal_up, trello, trello_list_of

DATA = Path(__file__).resolve().parents[1] / "data" / "synthetic_patients.json"
SCENARIOS: list[dict[str, Any]] = json.loads(DATA.read_text())["scenarios"]
RUN = "".join(random.choices(string.ascii_lowercase, k=5))  # keeps re-runs out of FHIR dedup


def _with_run_suffix(intake: dict[str, Any]) -> dict[str, Any]:
    intake = copy.deepcopy(intake)
    p = intake["patient"]
    old, new = p["last_name"], f"{p['last_name']}{RUN.capitalize()}"
    p["last_name"] = new
    p["email"] = p["email"].replace(old.lower(), new.lower())
    intake["clinical_notes"] = intake["clinical_notes"].replace(old, new)
    return intake


def _lab(fhir_pid: str, days_ago: int, flag: str) -> dict[str, Any]:
    return {
        "resourceType": "DiagnosticReport",
        "status": "final",
        "code": {"text": "Hormone panel"},
        "subject": {"reference": f"Patient/{fhir_pid}"},
        "effectiveDateTime": (datetime.now(UTC) - timedelta(days=days_ago)).date().isoformat(),
        "contained": [
            {
                "resourceType": "Observation",
                "id": "o1",
                "status": "final",
                "code": {"text": "Total testosterone"},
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
        "result": [{"reference": "#o1"}],
    }


@pytest.mark.parametrize("sc", SCENARIOS, ids=[s["id"] for s in SCENARIOS])
async def test_scenario(sc: dict[str, Any]) -> None:
    if sc["intake"]["pharmacy_mode"] == "legacy_portal" and sc.get("order"):
        assert portal_up(), "Next.js mock portal must be running on :3000"
    exp = sc["expect"]
    intake = _with_run_suffix(sc["intake"])
    patient = intake["patient"]

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        # 1. Intake webhook (PHI vault + Groq triage + FHIR + Trello)
        r = await c.post("/api/v1/intake/connecteam", json=intake)
        assert r.status_code == 200, r.text
        first = r.json()
        created_cards.append(first["trello_card_id"])
        case_id, fhir_pid = first["case_id"], first["fhir_patient_id"]

        if sc.get("repeat_intake"):
            r = await c.post("/api/v1/intake/connecteam", json=intake)
            assert r.status_code == 200, r.text
            second = r.json()
            created_cards.append(second["trello_card_id"])
            assert second["is_existing_patient"] is True
            assert second["patient_token"] == first["patient_token"]
            assert second["fhir_patient_id"] == fhir_pid

        if "min_urgency" in exp:
            assert first["triage"]["urgency_score"] >= exp["min_urgency"]

        # 2. Lab results arriving before the order
        for lab in sc.get("labs_before", []):
            report_json = _lab(fhir_pid, lab["days_ago"], lab["flag"])
            r = await c.post("/api/v1/labs/webhook", json=report_json)
            assert r.status_code == 200, r.text

        # 3. Guardrails + dispatch (Path A via in-process mock pharmacy, Path B via Playwright)
        report = None
        if sc.get("order"):
            async with AsyncSessionLocal() as db:
                res = await dispatch_order(
                    db,
                    case_id,
                    PrescriptionOrder(**sc["order"]),
                    redis=redis_client,
                    pharmacy_http=c,
                )
            report = res.guardrail_report
            if res.status == "awaiting_hitl":
                assert res.dom_verified is True
                assert await redis_client.strlen(res.screenshot_path or "") > 0

        # 4. Clinician HITL decision
        if sc.get("hitl_decision"):
            r = await c.post(
                f"/api/v1/pharmacy/hitl/{case_id}/decide",
                json={"decision": sc["hitl_decision"], "clinician_id": "DR-0042"},
            )
            assert r.status_code == 200, r.text

        # 5. Lab results arriving after the order
        for lab in sc.get("labs_after", []):
            report_json = _lab(fhir_pid, lab["days_ago"], lab["flag"])
            r = await c.post("/api/v1/labs/webhook", json=report_json)
            assert r.status_code == 200, r.text
            assert case_id in r.json()["paused_case_ids"]

    # --- Assertions ---
    async with AsyncSessionLocal() as db:
        case = await db.scalar(select(ClinicalCase).where(ClinicalCase.case_id == case_id))
    assert case is not None
    assert case.status == exp["status"]
    if exp["failed_rules"] is not None:
        assert report is not None and report.failed_rules == exp["failed_rules"]
    if exp.get("order_prefix"):
        assert (case.pharmacy_order_id or "").startswith(exp["order_prefix"])
    if exp.get("hitl_closed"):
        assert await redis_client.get(hitl_key(case_id)) is None

    card_list = await trello_list_of(case_id)  # also asserts the card is Zero-PHI
    if exp["trello_list"]:
        assert card_list == trello.get_list_id(exp["trello_list"])

    trail = await assert_trail_zero_phi(case_id, patient)
    assert trail == exp["trail"], f"audit trail mismatch: {trail}"
