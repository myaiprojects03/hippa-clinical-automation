"""Module 1 HTTP endpoint for PHI redaction & encrypted vaulting."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.schemas.intake import ConnecteamWebhookPayload, RedactionResponse
from app.services.phi_gateway import ingest_and_redact_phi

router = APIRouter(prefix="/api/v1/phi", tags=["phi-gateway"])


@router.post("/redact", response_model=RedactionResponse)
async def redact_intake_payload(
    payload: ConnecteamWebhookPayload,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> RedactionResponse:
    """Strip direct PHI from incoming form payload, encrypt into patient_vault, and audit."""
    return await ingest_and_redact_phi(db=db, payload=payload)
