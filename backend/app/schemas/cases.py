"""Schemas for Module 5: clinician dashboard read APIs (de-identified only)."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class CaseSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    case_id: str
    form_type: str
    status: str
    urgency_score: int
    trello_list: str | None
    pharmacy_mode: str | None
    created_at: datetime
    updated_at: datetime


class CaseDetail(CaseSummary):
    sanitized_summary: str
    triage_json: dict[str, Any] | None
    guardrail_report_json: dict[str, Any] | None
    pharmacy_order_id: str | None
    fhir_med_request_id: str | None
    prescription: dict[str, Any] | None = None
    screenshot_available: bool = False


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    timestamp: datetime
    service_name: str
    action: str
    case_id: str | None
    patient_token: str | None
    status: str
    details_json: dict[str, Any] | None


class FormularyItem(BaseModel):
    code: str
    name: str
    actives: dict[str, float]
    excipients: list[str]
    dose_unit: str
    min_dose: float
    max_dose: float
    requires_recent_labs: bool
