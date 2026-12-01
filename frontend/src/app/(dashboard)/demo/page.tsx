"use client";

// Stand-in for the n8n webhooks in the hosted demo: sends a Connecteam-style intake or an EMR lab
// result straight to the backend. All sample identities are fictional.
import Link from "next/link";
import { useEffect, useState } from "react";

import { type DemoScenario, type IntakeResult, api } from "@/lib/api";

function labReport(fhirPatientId: string, daysAgo: number, flag: string) {
  const date = new Date(Date.now() - daysAgo * 86_400_000).toISOString().slice(0, 10);
  return {
    resourceType: "DiagnosticReport",
    status: "final",
    code: { text: "Hormone panel" },
    subject: { reference: `Patient/${fhirPatientId}` },
    effectiveDateTime: date,
    contained: [
      {
        resourceType: "Observation",
        id: "o1",
        status: "final",
        code: { text: "Total testosterone" },
        interpretation: [
          {
            coding: [
              { system: "http://terminology.hl7.org/CodeSystem/v3-ObservationInterpretation", code: flag },
            ],
          },
        ],
      },
    ],
    result: [{ reference: "#o1" }],
  };
}

const box = "rounded-lg border border-slate-200 bg-white p-5 shadow-sm";
const input = "rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm";
const button =
  "rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50";

export default function DemoPage() {
  const [scenarios, setScenarios] = useState<DemoScenario[]>([]);
  const [selected, setSelected] = useState<DemoScenario | null>(null);
  const [json, setJson] = useState("");
  const [result, setResult] = useState<IntakeResult | null>(null);
  const [fhirId, setFhirId] = useState("");
  const [lab, setLab] = useState({ flag: "N", daysAgo: 10 });
  const [labOut, setLabOut] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    api.demoScenarios().then(setScenarios).catch((e: Error) => setError(e.message));
  }, []);

  function pick(id: string) {
    const sc = scenarios.find((s) => s.id === id) ?? null;
    setSelected(sc);
    setJson(sc ? JSON.stringify(sc.intake, null, 2) : "");
    setResult(null);
  }

  async function run(name: string, fn: () => Promise<void>) {
    setBusy(name);
    setError("");
    try {
      await fn();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  const sendIntake = () =>
    run("intake", async () => {
      const out = await api.intake(JSON.parse(json));
      setResult(out);
      setFhirId(out.fhir_patient_id);
    });

  const sendLab = () =>
    run("lab", async () => {
      const out = await api.labResult(labReport(fhirId.trim(), lab.daysAgo, lab.flag));
      setLabOut(
        out.abnormal_flags.length
          ? `Abnormal (${out.abnormal_flags.join(", ")}). Paused cases: ${out.paused_case_ids.join(", ") || "none"}`
          : "Normal result filed as bloodwork on the EMR.",
      );
    });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold">Send test data</h1>
        <p className="text-sm text-slate-600">
          Simulates the inbound webhooks (Connecteam intake form, EMR lab result). All patients are fictional.
        </p>
      </div>
      {error && <p className="rounded-md bg-rose-50 px-3 py-2 text-sm text-rose-800">{error}</p>}

      <section className={box}>
        <h2 className="mb-3 font-medium">1. Patient intake</h2>
        <select className={input} value={selected?.id ?? ""} onChange={(e) => pick(e.target.value)}>
          <option value="">Choose a sample scenario…</option>
          {scenarios.map((s) => (
            <option key={s.id} value={s.id}>
              {s.id}: {s.title}
            </option>
          ))}
        </select>
        {selected && (
          <>
            <label className="mt-3 block text-xs text-slate-500">Intake payload (editable)</label>
            <textarea
              className={`${input} h-64 w-full font-mono text-xs`}
              value={json}
              onChange={(e) => setJson(e.target.value)}
            />
            {selected.order && (
              <p className="mt-2 text-xs text-slate-600">
                Suggested prescription to enter on the case page: {selected.order.formulation_code},{" "}
                {selected.order.dose} {selected.order.dose_unit}, qty {selected.order.quantity}, refills{" "}
                {selected.order.refills}, &ldquo;{selected.order.directions}&rdquo;
                {selected.hitl_decision && ` → then ${selected.hitl_decision} it.`}
              </p>
            )}
            <button className={`${button} mt-3`} disabled={!!busy} onClick={sendIntake}>
              {busy === "intake" ? "Redacting, triaging, syncing EMR + Trello…" : "Submit intake"}
            </button>
          </>
        )}
        {result && (
          <p className="mt-3 text-sm">
            Created{" "}
            <Link className="font-medium text-blue-700 underline" href={`/cases/${result.case_id}`}>
              {result.case_id}
            </Link>{" "}
            → {result.trello_list} ({result.status}). EMR patient ID: <code>{result.fhir_patient_id}</code>
          </p>
        )}
      </section>

      <section className={box}>
        <h2 className="mb-3 font-medium">2. Lab result (optional)</h2>
        <p className="mb-3 text-xs text-slate-600">
          Normal (N) files recent bloodwork. High (H) or Low (L) pauses the patient&apos;s pending orders.
        </p>
        <div className="flex flex-wrap items-end gap-3">
          <label className="text-xs text-slate-500">
            EMR patient ID
            <input className={`${input} block`} value={fhirId} onChange={(e) => setFhirId(e.target.value)} />
          </label>
          <label className="text-xs text-slate-500">
            Result
            <select
              className={`${input} block`}
              value={lab.flag}
              onChange={(e) => setLab({ ...lab, flag: e.target.value })}
            >
              <option value="N">Normal (N)</option>
              <option value="H">High (H)</option>
              <option value="L">Low (L)</option>
            </select>
          </label>
          <label className="text-xs text-slate-500">
            Days ago
            <input
              type="number"
              min={0}
              className={`${input} block w-24`}
              value={lab.daysAgo}
              onChange={(e) => setLab({ ...lab, daysAgo: Number(e.target.value) })}
            />
          </label>
          <button className={button} disabled={!!busy || !fhirId.trim()} onClick={sendLab}>
            {busy === "lab" ? "Sending…" : "Send lab result"}
          </button>
        </div>
        {labOut && <p className="mt-3 text-sm">{labOut}</p>}
      </section>
    </div>
  );
}
