"""Module 4A: abnormal lab results (H/L) automatically pause the patient's pending orders."""

from typing import Any

import redis.asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ClinicalCase, PatientVault
from app.schemas.lab import DiagnosticReportWebhook, LabWebhookResponse
from app.security.audit import log_audit_event
from app.services.fhir_client import FhirClient
from app.services.pharmacy_dispatch import move_case_card
from app.services.phi_gateway import get_vaulted_patient_identifiers
from app.services.playwright_agent import abandon_portal_session
from app.services.trello_client import TrelloClient

# HL7 v3 ObservationInterpretation: high/low and their critical variants, plus generic abnormal.
ABNORMAL_CODES = {"H", "L", "HH", "LL", "A", "AA"}
# Everything not yet sent to a pharmacy. Paused regardless of form type: safer than refills only.
PENDING_STATUSES = {"triaged", "hold_clinical_review", "awaiting_hitl"}
LAB_LIST = "Lab Review Required"


class UnknownPatientError(LookupError):
    pass


def inspect_abnormal_flags(report: dict[str, Any]) -> list[str]:
    """Collect abnormal interpretation codes from contained Observations."""
    flags: set[str] = set()
    for obs in report.get("contained") or []:
        if obs.get("resourceType") != "Observation":
            continue
        for interp in obs.get("interpretation") or []:
            for coding in interp.get("coding") or []:
                code = str(coding.get("code", "")).upper()
                if code in ABNORMAL_CODES:
                    flags.add(code)
    return sorted(flags)


async def process_diagnostic_report(
    db: AsyncSession,
    payload: DiagnosticReportWebhook,
    *,
    redis: aioredis.Redis,
    fhir: FhirClient | None = None,
    trello: TrelloClient | None = None,
) -> LabWebhookResponse:
    fhir = fhir or FhirClient()
    trello = trello or TrelloClient()
    report = payload.model_dump(exclude_none=True)

    fhir_pid = payload.subject.get("reference", "").removeprefix("Patient/")
    vault = await db.scalar(select(PatientVault).where(PatientVault.fhir_patient_id == fhir_pid))
    if not fhir_pid or vault is None:
        raise UnknownPatientError(fhir_pid or "missing subject")
    ids = await get_vaulted_patient_identifiers(db, vault.patient_token) or {}

    report_id = payload.id or await fhir.post_diagnostic_report(report)
    flags = inspect_abnormal_flags(report)

    async def audit(action: str, status: str, case_id: str | None, details: dict[str, Any]):
        await log_audit_event(
            db,
            service_name="lab_gating",
            action=action,
            status=status,
            case_id=case_id,
            patient_token=vault.patient_token,
            details={"fhir_report_id": report_id, **details},
            known_identifiers=ids,
        )

    paused: list[str] = []
    if not flags:
        await audit("lab_result_normal", "success", None, {})
    else:
        cases = (
            await db.scalars(
                select(ClinicalCase).where(
                    ClinicalCase.patient_token == vault.patient_token,
                    ClinicalCase.status.in_(PENDING_STATUSES),
                )
            )
        ).all()
        for case in cases:
            if case.status == "awaiting_hitl":
                await abandon_portal_session(case.case_id, redis)
            if case.fhir_med_request_id:
                await fhir.update_medication_status(case.fhir_med_request_id, "on-hold")
            case.status = "lab_review_required"
            await move_case_card(
                trello, case, LAB_LIST, "Abnormal lab result received; order paused", ids
            )
            await audit("lab_gating_hold", "blocked", case.case_id, {"abnormal_flags": flags})
            paused.append(case.case_id)
        if not paused:
            details = {"abnormal_flags": flags}
            await audit("lab_abnormal_no_pending_orders", "success", None, details)

    await db.commit()
    return LabWebhookResponse(
        fhir_report_id=report_id,
        patient_token=vault.patient_token,
        abnormal_flags=flags,
        paused_case_ids=paused,
    )
