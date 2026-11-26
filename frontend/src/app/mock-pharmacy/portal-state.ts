// Mock legacy portal keeps its "server session" in sessionStorage. No backend on purpose.

export const DEMO_USERNAME = "pharmacist@legacyrx.local";
export const DEMO_PASSWORD = "DemoLegacyPass2026!";

export interface Ingredient {
  name: string;
  percent: string;
}

export interface PortalState {
  loggedIn: boolean;
  patient: { firstName: string; lastName: string; dob: string; phone: string };
  compound: {
    formulation: string;
    ingredients: Ingredient[];
    dose: string;
    doseUnit: string;
    quantity: string;
    refills: string;
    directions: string;
  };
}

export const SESSION_KEY = "legacyrx-session";

export const emptyState: PortalState = {
  loggedIn: false,
  patient: { firstName: "", lastName: "", dob: "", phone: "" },
  compound: {
    formulation: "",
    ingredients: [{ name: "", percent: "" }],
    dose: "",
    doseUnit: "mg/day",
    quantity: "",
    refills: "0",
    directions: "",
  },
};

export function loadState(): PortalState {
  const raw = typeof window === "undefined" ? null : sessionStorage.getItem(SESSION_KEY);
  return raw ? (JSON.parse(raw) as PortalState) : emptyState;
}

export function saveState(patch: Partial<PortalState>): void {
  sessionStorage.setItem(SESSION_KEY, JSON.stringify({ ...loadState(), ...patch }));
}

export function clearState(): void {
  sessionStorage.removeItem(SESSION_KEY);
}
