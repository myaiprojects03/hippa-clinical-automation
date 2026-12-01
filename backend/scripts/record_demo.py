# ruff: noqa: E501  (embedded JS/HTML/caption strings read better unwrapped)
"""Record a narrated end-to-end demo video of the orchestrator.

Drives the real stack (n8n webhooks -> FastAPI -> FHIR/Trello/Groq -> Next.js dashboard)
in a recorded Chromium, and plays back the backend's own headless portal-agent video
(replayed in the recording) so viewers see the legacy portal being filled. Output: H.264 MP4.

Prereqs: docker stack, uvicorn on :8000 started with PLAYWRIGHT_VIDEO_DIR=<--bot-video-dir>,
`npm run dev` on :3000, n8n workflows active. n8n login comes from env vars and happens in an
UNRECORDED browser, so the account email never appears on screen:

    N8N_DEMO_EMAIL=... N8N_DEMO_PASSWORD=... uv run python -m scripts.record_demo \
        --work /tmp/demo-work --bot-video-dir /tmp/demo-work/bot --out ../demo/demo.mp4
"""

import argparse
import asyncio
import base64
import html
import json
import os
import random
import shutil
import string
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from playwright.async_api import Page, async_playwright

from app.services.trello_client import TrelloClient

N8N = "http://localhost:5678"
UI = "http://localhost:3000"
W, H = 1440, 1000
RUN = "".join(random.choices(string.ascii_lowercase, k=4)).capitalize()

# Fake cursor + click ripple: headless video has no mouse pointer.
CURSOR_JS = """
(() => {
  const add = () => {
    if (document.getElementById('__cursor')) return;
    const c = document.createElement('div'); c.id = '__cursor';
    Object.assign(c.style, {position:'fixed', zIndex:2147483647, width:'18px', height:'18px',
      borderRadius:'50%', background:'rgba(239,68,68,.85)', border:'2px solid white',
      boxShadow:'0 0 6px rgba(0,0,0,.4)', pointerEvents:'none', left:'-40px', top:'-40px',
      transform:'translate(-50%,-50%)', transition:'left .12s, top .12s'});
    document.documentElement.appendChild(c);
    addEventListener('mousemove', e => { c.style.left = e.clientX+'px'; c.style.top = e.clientY+'px'; }, true);
    addEventListener('mousedown', e => {
      const r = document.createElement('div');
      Object.assign(r.style, {position:'fixed', zIndex:2147483646, left:e.clientX+'px', top:e.clientY+'px',
        width:'10px', height:'10px', borderRadius:'50%', border:'3px solid rgba(239,68,68,.9)',
        transform:'translate(-50%,-50%)', pointerEvents:'none', transition:'all .45s ease-out'});
      document.documentElement.appendChild(r);
      requestAnimationFrame(() => Object.assign(r.style, {width:'56px', height:'56px', opacity:0}));
      setTimeout(() => r.remove(), 500);
    }, true);
  };
  if (document.readyState === 'loading') addEventListener('DOMContentLoaded', add); else add();
})();
"""

CAPTION_JS = """
([step, text]) => {
  let el = document.getElementById('__caption');
  if (!el) {
    el = document.createElement('div'); el.id = '__caption';
    Object.assign(el.style, {position:'fixed', left:'24px', right:'24px', bottom:'18px', zIndex:2147483640,
      background:'rgba(15,23,42,.92)', color:'white', borderRadius:'12px', padding:'14px 20px',
      font:'500 17px/1.45 system-ui, sans-serif', boxShadow:'0 8px 30px rgba(0,0,0,.35)',
      pointerEvents:'none'});
    document.documentElement.appendChild(el);
  }
  el.innerHTML = '<span style="color:#5eead4;font-weight:700;margin-right:10px">' + step +
    '</span>' + text;
}
"""

