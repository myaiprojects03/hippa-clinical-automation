"""Module 3 HTTP router: guardrailed dispatch, HITL decisions, and the Path A mock pharmacy."""

import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db, redis_client
from app.schemas.pharmacy import (
    DispatchResponse,
    HitlDecisionRequest,
    HitlDecisionResponse,
    MockPharmacyOrderRequest,
    MockPharmacyOrderResponse,
    PrescriptionOrder,
)
from app.security.presidio import PhiLeakDetectedError
from app.services.fhir_client import FhirClientError
from app.services.pharmacy_api import PharmacyApiError
from app.services.pharmacy_dispatch import (
    CaseNotFoundError,
    CaseStateError,
    decide_hitl,
    dispatch_order,
)
from app.services.playwright_agent import PortalAgentError
from app.services.trello_client import TrelloClientError

router = APIRouter(prefix="/api/v1/pharmacy", tags=["pharmacy"])

Db = Annotated[AsyncSession, Depends(get_db)]
_UPSTREAM_ERRORS = (FhirClientError, TrelloClientError, PharmacyApiError, PortalAgentError)


def _http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, CaseNotFoundError):
        return HTTPException(404, f"Case {exc} not found")
    if isinstance(exc, CaseStateError):
        return HTTPException(409, str(exc))
    if isinstance(exc, PhiLeakDetectedError):
        return HTTPException(422, str(exc))
    return HTTPException(502, str(exc))


@router.post("/dispatch/{case_id}", response_model=DispatchResponse)
async def dispatch(case_id: str, order: PrescriptionOrder, db: Db) -> DispatchResponse:
    try:
        return await dispatch_order(db, case_id, order, redis=redis_client)
    except (CaseNotFoundError, CaseStateError, PhiLeakDetectedError, *_UPSTREAM_ERRORS) as exc:
        raise _http_error(exc) from exc


@router.post("/hitl/{case_id}/decide", response_model=HitlDecisionResponse)
async def decide(case_id: str, req: HitlDecisionRequest, db: Db) -> HitlDecisionResponse:
    try:
        return await decide_hitl(db, case_id, req, redis=redis_client)
    except (CaseNotFoundError, CaseStateError, PhiLeakDetectedError, *_UPSTREAM_ERRORS) as exc:
        raise _http_error(exc) from exc


@router.post("/mock-api/orders", response_model=MockPharmacyOrderResponse)
async def mock_api_pharmacy(order: MockPharmacyOrderRequest) -> MockPharmacyOrderResponse:
    """Stand-in for an API-enabled compounding pharmacy (Path A)."""
    return MockPharmacyOrderResponse(
        pharmacy_order_id=f"APIRX-{secrets.token_hex(4).upper()}", status="accepted"
    )
