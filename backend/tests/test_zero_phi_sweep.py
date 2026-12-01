"""Acceptance criterion 1: sweep EVERY audit_logs row and EVERY open Trello card for PHI.

Each row was checked at write time with that patient's known identifiers; this re-checks
the whole store afterwards with the generic detectors (Presidio + regex), and also checks
that no vaulted identifier appears verbatim anywhere.
"""

import json

from sqlalchemy import select

from app.db.models import AuditLog, PatientVault
from app.db.session import AsyncSessionLocal
from app.security.presidio import find_phi_violations
from app.services.phi_gateway import get_vaulted_patient_identifiers
from tests.helpers import trello


async def _vault_identifier_values() -> set[str]:
    values: set[str] = set()
    async with AsyncSessionLocal() as db:
        for token in (await db.scalars(select(PatientVault.patient_token))).all():
            ids = await get_vaulted_patient_identifiers(db, token) or {}
            values |= {str(v).strip().lower() for v in ids.values() if v and len(str(v)) > 3}
    return values


async def test_all_audit_rows_and_trello_cards_are_zero_phi() -> None:
    identifiers = await _vault_identifier_values()
    leaks: list[str] = []

    async with AsyncSessionLocal() as db:
        rows = (await db.scalars(select(AuditLog))).all()
    assert rows, "expected audit rows from earlier tests"
    for row in rows:
        text = json.dumps(row.details_json or {})
        found = find_phi_violations(text)
        found += [f"vault:{v}" for v in identifiers if v in text.lower()]
        if found:
            leaks.append(f"audit_logs#{row.id}: {found}")

    cards = await trello._request(
        "GET", f"/boards/{trello.settings.trello_board_id}/cards", params={"fields": "name,desc"}
    )
    for card in cards:  # type: ignore[union-attr]
        text = f"{card['name']}\n{card['desc']}"
        found = find_phi_violations(text) + [f"vault:{v}" for v in identifiers if v in text.lower()]
        if found:
            leaks.append(f"trello:{card['id']}: {found}")

    assert not leaks, "\n".join(leaks[:20])
    print(f"swept {len(rows)} audit rows, {len(cards)} cards, {len(identifiers)} identifiers")