SLIDE_CSS = """
body{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;
  background:linear-gradient(135deg,#0f172a,#134e4a);color:#e2e8f0;font-family:system-ui,sans-serif}
.box{max-width:1100px;padding:40px}
h1{font-size:46px;margin:0 0 12px;color:white} h2{font-size:30px;margin:0 0 18px;color:#5eead4}
p,li{font-size:22px;line-height:1.55} li{margin:6px 0}
pre{background:rgba(2,6,23,.75);border:1px solid #334155;border-radius:12px;padding:18px 22px;
  font-size:16px;line-height:1.45;color:#a5f3fc;white-space:pre-wrap;max-height:560px;overflow:hidden}
.tag{display:inline-block;background:#0d9488;color:white;border-radius:999px;padding:3px 14px;
  font-size:16px;margin-bottom:14px}
.ok{color:#86efac}.bad{color:#fca5a5}
"""


class Timeline:
    def __init__(self) -> None:
        self.t0 = time.monotonic()
        self.marks: dict[str, float] = {}

    def mark(self, name: str) -> None:
        self.marks[name] = time.monotonic() - self.t0


async def caption(page: Page, step: str, text: str) -> None:
    await page.evaluate(CAPTION_JS, [step, text])


async def slide(page: Page, inner: str, secs: float) -> None:
    await page.set_content(
        f"<html><head><style>{SLIDE_CSS}</style></head><body><div class='box'>{inner}</div>"
        f"<script>{CURSOR_JS}</script></body></html>"
    )
    await page.wait_for_timeout(int(secs * 1000))


def pre(obj: Any) -> str:
    return f"<pre>{html.escape(json.dumps(obj, indent=2))}</pre>"


def intake(first: str, last: str, dob: str, mode: str, note: str, allergies: list[str], rx: str):
    last = f"{last}{RUN}"
    return {
        "form_type": "refill_request",
        "pharmacy_mode": mode,
        "patient": {
            "first_name": first,
            "last_name": last,
            "dob": dob,
            "ssn": "123-45-6789",
            "phone": "(503) 555-0142",
            "email": f"{first.lower()}.{last.lower()}@example.org",
            "address": "742 Evergreen Terrace, Springfield",
        },
        "clinical_notes": f"{first} {last} (DOB {dob}, SSN 123-45-6789, phone (503) 555-0142) {note}",
        "reported_allergies": allergies,
        "requested_formulation": rx,
    }


def lab(fhir_pid: str, flag: str, days_ago: int = 3) -> dict[str, Any]:
    value = {"H": 1150, "L": 90}.get(flag, 520)
    return {
        "resourceType": "DiagnosticReport",
        "status": "final",
        "code": {"text": "Hormone panel"},
        "subject": {"reference": f"Patient/{fhir_pid}"},
        "effectiveDateTime": (datetime.now(UTC) - timedelta(days=days_ago)).date().isoformat(),
        "contained": [
            {
                "resourceType": "Observation",
                "id": "tt",
                "status": "final",
                "code": {"text": "Total testosterone"},
                "valueQuantity": {"value": value, "unit": "ng/dL"},
                "interpretation": [
                    {
                        "coding": [
                            {
                                "system": "http://terminology.hl7.org/CodeSystem/v3-ObservationInterpretation",
                                "code": flag,
                            }
                        ]
                    }
                ],
            }
        ],
        "result": [{"reference": "#tt"}],
    }


async def post(h: httpx.AsyncClient, path: str, body: dict[str, Any]) -> dict[str, Any]:
    r = await h.post(f"{N8N}/webhook/{path}", json=body)
    r.raise_for_status()
    return r.json()


