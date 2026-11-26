"""Idempotent database initialization enabling pgvector and creating tables."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.models import Base


async def init_db(db_engine: AsyncEngine) -> None:
    """Enable pgvector extension and create all ORM tables if not present."""
    async with db_engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)
