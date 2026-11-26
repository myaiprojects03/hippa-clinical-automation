"""Module 4A HTTP router: FHIR DiagnosticReport webhook (called by n8n)."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db, redis_client
from app.schemas.lab import DiagnosticReportWebhook, LabWebhookResponse
from app.security.presidio import PhiLeakDetectedError
from app.services.fhir_client import FhirClientError
from app.services.lab_gating import UnknownPatientError, process_diagnostic_report
from app.services.trello_client import TrelloClientError

router = APIRouter(prefix="/api/v1/labs", tags=["labs"])


@router.post("/webhook", response_model=LabWebhookResponse)
async def handle_lab_webhook(
    payload: DiagnosticReportWebhook, db: Annotated[AsyncSession, Depends(get_db)]
) -> LabWebhookResponse:
    try:
        return await process_diagnostic_report(db, payload, redis=redis_client)
    except UnknownPatientError as exc:
        raise HTTPException(404, f"No vaulted patient for FHIR Patient/{exc}") from exc
    except PhiLeakDetectedError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (FhirClientError, TrelloClientError) as exc:
        raise HTTPException(502, str(exc)) from exc
