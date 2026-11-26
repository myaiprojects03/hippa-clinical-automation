"""Schemas for Connecteam intake payloads, PHI redaction, and AI clinical triage."""

from typing import Literal

from pydantic import BaseModel, Field


class PatientIdentifiers(BaseModel):
    """Direct patient identifiers stored exclusively in the AES-256 encrypted patient_vault."""

    first_name: str = Field(..., min_length=1)
    last_name: str = Field(..., min_length=1)
    dob: str = Field(..., description="ISO date YYYY-MM-DD")
    ssn: str | None = None
    phone: str | None = None
    email: str | None = None
    address: str | None = None


class ConnecteamWebhookPayload(BaseModel):
    """Simulated Connecteam form submission payload (PHI Zone input)."""

    form_type: Literal["new_intake", "refill_request", "symptom_checkin"]
    patient: PatientIdentifiers
    clinical_notes: str = Field(..., min_length=1)
    reported_allergies: list[str] = Field(default_factory=list)
    requested_formulation: str | None = None
    pharmacy_mode: Literal["api", "legacy_portal"] = "legacy_portal"
    submitted_at: str | None = None


class ClinicalTriageResult(BaseModel):
    """Strict structured output returned by the LLM triage service (Groq)."""

    chief_complaint: str
    allergies: list[str] = Field(default_factory=list)
    requested_formulation: str | None = None
    urgency_score: int = Field(..., ge=1, le=5)
    target_queue: Literal["Clinical Triage", "Refill Queue", "Urgent Escalation"]
    deidentified_summary: str


class RedactionResponse(BaseModel):
    """De-identified output returned by Module 1 PHI Redaction & Vault Gateway."""

    case_id: str
    patient_token: str
    is_existing_patient: bool
    form_type: str
    sanitized_notes: str
    redacted_entity_types: list[str]
    reported_allergies: list[str]
    requested_formulation: str | None = None


class IntakePipelineResponse(BaseModel):
    """Full Module 2 response after PHI redaction, AI triage, FHIR sync, and Trello routing."""

    case_id: str
    patient_token: str
    is_existing_patient: bool
    fhir_patient_id: str
    fhir_patient_deduplicated: bool
    fhir_doc_id: str
    trello_card_id: str
    trello_card_url: str
    trello_list: str
    status: str
    triage: ClinicalTriageResult
