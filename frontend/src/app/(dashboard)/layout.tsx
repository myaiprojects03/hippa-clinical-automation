import Link from "next/link";

import { SopDrawer } from "@/components/SopDrawer";

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl items-center gap-6 px-6 py-3">
          <span className="font-semibold">Clinical Workflow Orchestrator</span>
          <nav className="flex gap-4 text-sm text-slate-600">
            <Link href="/" className="hover:text-slate-900">
              Case Queue
            </Link>
            <Link href="/audit" className="hover:text-slate-900">
              Audit Log
            </Link>
            <Link href="/demo" className="hover:text-slate-900">
              Send Test Data
            </Link>
          </nav>
          <div className="ml-auto">
            <SopDrawer />
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-6 py-6">{children}</main>
    </div>
  );
}
