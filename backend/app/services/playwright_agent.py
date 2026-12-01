"""Module 3C: Playwright agent for the legacy pharmacy portal with a hard HITL pause.

The browser stays open between dispatch and the clinician decision. Submit is only
clicked by resume_portal_submission(), which refuses unless Redis holds an
explicit "approved" decision for the case.
"""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import redis.asyncio as aioredis
from playwright.async_api import Browser, Page, Playwright, async_playwright

from app.config import get_settings
from app.schemas.pharmacy import PrescriptionOrder
from app.services.guardrails import Formulation

SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "artifacts" / "screenshots"
HITL_TTL_SECONDS = 24 * 3600


class PortalAgentError(RuntimeError):
    """Raised when the portal flow cannot proceed (no session, no decision, portal error)."""


@dataclass
class _PortalSession:
    pw: Playwright
    browser: Browser
    page: Page

    async def close(self) -> None:
        await self.page.context.close()  # context first, or a recorded video is never written
        await self.browser.close()
        await self.pw.stop()


# ponytail: paused browsers live in-process; a restart drops them -> re-dispatch the case.
_sessions: dict[str, _PortalSession] = {}


@dataclass
class PortalPrefillResult:
    dom_verified: bool
    mismatched_fields: list[str]  # data-testids only, never values
    screenshot_path: str


def hitl_key(case_id: str) -> str:
    return f"hitl:{case_id}"


def decision_key(case_id: str) -> str:
    return f"hitl:{case_id}:decision"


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


async def assert_form_matches_prescription(page: Page, expected: dict[str, str]) -> list[str]:
    """Return data-testids whose rendered text differs from the EMR prescription."""
    mismatched = []
    for test_id, value in expected.items():
        loc = page.get_by_test_id(test_id)
        actual = (await loc.inner_text()).strip() if await loc.count() == 1 else None
        if actual != value:
            mismatched.append(test_id)
    return mismatched


async def run_legacy_portal_agent(
    *,
    case_id: str,
    identifiers: dict[str, Any],
    order: PrescriptionOrder,
    formulation: Formulation,
    redis: aioredis.Redis,
) -> PortalPrefillResult:
    """Log in, fill lookup + compound, verify the review page, screenshot, then PAUSE."""
    settings = get_settings()
    base = settings.mock_pharmacy_url.rstrip("/")
    pw = await async_playwright().start()
    browser = await pw.chromium.launch(headless=settings.playwright_headless)
    # Optional evidence/demo recording. Off by default: the video shows vault demographics (PHI).
    video = (
        {
            "record_video_dir": f"{settings.playwright_video_dir}/{case_id}",
            "record_video_size": {"width": 1280, "height": 800},
        }
        if settings.playwright_video_dir
        else {}
    )
    context = await browser.new_context(viewport={"width": 1280, "height": 800}, **video)
    session = _PortalSession(pw, browser, await context.new_page())
    page = session.page
    try:
        await page.goto(f"{base}/login")
        await page.get_by_test_id("login-username").fill(settings.mock_pharmacy_username)
        await page.get_by_test_id("login-password").fill(settings.mock_pharmacy_password)
        await page.get_by_test_id("login-submit").click()
        await page.wait_for_url("**/mock-pharmacy/lookup")

        await page.get_by_test_id("patient-first-name").fill(str(identifiers["first_name"]))
        await page.get_by_test_id("patient-last-name").fill(str(identifiers["last_name"]))
        await page.get_by_test_id("patient-dob").fill(str(identifiers["dob"]))
        await page.get_by_test_id("patient-phone").fill(str(identifiers.get("phone") or ""))
        await page.get_by_test_id("lookup-continue").click()
        await page.wait_for_url("**/mock-pharmacy/compound")

        await page.get_by_test_id("compound-formulation").fill(formulation.name)
        for i, (name, pct) in enumerate(formulation.actives.items()):
            if i > 0:
                await page.get_by_test_id("add-ingredient").click()
            await page.get_by_test_id(f"ingredient-name-{i}").fill(name)
            await page.get_by_test_id(f"ingredient-percent-{i}").fill(_fmt(pct))
        await page.get_by_test_id("compound-dose").fill(_fmt(order.dose))
        await page.get_by_test_id("compound-dose-unit").select_option(order.dose_unit)
        await page.get_by_test_id("compound-quantity").fill(str(order.quantity))
        await page.get_by_test_id("compound-refills").fill(str(order.refills))
        await page.get_by_test_id("compound-directions").fill(order.directions)
        await page.get_by_test_id("compound-continue").click()
        await page.wait_for_url("**/mock-pharmacy/review")
        await page.get_by_test_id("submit-order").wait_for()

        expected = expected_review_values(identifiers, order, formulation)
        mismatched = await assert_form_matches_prescription(page, expected)

        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        shot = SCREENSHOT_DIR / f"{case_id}.png"
        await page.screenshot(path=str(shot), full_page=True)
    except Exception:
        await session.close()
        raise

    result = PortalPrefillResult(not mismatched, mismatched, str(shot))
    if mismatched:
        await session.close()
        return result

    _sessions[case_id] = session
    await redis.delete(decision_key(case_id))
    state = {
        "status": "awaiting_hitl",
        "screenshot_path": result.screenshot_path,
        "portal_url": page.url,
        "expected_fields": sorted(expected),
        "dom_verified": True,
        "created_at": datetime.now(UTC).isoformat(),
    }
    await redis.set(hitl_key(case_id), json.dumps(state), ex=HITL_TTL_SECONDS)
    return result


async def resume_portal_submission(case_id: str, redis: aioredis.Redis) -> str | None:
    """Apply the Redis decision: click Submit on approval (returns confirmation ID)."""
    raw = await redis.get(decision_key(case_id))
    if raw is None:
        raise PortalAgentError(f"No clinician decision recorded for {case_id}; refusing to submit")
    decision = json.loads(raw)["decision"]

    session = _sessions.pop(case_id, None)
    if session is None:
        raise PortalAgentError(f"Portal session for {case_id} expired; re-dispatch the order")
    try:
        if decision != "approved":
            return None
        await session.page.get_by_test_id("submit-order").click()
        confirmation = session.page.get_by_test_id("order-confirmation-id")
        await confirmation.wait_for(timeout=15_000)
        return (await confirmation.inner_text()).strip()
    finally:
        await session.close()
        await redis.delete(hitl_key(case_id))


async def abandon_portal_session(case_id: str, redis: aioredis.Redis) -> None:
    """Close a paused portal browser without submitting (e.g. abnormal labs arrived)."""
    session = _sessions.pop(case_id, None)
    if session is not None:
        await session.close()
    await redis.delete(hitl_key(case_id), decision_key(case_id))
