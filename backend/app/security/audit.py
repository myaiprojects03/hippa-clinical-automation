"""Immutable append-only compliance audit logger with Zero-PHI enforcement."""

import json
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditLog
from app.security.presidio import assert_zero_phi


async def log_audit_event(
    db: AsyncSession,
    *,
    service_name: str,
    action: str,
    status: str,
    case_id: str | None = None,
    patient_token: str | None = None,
    details: dict[str, Any] | None = None,
    known_identifiers: dict[str, Any] | None = None,
) -> AuditLog:
    """Validate Zero-PHI compliance and append an immutable row to audit_logs."""
    if details is not None:
        serialized = json.dumps(details, default=str)
        assert_zero_phi(
            serialized,
            context=f"audit_logs:{service_name}.{action}",
            known_identifiers=known_identifiers,
        )

    entry = AuditLog(
        service_name=service_name,
        action=action,
        case_id=case_id,
        patient_token=patient_token,
        status=status,
        details_json=details,
    )
    db.add(entry)
    await db.flush()
    return entry