def n8n_workflow_ids() -> dict[str, str]:
    out = subprocess.run(
        ["docker", "exec", "hipaa-n8n", "n8n", "list:workflow"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    ids = {}
    for line in out.splitlines():
        if "|" not in line:
            continue
        wf_id, name = line.split("|", 1)
        key = "intake" if "Intake" in name else "lab" if "Lab" in name else "dispatch"
        ids[key] = wf_id.strip()
    return ids


async def dismiss_n8n_popups(page: Page) -> None:
    """Close n8n's "Production Checklist" popover as soon as it renders (it covers the canvas)."""
    close = page.locator('[data-test-id="suggested-actions-close"]').first
    try:
        await close.wait_for(state="visible", timeout=4000)
        await close.click()
    except Exception:  # noqa: BLE001 - popover not shown this time
        await page.keyboard.press("Escape")


async def show_n8n(page: Page, wf_id: str, step: str, text: str, executions: bool = False):
    await page.goto(f"{N8N}/workflow/{wf_id}")
    await page.wait_for_load_state("domcontentloaded")
    await caption(page, step, text)
    await dismiss_n8n_popups(page)
    await caption(page, step, text)
    await page.wait_for_timeout(5500)
    if executions:
        await page.goto(f"{N8N}/workflow/{wf_id}/executions")
        await dismiss_n8n_popups(page)
        await page.wait_for_timeout(1000)
        await caption(page, step, "Executions: every webhook call is logged inside the PHI zone.")
        await page.wait_for_timeout(3500)


async def replay_agent_video(page: Page, case_dir: Path, fill_secs: float) -> None:
    """Play the portal agent's own recording: the fill, then skip the idle HITL wait to Submit."""
    raw = next(iter(sorted(case_dir.glob("*.webm"))), None)
    assert raw and raw.stat().st_size > 0, f"no agent video in {case_dir} (PLAYWRIGHT_VIDEO_DIR?)"
    fixed = case_dir / "replay.webm"  # remux so the browser knows the duration
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-c", "copy", str(fixed)], check=True
    )
    src = "data:video/webm;base64," + base64.b64encode(fixed.read_bytes()).decode()
    await page.set_content(f"""<html><head><style>{SLIDE_CSS}
      video{{width:1180px;border-radius:12px;border:1px solid #334155;box-shadow:0 10px 40px #0008}}
      </style></head><body><div class='box' style='text-align:center'>
      <h2 id='t'>Replay · the agent's own recording of the legacy portal</h2>
      <video id='v' muted playsinline src='{src}'></video></div>
      <script>{CURSOR_JS}
      const v = document.getElementById('v'), t = document.getElementById('t'), fill = {fill_secs:.2f};
      let jumped = false;
      v.addEventListener('timeupdate', () => {{
        if (!jumped && v.currentTime >= fill && v.duration - v.currentTime > 4) {{
          jumped = true; v.currentTime = v.duration - 3.2;
          t.textContent = '…clinician approves → agent clicks Submit Order → confirmation';
        }}
      }});
      v.addEventListener('ended', () => window.__done = true);
      v.play();
      </script></body></html>""")
    await caption(
        page,
        "Agent replay",
        "Logs in, re-hydrates demographics from the encrypted vault, fills a "
        "multi-ingredient compound, verifies the DOM, then waits for approval.",
    )
    await page.wait_for_function("window.__done === true", timeout=120_000)
    await page.wait_for_timeout(1500)


async def dispatch_in_ui(page: Page, code: str, dose: str, directions: str) -> None:
    await page.get_by_label("Formulation").select_option(code)
    await page.wait_for_timeout(600)
    await page.locator("input[name=dose]").press_sequentially(dose, delay=120)
    await page.locator("input[name=refills]").fill("2")
    await page.locator("input[name=directions]").press_sequentially(directions, delay=25)
    await page.wait_for_timeout(500)


async def record(work: Path, bot_dir: Path) -> Path:
    email, password = os.environ["N8N_DEMO_EMAIL"], os.environ["N8N_DEMO_PASSWORD"]
    trello = TrelloClient()
    list_names = {
        trello.get_list_id(n): n
        for n in (
            "Clinical Triage",
            "Refill Queue",
            "Urgent Escalation",
            "Approved for Pharmacy",
            "Hold - Clinical Review",
            "Lab Review Required",
            "Completed / Shipped",
        )
    }

    async with httpx.AsyncClient(timeout=180) as h, async_playwright() as pw:
        browser = await pw.chromium.launch()

        # --- Unrecorded: n8n login (keeps the account email off camera) ---
        login = await browser.new_context()
        lp = await login.new_page()
        await lp.goto(f"{N8N}/signin")
        await lp.get_by_label("Email").fill(email)
        await lp.get_by_label("Password").fill(password)
        await lp.get_by_role("button", name="Sign in").click()
        await lp.wait_for_url(lambda u: "/signin" not in u, timeout=20_000)
        wf = n8n_workflow_ids()
        state = work / "n8n_state.json"
        await login.storage_state(path=str(state))
        await login.close()

        # --- Unrecorded: seed supporting cases so Groq latency isn't on camera ---
        b_in = intake(
            "Gideon",
            "Marchetti",
            "1981-03-22",
            "api",
            "requests a progesterone troche refill. Has a peanut allergy.",
            ["peanut"],
            "Progesterone troche",
        )
        c_in = intake(
            "Cordelia",
            "Fairbanks",
            "1977-10-12",
            "api",
            "requests testosterone cream refill.",
            [],
            "Testosterone cream",
        )
        d_in = intake(
            "Imogen",
            "Thackery",
            "1990-04-11",
            "api",
            "requests low dose naltrexone refill for fibromyalgia.",
            [],
            "LDN",
        )
        b = await post(h, "connecteam-intake", b_in)
        c = await post(h, "connecteam-intake", c_in)
        d = await post(h, "connecteam-intake", d_in)
        await post(h, "lab-diagnostic-report", lab(b["fhir_patient_id"], "N", 10))
        await post(h, "lab-diagnostic-report", lab(c["fhir_patient_id"], "N", 20))

        a_in = intake(
            "Rosalind",
            "Okonkwo",
            "1972-09-03",
            "legacy_portal",
            "requests a routine refill of Bi-Est 80/20 cream. Feels well, no new symptoms.",
            ["sulfa"],
            "Bi-Est cream",
        )

        # --- Recorded ---
        ctx = await browser.new_context(
            viewport={"width": W, "height": H},
            record_video_dir=str(work / "dash"),
            record_video_size={"width": W, "height": H},
            storage_state=str(state),
        )
        await ctx.add_init_script(CURSOR_JS)
        page = await ctx.new_page()
        tl = Timeline()

        await slide(
            page,
            """
          <span class='tag'>Portfolio demo · synthetic data only</span>
          <h1>HIPAA Clinical Workflow Orchestrator</h1>
          <p>Compounding-pharmacy clinic automation with a hard Zero-PHI boundary.</p>
          <ul><li>PHI redaction + AES-256 vault · Groq triage on de-identified text</li>
          <li>HAPI FHIR R4 EMR · Zero-PHI Trello board · n8n orchestration</li>
          <li>Deterministic safety guardrails · Playwright agent with human-in-the-loop</li>
          <li>Lab-result gating · SOP RAG copilot · immutable audit trail</li></ul>""",
            7,
        )

        shown = json.loads(json.dumps(a_in))
        await slide(
            page,
            f"""<h2>1 · Patient submits a Connecteam refill form</h2>
          <p>Raw form contains PHI (name, DOB, SSN, phone, address). It is POSTed to the n8n
          intake webhook.</p>{pre(shown)}""",
            1,
        )
        a_task = asyncio.create_task(post(h, "connecteam-intake", a_in))
        await page.wait_for_timeout(6500)
        a = await a_task
        case_a = a["case_id"]

        await show_n8n(
            page,
            wf["intake"],
            "n8n · Intake",
            "Webhook → FastAPI (PHI gateway → Groq triage → HAPI FHIR → Trello) → "
            "Zero-PHI receipt.",
            executions=True,
        )

        await page.goto(f"{UI}/")
        await page.get_by_role("tab", name="All").click()
        row = page.get_by_role("link", name=case_a)
        await row.wait_for()
        await caption(
            page,
            "Dashboard · Queue",
            f"New case <b>{case_a}</b>. Only opaque IDs: no name, DOB or diagnosis.",
        )
        await row.hover()
        await page.wait_for_timeout(5000)

        await page.goto(f"{UI}/audit")
        await page.get_by_label("Case ID").press_sequentially(case_a, delay=40)
        await page.get_by_text("trello_card_created").wait_for()
        await caption(
            page,
            "Audit log",
            "Vaulted → triaged → EMR synced → Trello card. Every row was scanned for "
            "PHI before it was written.",
        )
        await page.wait_for_timeout(6500)

        lab_a = lab(a["fhir_patient_id"], "N", 5)
        await slide(
            page,
            f"""<h2>2 · Lab result arrives from the EMR</h2>
          <p>FHIR DiagnosticReport (normal) → n8n lab webhook → filed in HAPI FHIR, so the
          90-day bloodwork rule can see it.</p>{pre(lab_a)}""",
            1,
        )
        await post(h, "lab-diagnostic-report", lab_a)
        await page.wait_for_timeout(5000)
        await show_n8n(
            page,
            wf["lab"],
            "n8n · Lab gating",
            "Abnormal H/L flags pause every pending order for that patient.",
        )

        await page.goto(f"{UI}/cases/{case_a}")
        await page.get_by_text("Dispatch prescription").wait_for()
        await caption(
            page,
            "3 · Dispatch (legacy portal pharmacy)",
            "Clinician enters the Rx. Guardrails run first: plain Python, not an LLM.",
        )
        await page.wait_for_timeout(2500)
        await dispatch_in_ui(page, "BIEST-CREAM", "2.5", "Apply 1 click to inner arm nightly")
        btn = page.get_by_role("button", name="Run guardrails & dispatch")
        await btn.hover()
        tl.mark("dispatch")
        await btn.click()
        approve = page.get_by_role("button", name="Approve & Dispatch")
        await approve.wait_for(timeout=120_000)
        await page.locator("img").wait_for()
        tl.mark("paused")
        await caption(
            page,
            "4 · Human-in-the-loop",
            "All 5 safety checks PASS. The agent filled the portal, verified every field "
            "against the EMR, took this screenshot and <b>stopped before Submit</b>.",
        )
        await page.wait_for_timeout(9000)
        await approve.hover()
        await page.wait_for_timeout(800)
        tl.mark("approve")
        await approve.click()
        await page.get_by_role("status").wait_for(timeout=60_000)
        await caption(
            page,
            "5 · Approved",
            "Agent submitted the order → pharmacy confirmation recorded, EMR "
            "MedicationRequest active, Trello card → Completed / Shipped.",
        )
        await page.wait_for_timeout(6500)

        await replay_agent_video(page, bot_dir / case_a, tl.marks["paused"] - tl.marks["dispatch"])

        await page.goto(f"{UI}/cases/{b['case_id']}")
        await page.get_by_text("Dispatch prescription").wait_for()
        await caption(
            page,
            "6 · Unsafe order",
            "Patient with a <b>peanut</b> allergy is prescribed a progesterone troche.",
        )
        await page.wait_for_timeout(2000)
        await dispatch_in_ui(
            page, "PROG-TROCHE", "100", "Dissolve 1 troche under tongue at bedtime"
        )
        await page.get_by_role("button", name="Run guardrails & dispatch").click()
        await page.get_by_text("Safety guardrails — blocked").wait_for(timeout=60_000)
        await page.get_by_text("Excipient allergy").scroll_into_view_if_needed()
        await caption(
            page,
            "6 · Blocked",
            "The inactive excipient (peanut oil) is caught. Order held, card → Hold – "
            "Clinical Review. The agent never runs.",
        )
        await page.wait_for_timeout(8000)

        lab_c = lab(c["fhir_patient_id"], "H", 0)
        await slide(
            page,
            f"""<h2>7 · Abnormal lab for a patient with a pending refill</h2>
          <p>Total testosterone flagged <b class='bad'>H</b> → n8n lab webhook.</p>
          {pre(lab_c["contained"][0])}""",
            1,
        )
        await post(h, "lab-diagnostic-report", lab_c)
        await page.wait_for_timeout(5000)
        await page.goto(f"{UI}/")
        await page.get_by_role("tab", name="Lab Review Required").click()
        await page.get_by_role("link", name=c["case_id"]).wait_for()
        await caption(
            page,
            "7 · Lab gating",
            f"{c['case_id']} was paused automatically: EMR order on-hold, card → Lab "
            "Review Required, dispatch now refused.",
        )
        await page.wait_for_timeout(6500)

        await show_n8n(
            page,
            wf["dispatch"],
            "n8n · Pharmacy dispatch",
            "External trigger for guardrails + dispatch (API pharmacy or Playwright portal).",
        )
        await post(
            h,
            "pharmacy-dispatch",
            {
                "case_id": d["case_id"],
                "order": {
                    "formulation_code": "LDN-CAP",
                    "dose": 4.5,
                    "dose_unit": "mg/day",
                    "quantity": 30,
                    "refills": 1,
                    "directions": "Take 1 capsule at bedtime",
                },
            },
        )
        await page.goto(f"{UI}/")
        await page.get_by_role("tab", name="Dispatched").click()
        await page.get_by_role("link", name=d["case_id"]).wait_for()
        await caption(
            page,
            "8 · API pharmacy (Path A)",
            f"{d['case_id']} dispatched through n8n → guardrails → pharmacy REST API.",
        )
        await page.wait_for_timeout(5500)

        await page.get_by_role("button", name="SOP Copilot").click()
        await page.get_by_label("Question").press_sequentially(
            "How recent must bloodwork be before a hormone order ships?", delay=35
        )
        await page.get_by_role("button", name="Ask").click()
        await caption(
            page,
            "9 · SOP Copilot",
            "RAG over 12 clinic SOPs: local embeddings + pgvector + Groq. The question is "
            "redacted first.",
        )
        await page.locator("aside p.whitespace-pre-wrap").wait_for(
            timeout=90_000
        )  # answer, cited or not
        await page.wait_for_timeout(800)
        await caption(
            page,
            "9 · SOP Copilot",
            "Answers only from the SOPs, with exact document § section citations.",
        )
        await page.wait_for_timeout(8000)

        await page.goto(f"{UI}/audit")
        await page.get_by_label("Case ID").press_sequentially(case_a, delay=30)
        await page.get_by_text("pharmacy_order_submitted").wait_for()
        await caption(
            page,
            "10 · Complete auditability",
            "Unbroken chain from intake webhook to pharmacy confirmation, with zero PHI.",
        )
        await page.wait_for_timeout(8000)

        cards = []
        for cid in (
            a["trello_card_id"],
            b["trello_card_id"],
            c["trello_card_id"],
            d["trello_card_id"],
        ):
            card = await trello.get_card(cid)
            cards.append({"card": card["name"], "list": list_names.get(card["idList"], "?")})
        await slide(
            page,
            f"""<h2>11 · Trello board (live API read)</h2>
          <p>The cards carry case IDs, task type and priority only. <span class='ok'>Zero PHI.</span></p>
          {pre(cards)}""",
            9,
        )

        await slide(
            page,
            """<h2>Verified</h2><ul>
          <li class='ok'>15 / 15 synthetic end-to-end scenarios pass (exact audit trails)</li>
          <li class='ok'>Zero-PHI sweep of every audit row and Trello card</li>
          <li class='ok'>Allergy · excipient · dosage · 90-day lab rules block deterministically</li>
          <li class='ok'>Agent never submits without an explicit clinician approval</li></ul>
          <p>FastAPI · PostgreSQL + pgvector · Redis · HAPI FHIR · n8n · Groq · Playwright ·
          Next.js</p>""",
            7,
        )
        tl.mark("end")

        video = page.video
        await ctx.close()
        assert video
        dash = Path(await video.path())
        await browser.close()

    state.unlink(missing_ok=True)
    for cid in (a["trello_card_id"], b["trello_card_id"], c["trello_card_id"], d["trello_card_id"]):
        await trello.delete_card(cid)
    return dash


def duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return float(out)


def render(dash: Path, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(dash),
            "-vf",
            "fps=25",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "22",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(out),
        ],
        check=True,
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--bot-video-dir", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    shutil.rmtree(args.work / "dash", ignore_errors=True)
    args.work.mkdir(parents=True, exist_ok=True)
    dash = asyncio.run(record(args.work, args.bot_video_dir))
    render(dash, args.out)
    print(f"wrote {args.out} ({duration(args.out):.0f}s)")


if __name__ == "__main__":
    main()
