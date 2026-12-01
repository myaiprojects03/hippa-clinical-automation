// Single place for every FastAPI call the dashboard makes.

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
// ponytail: mock clinician identity (MVP); replace with the signed-in user's ID once SSO exists.
export const CLINICIAN_ID = "DR-0042";

export type CaseStatus =
  | "redacted"
  | "triaged"
  | "hold_clinical_review"
  | "lab_review_required"
  | "awaiting_hitl"
  | "dispatched"
  | "rejected";

export interface CaseSummary {
  case_id: string;
  form_type: string;
  status: CaseStatus;
  urgency_score: number;
  trello_list: string | null;
  pharmacy_mode: "api" | "legacy_portal" | null;
  created_at: string;
  updated_at: string;
}

export interface GuardrailCheck {
  rule: string;
  passed: boolean;
  reason: string;
}

export interface Prescription {
  fhir_status: string | null;
  formulation_code: string | null;
  formulation_name: string | null;
  dose: number | null;
  dose_unit: string | null;
  quantity: number | null;
  refills: number | null;
  directions: string | null;
}

export interface CaseDetail extends CaseSummary {
  sanitized_summary: string;
  triage_json: {
    chief_complaint?: string;
    allergies?: string[];
    requested_formulation?: string | null;
    target_queue?: string;
    deidentified_summary?: string;
  } | null;
  guardrail_report_json: { passed: boolean; checks: GuardrailCheck[] } | null;
  pharmacy_order_id: string | null;
  fhir_med_request_id: string | null;
  prescription: Prescription | null;
  screenshot_available: boolean;
}

export interface AuditLog {
  id: number;
  timestamp: string;
  service_name: string;
  action: string;
  case_id: string | null;
  patient_token: string | null;
  status: string;
  details_json: Record<string, unknown> | null;
}

export interface FormularyItem {
  code: string;
  name: string;
  actives: Record<string, number>;
  excipients: string[];
  dose_unit: string;
  min_dose: number;
  max_dose: number;
  requires_recent_labs: boolean;
}

export interface PrescriptionOrder {
  formulation_code: string;
  dose: number;
  dose_unit: string;
  quantity: number;
  refills: number;
  directions: string;
}

export interface SopAnswer {
  answer: string;
  citations: { ref: number; doc_title: string; section: string; source_file: string; excerpt: string }[];
}

export interface DemoScenario {
  id: string;
  title: string;
  intake: Record<string, unknown>;
  order?: PrescriptionOrder;
  hitl_decision?: string;
}

export interface IntakeResult {
  case_id: string;
  fhir_patient_id: string;
  status: string;
  trello_list: string;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    cache: "no-store",
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new Error(body?.detail ? String(body.detail) : `${res.status} ${res.statusText}`);
  }
  return res.json() as Promise<T>;
}

const post = <T>(path: string, body: unknown) =>
  request<T>(path, { method: "POST", body: JSON.stringify(body) });

function query(params: Record<string, string | undefined>): string {
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v) as [string, string][]);
  return q.size ? `?${q}` : "";
}

export const api = {
  listCases: (status?: string) => request<CaseSummary[]>(`/api/v1/cases${query({ status })}`),
  getCase: (id: string) => request<CaseDetail>(`/api/v1/cases/${id}`),
  screenshotUrl: (id: string, v: string) => `${API_URL}/api/v1/cases/${id}/screenshot?v=${v}`,
  formulary: () => request<FormularyItem[]>("/api/v1/pharmacy/formulary"),
  dispatch: (id: string, order: PrescriptionOrder) =>
    post<{ status: string }>(`/api/v1/pharmacy/dispatch/${id}`, order),
  decide: (id: string, decision: "approved" | "rejected", note?: string) =>
    post<{ status: string; pharmacy_order_id: string | null }>(
      `/api/v1/pharmacy/hitl/${id}/decide`,
      { decision, clinician_id: CLINICIAN_ID, clinician_note: note || null },
    ),
  auditLogs: (f: { case_id?: string; service_name?: string; status?: string }) =>
    request<AuditLog[]>(`/api/v1/audit-logs${query(f)}`),
  askSop: (question: string) => post<SopAnswer>("/api/v1/chat/sop", { question }),
  demoScenarios: () => request<DemoScenario[]>("/api/v1/demo/scenarios"),
  intake: (payload: unknown) => post<IntakeResult>("/api/v1/intake/connecteam", payload),
  labResult: (report: unknown) =>
    post<{ abnormal_flags: string[]; paused_case_ids: string[] }>("/api/v1/labs/webhook", report),
};
