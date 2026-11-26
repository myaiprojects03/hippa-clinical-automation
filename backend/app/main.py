"""FastAPI entrypoint for the HIPAA-Compliant Clinical Workflow Orchestrator."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.db.init_db import init_db
from app.db.session import AsyncSessionLocal, engine
from app.routers import cases, health, intake, labs, pharmacy, phi, sop
from app.services.sop_rag import ensure_sops_ingested


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Initialize database extensions and tables on startup."""
    await init_db(engine)
    async with AsyncSessionLocal() as db:
        await ensure_sops_ingested(db)
    yield
    await engine.dispose()


settings = get_settings()

app = FastAPI(
    title="HIPAA Clinical Workflow Orchestrator API",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url, "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(phi.router)
app.include_router(intake.router)
app.include_router(pharmacy.router)
app.include_router(labs.router)
app.include_router(sop.router)
app.include_router(cases.router)
