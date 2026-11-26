"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { PassFail, StatusBadge } from "@/components/StatusBadge";
import { type CaseDetail, type FormularyItem, api } from "@/lib/api";

const RULE_LABEL: Record<string, string> = {
  formulary: "Formulary",
  allergy_active: "Active-ingredient allergy",
  allergy_excipient: "Excipient allergy",
  dosage: "Dosage bounds",
  lab_recency: "Bloodwork ≤ 90 days",
};

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4">
      <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-slate-500">{title}</h2>
      {children}
    </section>
  );
}

function Field({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-4 border-b border-slate-100 py-1.5 text-sm last:border-0">
      <dt className="text-slate-500">{label}</dt>
      <dd className="text-right font-medium">{value ?? "—"}</dd>
    </div>
  );
}

export default function CaseView() {
  const { caseId } = useParams<{ caseId: string }>();
  const [c, setCase] = useState<CaseDetail | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    try {
      setCase(await api.getCase(caseId));
    } catch (err) {
      setError((err as Error).message);
    }
  }, [caseId]);

  useEffect(() => {
    const t = setTimeout(load, 0);
    return () => clearTimeout(t);
  }, [load]);

  async function act(label: string, fn: () => Promise<string>) {
    setBusy(label);
    setError("");
    setNotice("");
    try {
      setNotice(await fn());
      await load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(null);
    }
  }

  if (!c) {
    return <p className="text-sm text-slate-500">{error ? `Could not load case: ${error}` : "Loading…"}</p>;
  }

  const report = c.guardrail_report_json;
  const rx = c.prescription;
  const canDispatch = c.status === "triaged" || c.status === "hold_clinical_review";

  return (
    <div>
      <div className="mb-4 flex items-center gap-3">
        <Link href="/" className="text-sm text-slate-500 hover:text-slate-900">← Queue</Link>
        <h1 className="font-mono text-xl font-semibold">{c.case_id}</h1>
        <StatusBadge status={c.status} />
        <span className="text-sm text-slate-500">
          {c.form_type.replace("_", " ")} · urgency {c.urgency_score}/5 ·{" "}
          {c.pharmacy_mode === "api" ? "API pharmacy" : "Legacy portal"}
        </span>
      </div>

      {notice && <p role="status" className="mb-4 rounded-md bg-emerald-50 p-3 text-sm text-emerald-900">{notice}</p>}
      {error && <p role="alert" className="mb-4 rounded-md bg-rose-50 p-3 text-sm text-rose-800">{error}</p>}

      <div className="grid gap-4 lg:grid-cols-2">
        {/* Left: EMR prescription + deterministic safety */}
        <div className="space-y-4">
          <Card title="De-identified summary">
            <p className="text-sm leading-relaxed">{c.triage_json?.deidentified_summary ?? c.sanitized_summary}</p>
            {c.triage_json?.requested_formulation && (
              <p className="mt-2 text-sm text-slate-500">Requested: {c.triage_json.requested_formulation}</p>
            )}
          </Card>

          {rx && (
            <Card title="EMR prescription (FHIR MedicationRequest)">
              <dl>
                <Field label="Formulation" value={rx.formulation_name} />
                <Field label="Dose" value={`${rx.dose} ${rx.dose_unit}`} />
                <Field label="Quantity" value={rx.quantity} />
                <Field label="Refills" value={rx.refills} />
                <Field label="Directions" value={rx.directions} />
                <Field label="EMR status" value={rx.fhir_status} />
                {c.pharmacy_order_id && <Field label="Pharmacy order" value={<span className="font-mono">{c.pharmacy_order_id}</span>} />}
              </dl>
            </Card>
          )}

          {report && (
            <Card title={`Safety guardrails — ${report.passed ? "all passed" : "blocked"}`}>
              <ul className="space-y-2">
                {report.checks.map((ch) => (
                  <li key={ch.rule} className="flex items-start gap-3 text-sm">
                    <PassFail passed={ch.passed} />
                    <div>
                      <p className="font-medium">{RULE_LABEL[ch.rule] ?? ch.rule}</p>
                      <p className="text-slate-500">{ch.reason}</p>
                    </div>
                  </li>
                ))}
              </ul>
            </Card>
          )}

          {canDispatch && (
            <DispatchForm
              busy={busy === "dispatch"}
              onDispatch={(order) =>
                act("dispatch", async () => `Dispatch result: ${(await api.dispatch(c.case_id, order)).status}`)
              }
            />
          )}
        </div>

        {/* Right: Playwright pre-submit screenshot + HITL decision */}
        <div className="space-y-4">
          <Card title="Legacy portal pre-submission screenshot">
            {c.screenshot_available ? (
              // eslint-disable-next-line @next/next/no-img-element -- PHI image from API, must not go through the image optimizer cache
              <img
                src={api.screenshotUrl(c.case_id, c.updated_at)}
                alt={`Portal review page for ${c.case_id} before submission`}
                className="w-full rounded border border-slate-200"
              />
            ) : (
              <p className="text-sm text-slate-500">No screenshot. Legacy-portal orders show one after dispatch.</p>
            )}
          </Card>

          {c.status === "awaiting_hitl" && (
            <HitlPanel
              busy={busy}
              onDecide={(decision, note) =>
                act(decision, async () => {
                  const r = await api.decide(c.case_id, decision, note);
                  return r.pharmacy_order_id
                    ? `Order submitted. Pharmacy confirmation ${r.pharmacy_order_id}.`
                    : `Submission ${r.status}. Card moved to Hold – Clinical Review.`;
                })
              }
            />
          )}
        </div>
      </div>
    </div>
  );
}

