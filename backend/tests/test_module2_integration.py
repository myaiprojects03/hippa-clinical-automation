"""Live Module 2 integration tests against real Groq API, HAPI FHIR R4, Trello, and Postgres."""

import json

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

from app.db.init_db import init_db
from app.db.models import AuditLog, ClinicalCase, PatientVault
from app.db.session import AsyncSessionLocal, engine
from app.main import app
from app.security.presidio import assert_zero_phi
from app.services.trello_client import TrelloClient


@pytest.mark.asyncio
async def test_full_intake_pipeline_live_groq_fhir_trello_and_dedup() -> None:
    await init_db(engine)
    trello = TrelloClient()
    created_card_ids: list[str] = []
    created_case_ids: list[str] = []
    patient_token: str | None = None

    patient_data = {
        "first_name": "Clara",
        "last_name": "IntegrationHollis",
        "dob": "1981-03-22",
        "ssn": "321-54-9876",
        "phone": "(312) 555-0144",
        "email": "clara.hollis@testclinic.org",
        "address": "910 Michigan Avenue, Suite 12",
    }

    payload_1 = {
        "form_type": "refill_request",
        "patient": patient_data,
        "clinical_notes": (
            "Clara IntegrationHollis (DOB: 1981-03-22, SSN 321-54-9876, phone (312) 555-0144, "
            "email clara.hollis@testclinic.org, address 910 Michigan Avenue, Suite 12) "
            "is requesting a routine refill of compounded bioidentical progesterone 100mg cream. "
            "Patient mentions mild allergy to peanut oil. No acute distress or urgent symptoms."
        ),
        "reported_allergies": ["peanut oil"],
        "requested_formulation": "Progesterone 100mg/mL topical cream",
        "pharmacy_mode": "legacy_portal",
    }

    payload_2_dup = {
        "form_type": "symptom_checkin",
        "patient": {**patient_data, "last_name": "  integrationhollis "},
        "clinical_notes": (
            "Follow-up check-in for Clara IntegrationHollis (DOB: 1981-03-22). "
            "Reports severe sudden chest tightness, shortness of breath, and dizziness today."
        ),
        "reported_allergies": ["peanut oil"],
        "requested_formulation": None,
        "pharmacy_mode": "legacy_portal",
    }

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            r1 = await client.post("/api/v1/intake/connecteam", json=payload_1)
            assert r1.status_code == 200, r1.text
            d1 = r1.json()
            created_card_ids.append(d1["trello_card_id"])
            created_case_ids.append(d1["case_id"])
            patient_token = d1["patient_token"]

            r2 = await client.post("/api/v1/intake/connecteam", json=payload_2_dup)
            assert r2.status_code == 200, r2.text
            d2 = r2.json()
            created_card_ids.append(d2["trello_card_id"])
            created_case_ids.append(d2["case_id"])

        # 1. Verify Vault + HAPI FHIR Deterministic Deduplication
        assert d1["patient_token"] == d2["patient_token"]
        assert d2["is_existing_patient"] is True
        assert d1["fhir_patient_id"] == d2["fhir_patient_id"]
        assert d2["fhir_patient_deduplicated"] is True
        assert d1["fhir_doc_id"] != d2["fhir_doc_id"]

        # 2. Verify AI Triage Queue Routing (Routine Refill vs Urgent Escalation)
        assert d1["trello_list"] == "Refill Queue"
        assert d2["trello_list"] == "Urgent Escalation"
        assert d2["triage"]["urgency_score"] >= 4
        assert "peanut oil" in [a.lower() for a in d1["triage"]["allergies"]]

        # 3. Fetch LIVE Trello Cards back from Trello API and verify ZERO PHI!
        for card_id in created_card_ids:
            live_card = await trello.get_card(card_id)
            combined = f"{live_card['name']}\n{live_card['desc']}"
            assert_zero_phi(combined, context="live_trello_card", known_identifiers=patient_data)
            for secret in [
                "Clara",
                "IntegrationHollis",
                "1981-03-22",
                "321-54-9876",
                "555-0144",
                "clara.hollis@testclinic.org",
                "910 Michigan",
            ]:
                assert secret not in combined

        # 4. Verify Unbroken Chronological Audit Trail (Zero PHI in DB)
        async with AsyncSessionLocal() as db:
            audits = (
                await db.scalars(
                    select(AuditLog)
                    .where(AuditLog.case_id == d1["case_id"])
                    .order_by(AuditLog.id.asc())
                )
            ).all()
            actions = [row.action for row in audits]
            assert actions == [
                "phi_redacted_and_vaulted",
                "ai_triage_completed",
                "emr_synced",
                "trello_card_created",
            ]
            for row in audits:
                assert_zero_phi(
                    json.dumps(row.details_json),
                    context="db_audit_log",
                    known_identifiers=patient_data,
                )

            case_row = await db.scalar(
                select(ClinicalCase).where(ClinicalCase.case_id == d1["case_id"])
            )
            assert case_row is not None
            assert case_row.status == "triaged"
            assert case_row.trello_card_id == d1["trello_card_id"]

            vault_row = await db.scalar(
                select(PatientVault).where(PatientVault.patient_token == patient_token)
            )
            assert vault_row is not None
            assert vault_row.fhir_patient_id == d1["fhir_patient_id"]
    finally:
        # Clean up live Trello test cards and DB rows so test runs are repeatable and clean
        for card_id in created_card_ids:
            try:
                await trello.delete_card(card_id)
            except Exception:
                pass
        if patient_token:
            async with AsyncSessionLocal() as db:
                await db.execute(
                    text("DELETE FROM audit_logs WHERE patient_token = :pt"),
                    {"pt": patient_token},
                )
                await db.execute(
                    text("DELETE FROM clinical_cases WHERE patient_token = :pt"),
                    {"pt": patient_token},
                )
                await db.execute(
                    text("DELETE FROM patient_vault WHERE patient_token = :pt"),
                    {"pt": patient_token},
                )
                await db.commit()
