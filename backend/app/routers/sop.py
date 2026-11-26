"""Module 4B HTTP router: SOP copilot chat."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.schemas.sop import SopAnswer, SopQuestion
from app.services.llm_client import LlmClientError
from app.services.sop_rag import query_sop_copilot

router = APIRouter(prefix="/api/v1/chat", tags=["sop-copilot"])


@router.post("/sop", response_model=SopAnswer)
async def chat_sop(req: SopQuestion, db: Annotated[AsyncSession, Depends(get_db)]) -> SopAnswer:
    try:
        return await query_sop_copilot(db, req.question)
    except LlmClientError as exc:
        raise HTTPException(502, str(exc)) from exc
