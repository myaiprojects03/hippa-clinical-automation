"""SQLAlchemy ORM models for the PHI Vault, Cases, Audit Logs, and SOP Vectors."""

import uuid
from datetime import UTC, datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(UTC)


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


class PatientVault(Base):
    """PHI-Safe encrypted vault mapping opaque patient_token to AES-256-GCM identifiers."""

    __tablename__ = "patient_vault"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    patient_token: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    fhir_patient_id: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    dedup_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    encrypted_payload: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class ClinicalCase(Base):
    """Operational case record storing strictly de-identified clinical metadata."""

    __tablename__ = "clinical_cases"

    case_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    patient_token: Mapped[str] = mapped_column(
        String(32), ForeignKey("patient_vault.patient_token"), index=True, nullable=False
    )
    form_type: Mapped[str] = mapped_column(String(48), nullable=False)
    sanitized_summary: Mapped[str] = mapped_column(Text, nullable=False)
    triage_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    urgency_score: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    status: Mapped[str] = mapped_column(String(48), default="redacted", index=True, nullable=False)
    trello_card_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    trello_list: Mapped[str | None] = mapped_column(String(64), nullable=True)
    fhir_doc_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    fhir_med_request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    guardrail_report_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    pharmacy_mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    pharmacy_order_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    screenshot_path: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class AuditLog(Base):
    """Immutable append-only compliance audit trail (Zero-PHI enforced)."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True, nullable=False
    )
    service_name: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    action: Mapped[str] = mapped_column(String(96), index=True, nullable=False)
    case_id: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    patient_token: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    details_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)


class SopChunk(Base):
    """Embedded clinic SOP and formulary chunks for pgvector RAG copilot."""

    __tablename__ = "sop_chunks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    doc_title: Mapped[str] = mapped_column(String(256), nullable=False)
    section: Mapped[str] = mapped_column(String(256), nullable=False)
    source_file: Mapped[str] = mapped_column(String(256), index=True, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[list[float]] = mapped_column(Vector(384), nullable=False)
