"""Module 3 orchestrator: guardrails -> Path A (API) or Path B (Playwright + HITL)."""

import json
from datetime import UTC, date, datetime
from typing import Any

import httpx
import redis.asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ClinicalCase, PatientVault
from app.schemas.pharmacy import (
    DispatchResponse,
    HitlDecisionRequest,
    HitlDecisionResponse,
    MockPharmacyOrderRequest,
    PrescriptionOrder,
)
from app.security.audit import log_audit_event
from app.services.fhir_client import FhirClient
from app.services.guardrails import FORMULARY, run_clinical_guardrails
from app.services.pharmacy_api import dispatch_api_pharmacy_order
from app.services.phi_gateway import get_vaulted_patient_identifiers
from app.services.playwright_agent import (
    decision_key,
    resume_portal_submission,
    run_legacy_portal_agent,
)
from app.services.trello_client import TrelloClient

DISPATCHABLE_STATUSES = {"triaged", "hold_clinical_review"}
HOLD_LIST = "Hold - Clinical Review"
DONE_LIST = "Completed / Shipped"


class CaseNotFoundError(LookupError):
    pass


class CaseStateError(RuntimeError):
    pass


async def _load_case(db: AsyncSession, case_id: str) -> ClinicalCase:
    case = await db.scalar(select(ClinicalCase).where(ClinicalCase.case_id == case_id))
    if case is None:
        raise CaseNotFoundError(case_id)
    return case


async def move_case_card(
    trello: TrelloClient,
    case: ClinicalCase,
    list_name: str,
    comment: str,
    ids: dict[str, Any],
) -> None:
    if case.trello_card_id:
        await trello.move_card(
            card_id=case.trello_card_id,
            target_list_name=list_name,
            comment=comment,
            known_identifiers=ids,
        )
        case.trello_list = list_name


async def dispatch_order(
    db: AsyncSession,
    case_id: str,
    order: PrescriptionOrder,
    *,
    redis: aioredis.Redis,
    fhir: FhirClient | None = None,
    trello: TrelloClient | None = None,
    pharmacy_http: httpx.AsyncClient | None = None,
    today: date | None = None,
) -> DispatchResponse:
    fhir = fhir or FhirClient()
    trello = trello or TrelloClient()
    case = await _load_case(db, case_id)
    if case.status not in DISPATCHABLE_STATUSES:
        raise CaseStateError(f"{case_id} is '{case.status}', cannot dispatch")

    vault = await db.scalar(
        select(PatientVault).where(PatientVault.patient_token == case.patient_token)
    )
    ids = await get_vaulted_patient_identifiers(db, case.patient_token)
    if vault is None or ids is None or not vault.fhir_patient_id:
        raise CaseStateError(f"{case_id} has no EMR patient; run intake first")

    async def audit(action: str, status: str, details: dict[str, Any]) -> None:
        await log_audit_event(
            db,
            service_name="pharmacy_dispatch",
            action=action,
            status=status,
            case_id=case_id,
            patient_token=case.patient_token,
            details=details,
            known_identifiers=ids,
        )

    # 1. Deterministic guardrails against live EMR data
    report = run_clinical_guardrails(
        order,
        emr_allergies=await fhir.get_patient_allergies(vault.fhir_patient_id),
        latest_lab_date=await fhir.get_latest_lab_date(vault.fhir_patient_id),
        today=today or datetime.now(UTC).date(),
    )
    formulation = FORMULARY.get(order.formulation_code)
    case.guardrail_report_json = report.model_dump()
    case.fhir_med_request_id = await fhir.create_medication_request(
        fhir_patient_id=vault.fhir_patient_id,
        case_id=case_id,
        formulation_name=formulation.name if formulation else order.formulation_code,
        order=order,
        status="draft" if report.passed else "on-hold",
    )
    await audit(
        "guardrails_evaluated",
        "success" if report.passed else "blocked",
        {"formulation_code": order.formulation_code, "failed_rules": report.failed_rules},
    )

    def response(**kw: Any) -> DispatchResponse:
        return DispatchResponse(
            case_id=case_id,
            status=case.status,
            pharmacy_mode=case.pharmacy_mode or "legacy_portal",
            guardrail_report=report,
            fhir_med_request_id=case.fhir_med_request_id or "",
            **kw,
        )

    if not report.passed or formulation is None:
        case.status = "hold_clinical_review"
        rules = ", ".join(report.failed_rules)
        await move_case_card(trello, case, HOLD_LIST, f"Guardrails blocked dispatch: {rules}", ids)
        await db.commit()
        return response()

    # 2a. Path A: API pharmacy
    if case.pharmacy_mode == "api":
        order_id = await dispatch_api_pharmacy_order(
            MockPharmacyOrderRequest(
                case_id=case_id, patient_token=case.patient_token, **order.model_dump()
            ),
            http=pharmacy_http,
        )
        await fhir.update_medication_status(
            case.fhir_med_request_id, "active", pharmacy_order_id=order_id
        )
        case.pharmacy_order_id = order_id
        case.status = "dispatched"
        details = {"mode": "api", "pharmacy_order_id": order_id}
        await audit("pharmacy_order_submitted", "success", details)
        note = f"Pharmacy API confirmed order {order_id}"
        await move_case_card(trello, case, DONE_LIST, note, ids)
        await db.commit()
        return response(pharmacy_order_id=order_id)

    # 2b. Path B: legacy portal -> prefill, verify, screenshot, pause for HITL
    result = await run_legacy_portal_agent(
        case_id=case_id, identifiers=ids, order=order, formulation=formulation, redis=redis
    )
    case.screenshot_path = result.screenshot_path
    if not result.dom_verified:
        case.status = "hold_clinical_review"
        await fhir.update_medication_status(case.fhir_med_request_id, "on-hold")
        await audit("portal_dom_assertion_failed", "blocked", {"fields": result.mismatched_fields})
        await move_case_card(trello, case, HOLD_LIST, "Portal prefill failed DOM verification", ids)
    else:
        case.status = "awaiting_hitl"
        await audit("portal_prefilled_awaiting_hitl", "paused", {"dom_verified": True})
        await move_case_card(
            trello, case, "Approved for Pharmacy", "Awaiting clinician HITL approval", ids
        )
    await db.commit()
    return response(screenshot_path=result.screenshot_path, dom_verified=result.dom_verified)


