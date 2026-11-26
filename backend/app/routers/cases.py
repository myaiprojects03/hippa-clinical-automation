"""Module 5 HTTP router: case queue, split-view detail, screenshot, audit trail, formulary."""

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditLog, ClinicalCase
from app.db.session import get_db
from app.schemas.cases import AuditLogOut, CaseDetail, CaseSummary, FormularyItem
from app.services.fhir_client import FhirClient, FhirClientError
from app.services.guardrails import FORMULARY

router = APIRouter(prefix="/api/v1", tags=["dashboard"])
Db = Annotated[AsyncSession, Depends(get_db)]


async def _case_or_404(db: AsyncSession, case_id: str) -> ClinicalCase:
    case = await db.scalar(select(ClinicalCase).where(ClinicalCase.case_id == case_id))
    if case is None:
        raise HTTPException(404, f"Case {case_id} not found")
    return case


@router.get("/cases", response_model=list[CaseSummary])
async def list_cases(db: Db, status: str | None = None, limit: int = Query(200, le=1000)):
    stmt = select(ClinicalCase).order_by(ClinicalCase.updated_at.desc()).limit(limit)
    if status:
        stmt = stmt.where(ClinicalCase.status == status)
    return (await db.scalars(stmt)).all()


@router.get("/cases/{case_id}", response_model=CaseDetail)
async def get_case(case_id: str, db: Db) -> CaseDetail:
    case = await _case_or_404(db, case_id)
    detail = CaseDetail.model_validate(case, from_attributes=True)
    detail.screenshot_available = bool(case.screenshot_path and Path(case.screenshot_path).exists())
    if case.fhir_med_request_id:
        try:
            detail.prescription = await FhirClient().get_medication_request(
                case.fhir_med_request_id
            )
        except FhirClientError as exc:
            raise HTTPException(502, str(exc)) from exc
    return detail


@router.get("/cases/{case_id}/screenshot")
async def get_screenshot(case_id: str, db: Db) -> FileResponse:
    case = await _case_or_404(db, case_id)
    if not case.screenshot_path or not Path(case.screenshot_path).exists():
        raise HTTPException(404, "No screenshot for this case")
    # Contains PHI (portal shows demographics): never cache outside the clinician's browser.
    return FileResponse(
        case.screenshot_path, media_type="image/png", headers={"Cache-Control": "no-store"}
    )


@router.get("/audit-logs", response_model=list[AuditLogOut])
async def list_audit_logs(
    db: Db,
    case_id: str | None = None,
    service_name: str | None = None,
    status: str | None = None,
    limit: int = Query(500, le=5000),
):
    stmt = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    for col, val in (
        (AuditLog.case_id, case_id),
        (AuditLog.service_name, service_name),
        (AuditLog.status, status),
    ):
        if val:
            stmt = stmt.where(col == val)
    return (await db.scalars(stmt)).all()


@router.get("/pharmacy/formulary", response_model=list[FormularyItem])
async def formulary() -> list[FormularyItem]:
    return [
        FormularyItem(
            code=code,
            name=f.name,
            actives=f.actives,
            excipients=list(f.excipients),
            dose_unit=f.dose_unit,
            min_dose=f.min_dose,
            max_dose=f.max_dose,
            requires_recent_labs=f.requires_recent_labs,
        )
        for code, f in FORMULARY.items()
    ]
