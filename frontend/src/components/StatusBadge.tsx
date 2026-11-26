import type { CaseStatus } from "@/lib/api";

const STYLES: Record<CaseStatus, [string, string]> = {
  redacted: ["Redacted", "bg-slate-100 text-slate-700"],
  triaged: ["Triaged", "bg-sky-100 text-sky-800"],
  hold_clinical_review: ["Hold – Clinical Review", "bg-amber-100 text-amber-900"],
  lab_review_required: ["Lab Review Required", "bg-orange-100 text-orange-900"],
  awaiting_hitl: ["Awaiting Approval", "bg-violet-100 text-violet-900"],
  dispatched: ["Dispatched", "bg-emerald-100 text-emerald-800"],
  rejected: ["Rejected", "bg-rose-100 text-rose-800"],
};

export const STATUS_LABEL = (s: CaseStatus) => STYLES[s]?.[0] ?? s;

export function StatusBadge({ status }: { status: CaseStatus }) {
  const [label, cls] = STYLES[status] ?? [status, "bg-slate-100 text-slate-700"];
  return (
    <span className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-medium ${cls}`}>
      {label}
    </span>
  );
}

export function PassFail({ passed }: { passed: boolean }) {
  return (
    <span
      className={`inline-block w-12 rounded px-1.5 py-0.5 text-center text-xs font-bold ${
        passed ? "bg-emerald-600 text-white" : "bg-rose-600 text-white"
      }`}
    >
      {passed ? "PASS" : "FAIL"}
    </span>
  );
}
