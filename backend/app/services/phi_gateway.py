"""Module 1: PHI Redaction & AES-256 Tokenization Gateway service."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import ClinicalCase, PatientVault
from app.schemas.intake import ConnecteamWebhookPayload, RedactionResponse
from app.security.audit import log_audit_event
from app.security.encryption import (
    compute_dedup_hash,
    decrypt_phi,
    encrypt_phi,
    generate_case_id,
    generate_patient_token,
)
from app.security.presidio import redact_phi


async def ingest_and_redact_phi(
    db: AsyncSession,
    payload: ConnecteamWebhookPayload,
) -> RedactionResponse:
    """Strip direct PHI from clinical notes, vault encrypted identifiers, and open a case."""
    settings = get_settings()
    raw_identifiers = payload.patient.model_dump()

    dedup_hash = compute_dedup_hash(
        last_name=payload.patient.last_name,
        dob=payload.patient.dob,
        key_b64=settings.phi_aes256_key,
    )

    existing_vault = await db.scalar(
        select(PatientVault).where(PatientVault.dedup_hash == dedup_hash)
    )

    encrypted_blob = encrypt_phi(raw_identifiers, settings.phi_aes256_key)

    if existing_vault is not None:
        existing_vault.encrypted_payload = encrypted_blob
        patient_token = existing_vault.patient_token
        is_existing = True
    else:
        patient_token = generate_patient_token()
        vault_row = PatientVault(
            patient_token=patient_token,
            dedup_hash=dedup_hash,
            encrypted_payload=encrypted_blob,
        )
        db.add(vault_row)
        await db.flush()
        is_existing = False

    sanitized_notes, redacted_types = redact_phi(
        payload.clinical_notes,
        known_identifiers=raw_identifiers,
    )

    case_id = generate_case_id()
    case_row = ClinicalCase(
        case_id=case_id,
        patient_token=patient_token,
        form_type=payload.form_type,
        sanitized_summary=sanitized_notes,
        status="redacted",
        pharmacy_mode=payload.pharmacy_mode,
    )
    db.add(case_row)
    await db.flush()

    await log_audit_event(
        db,
        service_name="phi_gateway",
        action="phi_redacted_and_vaulted",
        status="success",
        case_id=case_id,
        patient_token=patient_token,
        details={
            "form_type": payload.form_type,
            "is_existing_patient": is_existing,
            "redacted_entity_types": redacted_types,
        },
        known_identifiers=raw_identifiers,
    )

    await db.commit()

    return RedactionResponse(
        case_id=case_id,
        patient_token=patient_token,
        is_existing_patient=is_existing,
        form_type=payload.form_type,
        sanitized_notes=sanitized_notes,
        redacted_entity_types=redacted_types,
        reported_allergies=payload.reported_allergies,
        requested_formulation=payload.requested_formulation,
    )


async def get_vaulted_patient_identifiers(
    db: AsyncSession,
    patient_token: str,
) -> dict[str, str | None] | None:
    """Transiently decrypt PHI identifiers from patient_vault (PHI-Safe Zone only)."""
    settings = get_settings()
    vault_row = await db.scalar(
        select(PatientVault).where(PatientVault.patient_token == patient_token)
    )
    if vault_row is None:
        return None
    return decrypt_phi(vault_row.encrypted_payload, settings.phi_aes256_key)
