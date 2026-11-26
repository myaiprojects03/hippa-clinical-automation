"""Schemas for Module 4A: lab-result gating webhook."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class DiagnosticReportWebhook(BaseModel):
    """A FHIR R4 DiagnosticReport, with results as contained Observations."""

    model_config = ConfigDict(extra="allow")

    resourceType: Literal["DiagnosticReport"]
    id: str | None = None
    subject: dict[str, str]
    effectiveDateTime: str
    contained: list[dict[str, Any]] = []


class LabWebhookResponse(BaseModel):
    fhir_report_id: str
    patient_token: str
    abnormal_flags: list[str]
    paused_case_ids: list[str]
