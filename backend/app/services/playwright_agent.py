"""Module 3C: legacy pharmacy portal agent with a hard HITL pause.

The browser itself runs in the Next.js app (`/api/portal-agent`, serverless Chromium), because
Vercel can only run Chromium in Node functions. This module owns everything that matters for
safety: what the review page must show (the EMR prescription), the HITL state in Redis, and the
rule that Submit is only requested after an explicit "approved" decision.

Nothing stays open between dispatch and the decision. On approval the agent fills the portal
again from the same prescription, re-verifies every field, and only then clicks Submit.
"""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
import redis.asyncio as aioredis

from app.config import get_settings
from app.schemas.pharmacy import PrescriptionOrder
from app.services.guardrails import FORMULARY, Formulation

HITL_TTL_SECONDS = 24 * 3600
SCREENSHOT_TTL_SECONDS = 30 * 24 * 3600
AGENT_TIMEOUT_SECONDS = 110.0


class PortalAgentError(RuntimeError):
    """Raised when the portal flow cannot proceed (no state, no decision, portal error)."""


@dataclass
class PortalPrefillResult:
    dom_verified: bool
    mismatched_fields: list[str]  # data-testids only, never values
    screenshot_path: str  # Redis key holding the base64 PNG (contains PHI)


def hitl_key(case_id: str) -> str:
    return f"hitl:{case_id}"


def decision_key(case_id: str) -> str:
    return f"hitl:{case_id}:decision"


def screenshot_key(case_id: str) -> str:
    return f"portal:screenshot:{case_id}"


def _fmt(n: float) -> str:
    return f"{n:g}"


def expected_review_values(
    identifiers: dict[str, Any], order: PrescriptionOrder, formulation: Formulation
) -> dict[str, str]:
    """What the review page must show, keyed by data-testid (the EMR Rx is the source of truth)."""
    expected = {
        "review-patient-name": f"{identifiers['last_name']}, {identifiers['first_name']}",
        "review-patient-dob": str(identifiers["dob"]),
        "review-formulation": formulation.name,
        "review-dose": f"{_fmt(order.dose)} {order.dose_unit}",
        "review-quantity": str(order.quantity),
        "review-refills": str(order.refills),
        "review-directions": order.directions,
    }
    for i, (name, pct) in enumerate(formulation.actives.items()):
        expected[f"review-ingredient-{i}"] = f"{name} {_fmt(pct)}%"
    return expected


def mismatched_fields(review: dict[str, str | None], expected: dict[str, str]) -> list[str]:
    """Return data-testids whose rendered text differs from the EMR prescription."""
    return [test_id for test_id, value in expected.items() if review.get(test_id) != value]


async def _call_agent(
    identifiers: dict[str, Any],
    order: PrescriptionOrder,
    formulation: Formulation,
    expected: dict[str, str],
    *,
    submit: bool,
) -> dict[str, Any]:
    settings = get_settings()
    payload = {
        "patient": {
            "first_name": str(identifiers["first_name"]),
            "last_name": str(identifiers["last_name"]),
            "dob": str(identifiers["dob"]),
            "phone": identifiers.get("phone") or "",
        },
        "formulation": {"name": formulation.name, "actives": formulation.actives},
        "order": {
            "dose": _fmt(order.dose),
            "dose_unit": order.dose_unit,
            "quantity": order.quantity,
            "refills": order.refills,
            "directions": order.directions,
        },
        "username": settings.mock_pharmacy_username,
        "password": settings.mock_pharmacy_password,
        "review_test_ids": sorted(expected),
        "expected": expected if submit else None,
        "submit": submit,
    }
    try:
        async with httpx.AsyncClient(timeout=AGENT_TIMEOUT_SECONDS) as client:
            resp = await client.post(
                settings.portal_agent_url,
                json=payload,
                headers={"x-portal-agent-secret": settings.portal_agent_secret},
            )
    except httpx.HTTPError as exc:
        raise PortalAgentError(f"Portal agent unreachable: {type(exc).__name__}") from exc
    if resp.status_code != 200:
        # Status only: the body could echo patient data back.
        raise PortalAgentError(f"Portal agent failed ({resp.status_code})")
    return resp.json()


async def run_legacy_portal_agent(
    *,
    case_id: str,
    identifiers: dict[str, Any],
    order: PrescriptionOrder,
    formulation: Formulation,
    redis: aioredis.Redis,
) -> PortalPrefillResult:
    """Log in, fill lookup + compound, verify the review page, screenshot, then PAUSE."""
    expected = expected_review_values(identifiers, order, formulation)
    data = await _call_agent(identifiers, order, formulation, expected, submit=False)

    shot = screenshot_key(case_id)
    await redis.set(shot, data["screenshot_b64"], ex=SCREENSHOT_TTL_SECONDS)
    mismatched = mismatched_fields(data["review"], expected)
    result = PortalPrefillResult(not mismatched, mismatched, shot)
    if mismatched:
        return result

    await redis.delete(decision_key(case_id))
    state = {
        "status": "awaiting_hitl",
        "screenshot_path": shot,
        "order": order.model_dump(),
        "expected_fields": sorted(expected),
        "dom_verified": True,
        "created_at": datetime.now(UTC).isoformat(),
    }
    await redis.set(hitl_key(case_id), json.dumps(state), ex=HITL_TTL_SECONDS)
    return result


async def resume_portal_submission(
    case_id: str, redis: aioredis.Redis, identifiers: dict[str, Any]
) -> str | None:
    """Apply the Redis decision: re-fill, re-verify and Submit on approval (returns order ID)."""
    raw = await redis.get(decision_key(case_id))
    if raw is None:
        raise PortalAgentError(f"No clinician decision recorded for {case_id}; refusing to submit")
    decision = json.loads(raw)["decision"]

    raw_state = await redis.get(hitl_key(case_id))
    if raw_state is None:
        raise PortalAgentError(f"Portal session for {case_id} expired; re-dispatch the order")
    try:
        if decision != "approved":
            return None
        order = PrescriptionOrder(**json.loads(raw_state)["order"])
        formulation = FORMULARY[order.formulation_code]
        expected = expected_review_values(identifiers, order, formulation)
        data = await _call_agent(identifiers, order, formulation, expected, submit=True)
        if data.get("mismatched"):
            raise PortalAgentError(
                f"Portal refill for {case_id} no longer matches the prescription: "
                f"{data['mismatched']}; not submitted"
            )
        return data["confirmation_id"]
    finally:
        await redis.delete(hitl_key(case_id))


async def abandon_portal_session(case_id: str, redis: aioredis.Redis) -> None:
    """Drop a paused portal order without submitting (e.g. abnormal labs arrived)."""
    await redis.delete(hitl_key(case_id), decision_key(case_id))
