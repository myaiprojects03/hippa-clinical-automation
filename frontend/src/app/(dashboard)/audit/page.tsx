"use client";

import { useEffect, useState } from "react";

import { type AuditLog, api } from "@/lib/api";

const STATUS_CLS: Record<string, string> = {
  success: "text-emerald-700",
  blocked: "text-rose-700",
  error: "text-rose-700",
  paused: "text-violet-700",
  approved: "text-emerald-700",
  rejected: "text-rose-700",
};

export default function AuditPage() {
  const [filters, setFilters] = useState({ case_id: "", service_name: "", status: "" });
  const [logs, setLogs] = useState<AuditLog[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    const t = setTimeout(async () => {
      try {
        const data = await api.auditLogs(filters);
        if (!cancelled) {
          setLogs(data);
          setError("");
        }
      } catch (err) {
        if (!cancelled) setError((err as Error).message);
      }
    }, 300); // debounce typing
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, [filters]);

  const input = "rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm";

  return (
    <div>
      <h1 className="mb-1 text-xl font-semibold">Compliance Audit Log</h1>
      <p className="mb-4 text-sm text-slate-500">
        Append-only and Zero-PHI enforced: every row was scanned for identifiers before it was written.
      </p>

      <div className="mb-4 flex flex-wrap gap-2">
        <input
          aria-label="Case ID"
          placeholder="CASE-2026-XXXX"
          value={filters.case_id}
          onChange={(e) => setFilters({ ...filters, case_id: e.target.value.trim() })}
          className={`${input} font-mono`}
        />
        <select
          aria-label="Service"
          value={filters.service_name}
          onChange={(e) => setFilters({ ...filters, service_name: e.target.value })}
          className={input}
        >
          <option value="">All services</option>
          {["phi_gateway", "triage_service", "fhir_client", "trello_client", "pharmacy_dispatch", "clinician_hitl", "playwright_agent", "lab_gating"].map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
        <select
          aria-label="Status"
          value={filters.status}
          onChange={(e) => setFilters({ ...filters, status: e.target.value })}
          className={input}
        >
          <option value="">All statuses</option>
          {Object.keys(STATUS_CLS).map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
      </div>

      {error && <p className="mb-4 rounded-md bg-rose-50 p-3 text-sm text-rose-800">Could not load audit log: {error}</p>}

      <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <th className="px-3 py-2">#</th>
              <th className="px-3 py-2">Time (local)</th>
              <th className="px-3 py-2">Case</th>
              <th className="px-3 py-2">Service</th>
              <th className="px-3 py-2">Action</th>
              <th className="px-3 py-2">Status</th>
              <th className="px-3 py-2">Details</th>
            </tr>
          </thead>
          <tbody>
            {logs === null && (
              <tr><td colSpan={7} className="px-3 py-6 text-center text-slate-500">Loading…</td></tr>
            )}
            {logs?.length === 0 && (
              <tr><td colSpan={7} className="px-3 py-6 text-center text-slate-500">No matching events.</td></tr>
            )}
            {logs?.map((l) => (
              <tr key={l.id} className="border-t border-slate-100 align-top">
                <td className="px-3 py-2 tabular-nums text-slate-400">{l.id}</td>
                <td className="whitespace-nowrap px-3 py-2 tabular-nums">{new Date(l.timestamp).toLocaleString()}</td>
                <td className="whitespace-nowrap px-3 py-2">
                  {l.case_id ? (
                    <button
                      className="font-mono text-sky-700 hover:underline"
                      onClick={() => setFilters({ ...filters, case_id: l.case_id ?? "" })}
                    >
                      {l.case_id}
                    </button>
                  ) : (
                    <span className="font-mono text-slate-400">{l.patient_token}</span>
                  )}
                </td>
                <td className="px-3 py-2">{l.service_name}</td>
                <td className="px-3 py-2 font-medium">{l.action}</td>
                <td className={`px-3 py-2 font-medium ${STATUS_CLS[l.status] ?? ""}`}>{l.status}</td>
                <td className="max-w-md px-3 py-2 font-mono text-xs text-slate-600">
                  {l.details_json ? JSON.stringify(l.details_json) : ""}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
