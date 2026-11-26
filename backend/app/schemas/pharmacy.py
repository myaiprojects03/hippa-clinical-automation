"""Schemas for Module 3: deterministic guardrails, dual-mode pharmacy dispatch, and HITL."""

from typing import Literal

from pydantic import BaseModel, Field


class PrescriptionOrder(BaseModel):
    """Clinician-authored compounding prescription (EMR Rx) submitted for dispatch."""

    formulation_code: str = Field(..., min_length=1, examples=["BIEST-CREAM"])
    dose: float = Field(..., gt=0)
    dose_unit: str = Field(..., min_length=1, examples=["mg/day"])
    quantity: int = Field(..., ge=1, le=365)
    refills: int = Field(0, ge=0, le=11)
    directions: str = Field(..., min_length=1, max_length=280)


class GuardrailCheck(BaseModel):
    """Result of one deterministic rule. `reason` stays in the PHI zone (DB only)."""

    rule: Literal["formulary", "allergy_active", "allergy_excipient", "dosage", "lab_recency"]
    passed: bool
    reason: str


class GuardrailReport(BaseModel):
    """Aggregated deterministic guardrail outcome for one prescription."""

    passed: bool
    checks: list[GuardrailCheck]

    @property
    def failed_rules(self) -> list[str]:
        return [c.rule for c in self.checks if not c.passed]


class DispatchResponse(BaseModel):
    """Outcome of POST /api/v1/pharmacy/dispatch/{case_id}."""

    case_id: str
    status: str
    pharmacy_mode: str
    guardrail_report: GuardrailReport
    fhir_med_request_id: str
    pharmacy_order_id: str | None = None
    screenshot_path: str | None = None
    dom_verified: bool | None = None


class HitlDecisionRequest(BaseModel):
    """Clinician decision on a paused legacy-portal submission."""

    decision: Literal["approved", "rejected"]
    clinician_id: str = Field(..., min_length=1, max_length=64)
    clinician_note: str | None = Field(None, max_length=280)


class HitlDecisionResponse(BaseModel):
    case_id: str
    status: str
    pharmacy_order_id: str | None = None


class MockPharmacyOrderRequest(BaseModel):
    """Path A payload sent to the API-enabled pharmacy (opaque identifiers only)."""

    case_id: str
    patient_token: str
    formulation_code: str
    dose: float
    dose_unit: str
    quantity: int
    refills: int
    directions: str


class MockPharmacyOrderResponse(BaseModel):
    pharmacy_order_id: str
    status: Literal["accepted"]
