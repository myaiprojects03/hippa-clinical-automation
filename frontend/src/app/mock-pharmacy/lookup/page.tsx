"use client";

import { useRouter } from "next/navigation";

import { saveState } from "../portal-state";
import { Button, Field, Step } from "../ui";
import { useRequireLogin } from "../useRequireLogin";

export default function LookupPage() {
  const router = useRouter();
  const state = useRequireLogin();
  if (!state) return null;
  const p = state.patient;

  function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    saveState({
      patient: {
        firstName: String(f.get("firstName")),
        lastName: String(f.get("lastName")),
        dob: String(f.get("dob")),
        phone: String(f.get("phone")),
      },
    });
    router.push("/mock-pharmacy/compound");
  }

  return (
    <form onSubmit={onSubmit}>
      <Step n={2} title="Patient Lookup" />
      <Field label="First Name" testId="patient-first-name" name="firstName" defaultValue={p.firstName} required />
      <Field label="Last Name" testId="patient-last-name" name="lastName" defaultValue={p.lastName} required />
      <Field label="Date of Birth" testId="patient-dob" name="dob" type="date" defaultValue={p.dob} required />
      <Field label="Phone" testId="patient-phone" name="phone" type="tel" defaultValue={p.phone} />
      <Button testId="lookup-continue" type="submit">
        Continue
      </Button>
    </form>
  );
}
