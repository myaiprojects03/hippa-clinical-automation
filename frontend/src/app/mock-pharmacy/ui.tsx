"use client";

import type { InputHTMLAttributes } from "react";

interface FieldProps extends InputHTMLAttributes<HTMLInputElement> {
  label: string;
  testId: string;
}

export function Field({ label, testId, id, ...rest }: FieldProps) {
  const inputId = id ?? testId;
  return (
    <label htmlFor={inputId} className="mb-3 flex flex-col gap-1">
      <span className="font-semibold">{label}</span>
      <input
        id={inputId}
        data-testid={testId}
        className="border border-stone-500 bg-white px-2 py-1"
        {...rest}
      />
    </label>
  );
}

export function Button(props: React.ButtonHTMLAttributes<HTMLButtonElement> & { testId: string }) {
  const { testId, className, ...rest } = props;
  return (
    <button
      data-testid={testId}
      className={`border border-teal-900 bg-teal-700 px-4 py-1 text-white hover:bg-teal-800 disabled:opacity-50 ${className ?? ""}`}
      {...rest}
    />
  );
}

export function Step({ n, title }: { n: number; title: string }) {
  return (
    <h1 className="mb-4 border-b border-stone-400 pb-2 text-base font-bold">
      Step {n} of 4 — {title}
    </h1>
  );
}
