"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { STATUS_LABEL, StatusBadge } from "@/components/StatusBadge";
import { type CaseStatus, type CaseSummary, api } from "@/lib/api";

const FILTERS: CaseStatus[] = [
  "awaiting_hitl",
  "hold_clinical_review",
  "lab_review_required",
  "triaged",
  "dispatched",
  "rejected",
];

export default function QueuePage() {
  const [cases, setCases] = useState<CaseSummary[] | null>(null);
  const [filter, setFilter] = useState<CaseStatus | "all">("awaiting_hitl");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const data = await api.listCases();
      setCases(data);
      setError("");
    } catch (err) {
      setError((err as Error).message);
    }
  }, []);

  useEffect(() => {
    // ponytail: 10s polling; switch to SSE if the queue gets busy.
    const first = setTimeout(load, 0);
    const timer = setInterval(load, 10_000);
    return () => {
      clearTimeout(first);
      clearInterval(timer);
    };
  }, [load]);

  const count = (s: CaseStatus) => cases?.filter((c) => c.status === s).length ?? 0;
  const shown = cases?.filter((c) => filter === "all" || c.status === filter) ?? [];

  return (
    <div>
      <h1 className="mb-4 text-xl font-semibold">Case Queue</h1>

      <div className="mb-4 flex flex-wrap gap-2" role="tablist">
        {[...FILTERS, "all" as const].map((s) => (
          <button
            key={s}
            role="tab"
            aria-selected={filter === s}
            onClick={() => setFilter(s)}
            className={`rounded-md border px-3 py-1.5 text-sm ${
              filter === s
                ? "border-slate-900 bg-slate-900 text-white"
                : "border-slate-300 bg-white hover:bg-slate-50"
            }`}
          >
            {s === "all" ? "All" : STATUS_LABEL(s)}
            <span className="ml-2 tabular-nums opacity-70">{s === "all" ? (cases?.length ?? 0) : count(s)}</span>
          </button>
        ))}
      </div>

      {error && <p className="mb-4 rounded-md bg-rose-50 p-3 text-sm text-rose-800">Could not load cases: {error}</p>}

      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <th className="px-4 py-2">Case</th>
              <th className="px-4 py-2">Type</th>
              <th className="px-4 py-2">Urgency</th>
              <th className="px-4 py-2">Status</th>
              <th className="px-4 py-2">Pharmacy</th>
              <th className="px-4 py-2">Updated</th>
            </tr>
          </thead>
          <tbody>
            {cases === null && (
              <tr>
                <td colSpan={6} className="px-4 py-6 text-center text-slate-500">Loading…</td>
              </tr>
            )}
            {cases !== null && shown.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-6 text-center text-slate-500">No cases in this queue.</td>
              </tr>
            )}
            {shown.map((c) => (
              <tr key={c.case_id} className="border-t border-slate-100 hover:bg-slate-50">
                <td className="px-4 py-2 font-mono">
                  <Link href={`/cases/${c.case_id}`} className="text-sky-700 hover:underline">
                    {c.case_id}
                  </Link>
                </td>
                <td className="px-4 py-2">{c.form_type.replace("_", " ")}</td>
                <td className={`px-4 py-2 tabular-nums ${c.urgency_score >= 4 ? "font-semibold text-rose-700" : ""}`}>
                  {c.urgency_score}/5
                </td>
                <td className="px-4 py-2"><StatusBadge status={c.status} /></td>
                <td className="px-4 py-2">{c.pharmacy_mode === "api" ? "API" : "Legacy portal"}</td>
                <td className="px-4 py-2 text-slate-500">{new Date(c.updated_at).toLocaleString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
