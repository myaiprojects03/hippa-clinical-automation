"""Module 2 Orchestrator: Connecteam Intake -> PHI Vault -> Groq AI Triage -> FHIR -> Trello."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ClinicalCase, PatientVault
from app.schemas.intake import ConnecteamWebhookPayload, IntakePipelineResponse
from app.security.audit import log_audit_event
from app.services.fhir_client import FhirClient
from app.services.llm_client import LlmClient
from app.services.phi_gateway import get_vaulted_patient_identifiers, ingest_and_redact_phi
from app.services.trello_client import TrelloClient
from app.services.triage_service import structure_clinical_notes


async def run_intake_pipeline(
    db: AsyncSession,
    payload: ConnecteamWebhookPayload,
    *,
    llm_client: LlmClient | None = None,
    fhir_client: FhirClient | None = None,
    trello_client: TrelloClient | None = None,
) -> IntakePipelineResponse:
    """Execute full Module 1 + Module 2 intake pipeline with Zero-PHI boundaries and full audit."""
    raw_identifiers = payload.patient.model_dump()

    # Step 1: Module 1 PHI Redaction + AES-256 Vaulting + Case Creation
    redacted = await ingest_and_redact_phi(db=db, payload=payload)

    # Step 2: AI Clinical Structuring via Groq (receives strictly de-identified notes only)
    triage = await structure_clinical_notes(
        form_type=payload.form_type,
        sanitized_notes=redacted.sanitized_notes,
        reported_allergies=redacted.reported_allergies,
        requested_formulation=redacted.requested_formulation,
        llm_client=llm_client,
    )

    case_row = await db.scalar(select(ClinicalCase).where(ClinicalCase.case_id == redacted.case_id))
    if case_row is None:
        raise RuntimeError(f"Expected ClinicalCase {redacted.case_id} to exist after redaction")

    case_row.triage_json = triage.model_dump()
    case_row.urgency_score = triage.urgency_score
    await log_audit_event(
        db,
        service_name="triage_service",
        action="ai_triage_completed",
        status="success",
        case_id=redacted.case_id,
        patient_token=redacted.patient_token,
        details={
            "urgency_score": triage.urgency_score,
            "target_queue": triage.target_queue,
            "allergy_count": len(triage.allergies),
        },
        known_identifiers=raw_identifiers,
    )

    # Step 3: HAPI FHIR R4 EMR Sync (PHI Zone — transient decryption from patient_vault)
    fhir = fhir_client or FhirClient()
    vault_identifiers = await get_vaulted_patient_identifiers(db, redacted.patient_token)
    if vault_identifiers is None:
        raise RuntimeError(f"Missing patient_vault entry for {redacted.patient_token}")

    fhir_patient_id, fhir_deduped = await fhir.find_or_create_patient(
        identifiers=vault_identifiers,
        patient_token=redacted.patient_token,
    )

    vault_row = await db.scalar(
        select(PatientVault).where(PatientVault.patient_token == redacted.patient_token)
    )
    if vault_row is not None:
        vault_row.fhir_patient_id = fhir_patient_id

    if triage.allergies:
        await fhir.sync_allergies(
            fhir_patient_id=fhir_patient_id,
            allergies=triage.allergies,
        )

    fhir_doc_id = await fhir.post_document_reference(
        fhir_patient_id=fhir_patient_id,
        case_id=redacted.case_id,
        form_type=payload.form_type,
        triage=triage,
    )
    case_row.fhir_doc_id = fhir_doc_id

    await log_audit_event(
        db,
        service_name="fhir_client",
        action="emr_synced",
        status="success",
        case_id=redacted.case_id,
        patient_token=redacted.patient_token,
        details={
            "fhir_patient_id": fhir_patient_id,
            "fhir_patient_deduplicated": fhir_deduped,
            "fhir_doc_id": fhir_doc_id,
        },
        known_identifiers=raw_identifiers,
    )

    # Step 4: Zero-PHI Trello Routing (Non-PHI Zone — hard assert_zero_phi enforced inside client)
    trello = trello_client or TrelloClient()
    card = await trello.create_zero_phi_card(
        case_id=redacted.case_id,
        form_type=payload.form_type,
        target_queue=triage.target_queue,
        urgency_score=triage.urgency_score,
        operational_note=triage.deidentified_summary,
        known_identifiers=raw_identifiers,
    )

    case_row.trello_card_id = card["card_id"]
    case_row.trello_list = triage.target_queue
    case_row.status = "triaged"

    await log_audit_event(
        db,
        service_name="trello_client",
        action="trello_card_created",
        status="success",
        case_id=redacted.case_id,
        patient_token=redacted.patient_token,
        details={
            "trello_card_id": card["card_id"],
            "trello_list": triage.target_queue,
            "urgency_score": triage.urgency_score,
        },
        known_identifiers=raw_identifiers,
    )

    await db.commit()

    return IntakePipelineResponse(
        case_id=redacted.case_id,
        patient_token=redacted.patient_token,
        is_existing_patient=redacted.is_existing_patient,
        fhir_patient_id=fhir_patient_id,
        fhir_patient_deduplicated=fhir_deduped,
        fhir_doc_id=fhir_doc_id,
        trello_card_id=card["card_id"],
        trello_card_url=card["card_url"],
        trello_list=triage.target_queue,
        status=case_row.status,
        triage=triage,
    )
