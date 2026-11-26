"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { type Ingredient, type PortalState, saveState } from "../portal-state";
import { Button, Field, Step } from "../ui";
import { useRequireLogin } from "../useRequireLogin";

export default function CompoundPage() {
  const state = useRequireLogin();
  return state ? <CompoundForm c={state.compound} /> : null;
}

function CompoundForm({ c }: { c: PortalState["compound"] }) {
  const router = useRouter();
  const [ingredients, setIngredients] = useState<Ingredient[]>(c.ingredients);

  function setIngredient(i: number, patch: Partial<Ingredient>) {
    setIngredients((rows) => rows.map((r, idx) => (idx === i ? { ...r, ...patch } : r)));
  }

  function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    saveState({
      compound: {
        formulation: String(f.get("formulation")),
        ingredients,
        dose: String(f.get("dose")),
        doseUnit: String(f.get("doseUnit")),
        quantity: String(f.get("quantity")),
        refills: String(f.get("refills")),
        directions: String(f.get("directions")),
      },
    });
    router.push("/mock-pharmacy/review");
  }

  return (
    <form onSubmit={onSubmit}>
      <Step n={3} title="Compound Formulation" />
      <Field label="Formulation" testId="compound-formulation" name="formulation" defaultValue={c.formulation} required />

      <fieldset className="mb-3 border border-stone-400 p-3">
        <legend className="px-1 font-semibold">Active Ingredients</legend>
        {ingredients.map((row, i) => (
          <div key={i} className="flex gap-2">
            <Field
              label={`Ingredient ${i + 1}`}
              testId={`ingredient-name-${i}`}
              value={row.name}
              onChange={(e) => setIngredient(i, { name: e.target.value })}
              required
            />
            <Field
              label="% of blend"
              testId={`ingredient-percent-${i}`}
              type="number"
              step="0.01"
              min="0"
              max="100"
              value={row.percent}
              onChange={(e) => setIngredient(i, { percent: e.target.value })}
              required
            />
          </div>
        ))}
        <button
          type="button"
          data-testid="add-ingredient"
          className="text-teal-800 underline"
          onClick={() => setIngredients((rows) => [...rows, { name: "", percent: "" }])}
        >
          + Add ingredient
        </button>
      </fieldset>

      <div className="flex gap-2">
        <Field label="Dose" testId="compound-dose" name="dose" type="number" step="0.01" defaultValue={c.dose} required />
        <label className="mb-3 flex flex-col gap-1">
          <span className="font-semibold">Unit</span>
          <select
            name="doseUnit"
            data-testid="compound-dose-unit"
            defaultValue={c.doseUnit}
            className="border border-stone-500 bg-white px-2 py-1"
          >
            <option>mg/day</option>
            <option>mg/week</option>
          </select>
        </label>
      </div>
      <div className="flex gap-2">
        <Field label="Quantity" testId="compound-quantity" name="quantity" type="number" min="1" defaultValue={c.quantity} required />
        <Field label="Refills" testId="compound-refills" name="refills" type="number" min="0" defaultValue={c.refills} required />
      </div>
      <Field label="Directions (Sig)" testId="compound-directions" name="directions" defaultValue={c.directions} required />
      <Button testId="compound-continue" type="submit">
        Review Order
      </Button>
    </form>
  );
}
