// Browser agent for the mock legacy pharmacy portal, called only by the FastAPI backend.
// Lives here (Node) because Vercel can run serverless Chromium in Node functions, not Python ones.
// Every run is a fresh browser: fill -> read the review page -> optionally Submit. The backend owns
// the HITL decision and the comparison against the EMR prescription.
import chromium from "@sparticuz/chromium";
import puppeteer, { type Page } from "puppeteer-core";

export const maxDuration = 120;

interface AgentRequest {
  patient: { first_name: string; last_name: string; dob: string; phone?: string | null };
  formulation: { name: string; actives: Record<string, number> };
  order: { dose: string; dose_unit: string; quantity: number; refills: number; directions: string };
  username: string;
  password: string;
  review_test_ids: string[];
  expected?: Record<string, string>; // required when submit=true
  submit: boolean;
}

const sel = (id: string) => `[data-testid="${id}"]`;

async function fill(page: Page, id: string, value: string) {
  await page.locator(sel(id)).fill(value);
}

async function launch() {
  if (process.env.VERCEL) {
    return puppeteer.launch({
      args: chromium.args,
      executablePath: await chromium.executablePath(),
      headless: true,
    });
  }
  const executablePath = process.env.CHROME_EXECUTABLE_PATH;
  if (!executablePath) throw new Error("Set CHROME_EXECUTABLE_PATH for local runs");
  return puppeteer.launch({ executablePath, headless: true });
}

export async function POST(request: Request) {
  const secret = process.env.PORTAL_AGENT_SECRET;
  if (!secret || request.headers.get("x-portal-agent-secret") !== secret) {
    return Response.json({ detail: "forbidden" }, { status: 403 });
  }
  const body = (await request.json()) as AgentRequest;
  if (body.submit && !body.expected) {
    return Response.json({ detail: "expected values are required to submit" }, { status: 400 });
  }
  // Only ever drive this deployment's own mock portal, never a caller-supplied URL.
  const base = `${new URL(request.url).origin}/mock-pharmacy`;

  const browser = await launch();
  try {
    const page = await browser.newPage();
    await page.setViewport({ width: 1280, height: 800 });

    await page.goto(`${base}/login`, { waitUntil: "networkidle0" });
    await fill(page, "login-username", body.username);
    await fill(page, "login-password", body.password);
    await page.locator(sel("login-submit")).click();

    await page.waitForSelector(sel("patient-first-name"));
    const p = body.patient;
    await fill(page, "patient-first-name", p.first_name);
    await fill(page, "patient-last-name", p.last_name);
    await fill(page, "patient-dob", p.dob);
    await fill(page, "patient-phone", p.phone ?? "");
    await page.locator(sel("lookup-continue")).click();

    await page.waitForSelector(sel("compound-formulation"));
    await fill(page, "compound-formulation", body.formulation.name);
    const actives = Object.entries(body.formulation.actives);
    for (const [i, [name, pct]] of actives.entries()) {
      if (i > 0) await page.locator(sel("add-ingredient")).click();
      await fill(page, `ingredient-name-${i}`, name);
      await fill(page, `ingredient-percent-${i}`, String(pct));
    }
    const o = body.order;
    await fill(page, "compound-dose", o.dose);
    await page.select(sel("compound-dose-unit"), o.dose_unit);
    await fill(page, "compound-quantity", String(o.quantity));
    await fill(page, "compound-refills", String(o.refills));
    await fill(page, "compound-directions", o.directions);
    await page.locator(sel("compound-continue")).click();

    await page.waitForSelector(sel("submit-order"));
    const review: Record<string, string | null> = {};
    for (const id of body.review_test_ids) {
      const els = await page.$$(sel(id));
      review[id] = els.length === 1 ? (await els[0].evaluate((e) => (e as HTMLElement).innerText)).trim() : null;
    }

    if (!body.submit) {
      const screenshot = await page.screenshot({ fullPage: true, encoding: "base64" });
      return Response.json({ review, screenshot_b64: screenshot });
    }

    // Re-verify this fresh fill before clicking Submit: never submit something the clinician didn't see.
    const mismatched = Object.entries(body.expected!)
      .filter(([id, value]) => review[id] !== value)
      .map(([id]) => id);
    if (mismatched.length) return Response.json({ review, mismatched, confirmation_id: null });

    await page.locator(sel("submit-order")).click();
    const conf = await page.waitForSelector(sel("order-confirmation-id"), { timeout: 15_000 });
    const confirmation_id = (await conf!.evaluate((e) => (e as HTMLElement).innerText)).trim();
    return Response.json({ review, mismatched: [], confirmation_id });
  } finally {
    await browser.close();
  }
}
