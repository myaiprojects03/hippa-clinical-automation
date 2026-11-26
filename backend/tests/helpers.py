"""Shared live-test helpers: seed a triaged case without calling Groq, inspect results."""

import json
import random
import string
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select

from app.config import get_settings
from app.db.models import AuditLog, ClinicalCase, PatientVault
from app.db.session import AsyncSessionLocal
from app.schemas.intake import ConnecteamWebhookPayload
from app.security.presidio import assert_zero_phi
from app.services.fhir_client import FhirClient
from app.services.phi_gateway import ingest_and_redact_phi
from app.services.trello_client import TrelloClient

settings = get_settings()
fhir = FhirClient()
trello = TrelloClient()
created_cards: list[str] = []


def portal_up() -> bool:
    try:
        return httpx.get(f"{settings.mock_pharmacy_url}/login", timeout=5).status_code == 200
    except httpx.HTTPError:
        return False


async def seed_case(
    *, mode: str, allergies: list[str], lab_days_ago: int | None
) -> tuple[str, dict[str, str]]:
    suffix = "".join(random.choices(string.ascii_lowercase, k=6)).capitalize()
    patient = {
        "first_name": "Marisol",
        "last_name": f"Quenby{suffix}",
        "dob": "1979-06-14",
        "phone": "(415) 555-0199",
        "email": f"mq.{suffix.lower()}@example.org",
    }
    payload = ConnecteamWebhookPayload(
        form_type="refill_request",
        patient=patient,  # type: ignore[arg-type]
        clinical_notes="Requesting routine compounded hormone refill.",
        reported_allergies=allergies,
        pharmacy_mode=mode,  # type: ignore[arg-type]
    )
    async with AsyncSessionLocal() as db:
        red = await ingest_and_redact_phi(db, payload)
        fhir_pid, _ = await fhir.find_or_create_patient(
            identifiers=patient, patient_token=red.patient_token
        )
        await fhir.sync_allergies(fhir_patient_id=fhir_pid, allergies=allergies)
        if lab_days_ago is not None:
            when = (datetime.now(UTC) - timedelta(days=lab_days_ago)).date().isoformat()
            async with httpx.AsyncClient() as http:
                r = await http.post(
                    f"{settings.fhir_base_url}/DiagnosticReport",
                    json={
                        "resourceType": "DiagnosticReport",
                        "status": "final",
                        "code": {"text": "Hormone panel"},
                        "subject": {"reference": f"Patient/{fhir_pid}"},
                        "effectiveDateTime": when,
                    },
                )
                assert r.status_code == 201, r.text
        card = await trello.create_zero_phi_card(
            case_id=red.case_id,
            form_type="refill_request",
            target_queue="Refill Queue",
            urgency_score=2,
            operational_note="Routine refill",
            known_identifiers=patient,
        )
        created_cards.append(card["card_id"])
        vault = await db.scalar(
            select(PatientVault).where(PatientVault.patient_token == red.patient_token)
        )
        case = await db.scalar(select(ClinicalCase).where(ClinicalCase.case_id == red.case_id))
        assert vault and case
        vault.fhir_patient_id = fhir_pid
        case.trello_card_id = card["card_id"]
        case.trello_list = "Refill Queue"
        case.status = "triaged"
        await db.commit()
    return red.case_id, patient


async def assert_trail_zero_phi(case_id: str, patient: dict[str, str]) -> list[str]:
    async with AsyncSessionLocal() as db:
        rows = (
            await db.scalars(
                select(AuditLog).where(AuditLog.case_id == case_id).order_by(AuditLog.id)
            )
        ).all()
    for row in rows:
        assert_zero_phi(json.dumps(row.details_json), context="test", known_identifiers=patient)
    return [r.action for r in rows]


async def trello_list_of(case_id: str) -> str:
    async with AsyncSessionLocal() as db:
        case = await db.scalar(select(ClinicalCase).where(ClinicalCase.case_id == case_id))
    assert case and case.trello_card_id
    card = await trello.get_card(case.trello_card_id)
    assert_zero_phi(f"{card['name']}\n{card['desc']}", context="test")
    return str(card["idList"])


BIEST = {
    "formulation_code": "BIEST-CREAM",
    "dose": 2.5,
    "dose_unit": "mg/day",
    "quantity": 30,
    "refills": 2,
    "directions": "Apply 1 click to inner arm nightly",
}
