"use client";

import { useState } from "react";

import { type SopAnswer, api } from "@/lib/api";

export function SopDrawer() {
  const [open, setOpen] = useState(false);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<SopAnswer | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function ask(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError("");
    try {
      setAnswer(await api.askSop(question));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <>
      <button
        onClick={() => setOpen(true)}
        className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium hover:bg-slate-50"
      >
        SOP Copilot
      </button>
      {open && (
        <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/30" onClick={() => setOpen(false)}>
          <aside
            role="dialog"
            aria-label="SOP Copilot"
            className="flex h-full w-full max-w-md flex-col bg-white shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <header className="flex items-center justify-between border-b px-5 py-4">
              <div>
                <h2 className="font-semibold">SOP Copilot</h2>
                <p className="text-xs text-slate-500">Answers only from clinic SOPs, with citations.</p>
              </div>
              <button onClick={() => setOpen(false)} aria-label="Close" className="text-slate-500 hover:text-slate-900">
                ✕
              </button>
            </header>
            <form onSubmit={ask} className="flex gap-2 border-b px-5 py-4">
              <input
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="e.g. How recent must bloodwork be?"
                aria-label="Question"
                className="flex-1 rounded-md border border-slate-300 px-3 py-1.5 text-sm"
              />
              <button
                disabled={loading || question.trim().length < 3}
                className="rounded-md bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-40"
              >
                {loading ? "Asking…" : "Ask"}
              </button>
            </form>
            <div className="flex-1 overflow-y-auto px-5 py-4 text-sm">
              {error && <p className="text-rose-700">{error}</p>}
              {answer && (
                <>
                  <p className="whitespace-pre-wrap leading-relaxed">{answer.answer}</p>
                  {answer.citations.length > 0 && (
                    <ol className="mt-4 space-y-2">
                      {answer.citations.map((c) => (
                        <li key={c.ref} className="rounded-md bg-slate-50 p-3">
                          <p className="font-medium">
                            <span className="mr-1 font-mono text-slate-500">[{c.ref}]</span>
                            {c.doc_title} § {c.section}
                          </p>
                          <p className="font-mono text-xs text-slate-500">{c.source_file}</p>
                          <p className="mt-1 text-slate-600">{c.excerpt}</p>
                        </li>
                      ))}
                    </ol>
                  )}
                </>
              )}
            </div>
          </aside>
        </div>
      )}
    </>
  );
}
