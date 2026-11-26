"""Module 2 HTTP router: Connecteam Intake -> AI Triage -> HAPI FHIR -> Zero-PHI Trello."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.schemas.intake import ConnecteamWebhookPayload, IntakePipelineResponse
from app.security.presidio import PhiLeakDetectedError
from app.services.fhir_client import FhirClientError
from app.services.intake_pipeline import run_intake_pipeline
from app.services.llm_client import LlmClientError
from app.services.trello_client import TrelloClientError

router = APIRouter(prefix="/api/v1/intake", tags=["intake-pipeline"])


@router.post("/connecteam", response_model=IntakePipelineResponse)
async def handle_connecteam_intake(
    payload: ConnecteamWebhookPayload,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> IntakePipelineResponse:
    """Process a simulated Connecteam intake webhook through Module 1 + Module 2."""
    try:
        return await run_intake_pipeline(db=db, payload=payload)
    except PhiLeakDetectedError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (LlmClientError, FhirClientError, TrelloClientError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
