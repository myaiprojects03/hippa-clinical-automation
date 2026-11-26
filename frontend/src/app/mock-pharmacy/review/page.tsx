"use client";

import { useState } from "react";

import { Button, Step } from "../ui";
import { useRequireLogin } from "../useRequireLogin";

function Row({ label, testId, value }: { label: string; testId: string; value: string }) {
  return (
    <tr className="border-b border-stone-300">
      <th className="w-48 py-1 pr-4 text-left font-semibold">{label}</th>
      <td data-testid={testId}>{value}</td>
    </tr>
  );
}

export default function ReviewPage() {
  const state = useRequireLogin();
  const [orderId, setOrderId] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  if (orderId) {
    return (
      <div>
        <Step n={4} title="Order Submitted" />
        <p>
          Confirmation #: <strong data-testid="order-confirmation-id">{orderId}</strong>
        </p>
      </div>
    );
  }
  if (!state) return null;
  const { patient: p, compound: c } = state;

  async function submit() {
    setSubmitting(true);
    await new Promise((r) => setTimeout(r, 400)); // legacy portals are slow
    setOrderId(`LRX-${crypto.randomUUID().slice(0, 8).toUpperCase()}`);
  }

  return (
    <div>
      <Step n={4} title="Review & Submit" />
      <table className="mb-4 w-full">
        <tbody>
          <Row label="Patient" testId="review-patient-name" value={`${p.lastName}, ${p.firstName}`} />
          <Row label="DOB" testId="review-patient-dob" value={p.dob} />
          <Row label="Formulation" testId="review-formulation" value={c.formulation} />
          {c.ingredients.map((ing, i) => (
            <Row
              key={i}
              label={`Ingredient ${i + 1}`}
              testId={`review-ingredient-${i}`}
              value={`${ing.name} ${ing.percent}%`}
            />
          ))}
          <Row label="Dose" testId="review-dose" value={`${c.dose} ${c.doseUnit}`} />
          <Row label="Quantity" testId="review-quantity" value={c.quantity} />
          <Row label="Refills" testId="review-refills" value={c.refills} />
          <Row label="Directions" testId="review-directions" value={c.directions} />
        </tbody>
      </table>
      <Button testId="submit-order" onClick={submit} disabled={submitting}>
        {submitting ? "Submitting…" : "Submit Order"}
      </Button>
    </div>
  );
}
