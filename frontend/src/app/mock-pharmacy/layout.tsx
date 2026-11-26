import type { Metadata } from "next";

export const metadata: Metadata = { title: "LegacyRx Compounding Portal" };

export default function MockPharmacyLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="min-h-screen bg-stone-200 font-mono text-sm text-stone-900">
      <header className="border-b-4 border-teal-800 bg-teal-700 px-6 py-3 text-white">
        <span className="font-bold">LegacyRx</span> Compounding Order Entry · v3.2 (2011)
      </header>
      <main className="mx-auto mt-8 max-w-2xl border border-stone-400 bg-stone-50 p-6 shadow">
        {children}
      </main>
    </div>
  );
}
