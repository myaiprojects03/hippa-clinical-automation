import { Suspense } from "react";

import CaseView from "./CaseView";

export default function CasePage() {
  return (
    <Suspense fallback={<p className="text-sm text-slate-500">Loading…</p>}>
      <CaseView />
    </Suspense>
  );
}