async def decide_hitl(
    db: AsyncSession,
    case_id: str,
    req: HitlDecisionRequest,
    *,
    redis: aioredis.Redis,
    fhir: FhirClient | None = None,
    trello: TrelloClient | None = None,
) -> HitlDecisionResponse:
    fhir = fhir or FhirClient()
    trello = trello or TrelloClient()
    case = await _load_case(db, case_id)
    if case.status != "awaiting_hitl":
        raise CaseStateError(f"{case_id} is '{case.status}', not awaiting HITL")
    ids = await get_vaulted_patient_identifiers(db, case.patient_token) or {}

    await redis.set(
        decision_key(case_id),
        json.dumps({**req.model_dump(), "decided_at": datetime.now(UTC).isoformat()}),
    )
    await log_audit_event(
        db,
        service_name="clinician_hitl",
        action="hitl_decision",
        status=req.decision,
        case_id=case_id,
        patient_token=case.patient_token,
        details={"clinician_id": req.clinician_id},
        known_identifiers=ids,
    )

    order_id = await resume_portal_submission(case_id, redis, ids)
    med_id = case.fhir_med_request_id or ""
    if order_id:
        await fhir.update_medication_status(med_id, "active", pharmacy_order_id=order_id)
        case.pharmacy_order_id = order_id
        case.status = "dispatched"
        details = {"mode": "legacy_portal", "pharmacy_order_id": order_id}
        await log_audit_event(
            db,
            service_name="playwright_agent",
            action="pharmacy_order_submitted",
            status="success",
            case_id=case_id,
            patient_token=case.patient_token,
            details=details,
            known_identifiers=ids,
        )
        await move_case_card(trello, case, DONE_LIST, f"Legacy portal order {order_id}", ids)
    else:
        await fhir.update_medication_status(med_id, "cancelled")
        case.status = "rejected"
        await move_case_card(trello, case, HOLD_LIST, "Clinician rejected portal submission", ids)
    await db.commit()
    return HitlDecisionResponse(case_id=case_id, status=case.status, pharmacy_order_id=order_id)
