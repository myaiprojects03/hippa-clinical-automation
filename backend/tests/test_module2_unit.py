"""Module 2 unit tests: Zero-PHI Trello card enforcement and triage normalization."""

import pytest

from app.schemas.intake import ClinicalTriageResult
from app.security.presidio import PhiLeakDetectedError
from app.services.trello_client import TrelloClient


def test_trello_card_builder_allows_strict_zero_phi_payload() -> None:
    client = TrelloClient()
    title, desc = client.build_zero_phi_card_content(
        case_id="CASE-2026-0842",
        form_type="refill_request",
        urgency_score=4,
        target_queue="Urgent Escalation",
        operational_note="Routine compounding refill submitted; awaiting clinical review.",
        known_identifiers={
            "first_name": "Elena",
            "last_name": "Vance",
            "dob": "1984-07-19",
            "email": "elena.vance@example.com",
        },
    )
    assert title == "[CASE-2026-0842] - Refill Request | Priority: High"
    assert "CASE-2026-0842" in desc
    assert "http://localhost:3000/cases/CASE-2026-0842" in desc
    assert "Elena" not in desc


def test_trello_card_builder_blocks_any_phi_leak() -> None:
    client = TrelloClient()
    known = {
        "first_name": "Marcus",
        "last_name": "Sterling",
        "dob": "1975-11-03",
        "phone": "415-555-0192",
        "email": "marcus.sterling@example.com",
    }

    leaky_notes = [
        "Patient Marcus Sterling needs an urgent refill.",
        "Call back at 415-555-0192 before dispatch.",
        "Email confirmation to marcus.sterling@example.com.",
        "DOB: 1975-11-03 verified on intake.",
        "SSN 123-45-6789 matched in chart.",
    ]
    for bad_note in leaky_notes:
        with pytest.raises(PhiLeakDetectedError):
            client.build_zero_phi_card_content(
                case_id="CASE-2026-9911",
                form_type="refill_request",
                urgency_score=3,
                target_queue="Refill Queue",
                operational_note=bad_note,
                known_identifiers=known,
            )


def test_clinical_triage_result_schema_validation() -> None:
    parsed = ClinicalTriageResult(
        chief_complaint="Refill request for topical formulation",
        allergies=["peanut oil", "sulfa"],
        requested_formulation="Progesterone 100mg cream",
        urgency_score=2,
        target_queue="Refill Queue",
        deidentified_summary="Standard compounding refill request queued for clinician review.",
    )
    assert parsed.urgency_score == 2
    assert parsed.target_queue == "Refill Queue"

    with pytest.raises(ValueError):
        ClinicalTriageResult(
            chief_complaint="Invalid urgency",
            urgency_score=9,
            target_queue="Refill Queue",
            deidentified_summary="Out of range.",
        )
