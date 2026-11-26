"""Module 2A: AI Clinical Note Structuring & Triage Scoring (De-identified input only)."""

from app.schemas.intake import ClinicalTriageResult
from app.security.presidio import redact_phi
from app.services.llm_client import LlmClient

TRIAGE_SYSTEM_PROMPT = """You are a clinical intake structuring assistant for a compounding clinic.
You receive ONLY de-identified patient intake notes (direct identifiers have already been removed).
Extract structured clinical triage data strictly conforming to the required JSON schema.

Rules:
1. NEVER invent patient names, dates of birth, phone numbers, emails, or addresses.
2. Merge any reported allergies mentioned in the notes with the structured allergies list.
3. Score urgency_score from 1 (routine refill) to 5 (severe/acute red-flag symptoms requiring
   immediate clinician escalation).
4. Choose target_queue strictly from:
   - "Urgent Escalation" if urgency_score >= 4 or severe/acute symptoms are present
   - "Refill Queue" if form_type is "refill_request" and urgency_score <= 3
   - "Clinical Triage" otherwise (new intake or routine symptom check-in)
5. Write deidentified_summary as a concise 1-2 sentence operational summary with ZERO patient
   identifiers and ZERO specific diagnosis or medication names (safe for non-PHI task routing)."""


async def structure_clinical_notes(
    *,
    form_type: str,
    sanitized_notes: str,
    reported_allergies: list[str],
    requested_formulation: str | None,
    llm_client: LlmClient | None = None,
) -> ClinicalTriageResult:
    """Parse de-identified clinical notes into a validated ClinicalTriageResult."""
    client = llm_client or LlmClient()

    user_prompt = (
        f"Form Type: {form_type}\n"
        f"Reported Allergies: {', '.join(reported_allergies) if reported_allergies else 'None'}\n"
        f"Requested Formulation: {requested_formulation or 'Not specified'}\n"
        f"De-identified Clinical Notes:\n{sanitized_notes}"
    )

    result = await client.generate_structured_json(
        system_prompt=TRIAGE_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        response_model=ClinicalTriageResult,
        temperature=0.0,
    )

    # Defensive redaction pass on LLM output before storing or routing
    clean_summary, _ = redact_phi(result.deidentified_summary)
    clean_complaint, _ = redact_phi(result.chief_complaint)

    # Normalize merged allergies preserving order and uniqueness
    merged_allergies: list[str] = []
    seen_lower: set[str] = set()
    for item in [*reported_allergies, *result.allergies]:
        cleaned = item.strip()
        if cleaned and cleaned.lower() not in seen_lower:
            seen_lower.add(cleaned.lower())
            merged_allergies.append(cleaned)

    # Enforce deterministic queue escalation if urgency >= 4
    queue = result.target_queue
    if result.urgency_score >= 4:
        queue = "Urgent Escalation"
    elif form_type == "refill_request" and queue not in ("Refill Queue", "Urgent Escalation"):
        queue = "Refill Queue"

    return result.model_copy(
        update={
            "chief_complaint": clean_complaint,
            "deidentified_summary": clean_summary,
            "allergies": merged_allergies,
            "target_queue": queue,
            "requested_formulation": result.requested_formulation or requested_formulation,
        }
    )