function HitlPanel({
  busy,
  onDecide,
}: {
  busy: string | null;
  onDecide: (d: "approved" | "rejected", note: string) => void;
}) {
  const [note, setNote] = useState("");
  return (
    <Card title="Clinician verification">
      <p className="mb-3 text-sm text-slate-600">
        Check every field in the screenshot against the EMR prescription. The agent submits only after you approve.
      </p>
      <label className="mb-3 block text-sm">
        <span className="text-slate-500">Note (optional, no patient identifiers)</span>
        <input
          value={note}
          onChange={(e) => setNote(e.target.value)}
          maxLength={280}
          className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5"
        />
      </label>
      <div className="flex gap-2">
        <button
          disabled={busy !== null}
          onClick={() => onDecide("approved", note)}
          className="rounded-md bg-emerald-700 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-800 disabled:opacity-40"
        >
          {busy === "approved" ? "Submitting order…" : "Approve & Dispatch"}
        </button>
        <button
          disabled={busy !== null}
          onClick={() => onDecide("rejected", note)}
          className="rounded-md border border-rose-300 bg-white px-4 py-2 text-sm font-medium text-rose-700 hover:bg-rose-50 disabled:opacity-40"
        >
          {busy === "rejected" ? "Rejecting…" : "Reject"}
        </button>
      </div>
    </Card>
  );
}

function DispatchForm({
  busy,
  onDispatch,
}: {
  busy: boolean;
  onDispatch: (order: {
    formulation_code: string;
    dose: number;
    dose_unit: string;
    quantity: number;
    refills: number;
    directions: string;
  }) => void;
}) {
  const [formulary, setFormulary] = useState<FormularyItem[]>([]);
  const [code, setCode] = useState("");

  useEffect(() => {
    api.formulary().then((items) => {
      setFormulary(items);
      setCode((prev) => prev || items[0]?.code || "");
    });
  }, []);

  const item = formulary.find((f) => f.code === code);
  const input = "mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5";

  function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    onDispatch({
      formulation_code: code,
      dose: Number(f.get("dose")),
      dose_unit: item?.dose_unit ?? "mg/day",
      quantity: Number(f.get("quantity")),
      refills: Number(f.get("refills")),
      directions: String(f.get("directions")),
    });
  }

  return (
    <Card title="Dispatch prescription">
      <form onSubmit={submit} className="grid grid-cols-2 gap-3 text-sm">
        <label className="col-span-2">
          <span className="text-slate-500">Formulation</span>
          <select value={code} onChange={(e) => setCode(e.target.value)} className={input}>
            {formulary.map((f) => (
              <option key={f.code} value={f.code}>{f.name}</option>
            ))}
          </select>
          {item && (
            <span className="mt-1 block text-xs text-slate-500">
              Range {item.min_dose}–{item.max_dose} {item.dose_unit} · excipients: {item.excipients.join(", ")}
              {item.requires_recent_labs && " · labs ≤ 90 days"}
            </span>
          )}
        </label>
        <label>
          <span className="text-slate-500">Dose ({item?.dose_unit ?? "mg/day"})</span>
          <input name="dose" type="number" step="0.01" min="0.01" required className={input} />
        </label>
        <label>
          <span className="text-slate-500">Quantity</span>
          <input name="quantity" type="number" min="1" max="365" defaultValue={30} required className={input} />
        </label>
        <label>
          <span className="text-slate-500">Refills</span>
          <input name="refills" type="number" min="0" max="11" defaultValue={0} required className={input} />
        </label>
        <label className="col-span-2">
          <span className="text-slate-500">Directions</span>
          <input name="directions" required maxLength={280} className={input} />
        </label>
        <button
          disabled={busy || !code}
          className="col-span-2 rounded-md bg-slate-900 px-4 py-2 font-medium text-white disabled:opacity-40"
        >
          {busy ? "Running guardrails…" : "Run guardrails & dispatch"}
        </button>
      </form>
    </Card>
  );
}
