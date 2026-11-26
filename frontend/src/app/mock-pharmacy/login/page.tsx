"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { DEMO_PASSWORD, DEMO_USERNAME, clearState, emptyState, saveState } from "../portal-state";
import { Button, Field, Step } from "../ui";

export default function LoginPage() {
  const router = useRouter();
  const [error, setError] = useState("");

  function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    if (form.get("username") !== DEMO_USERNAME || form.get("password") !== DEMO_PASSWORD) {
      setError("Invalid username or password.");
      return;
    }
    clearState();
    saveState({ ...emptyState, loggedIn: true });
    router.push("/mock-pharmacy/lookup");
  }

  return (
    <form onSubmit={onSubmit}>
      <Step n={1} title="Prescriber Login" />
      <Field label="Username" testId="login-username" name="username" type="email" required />
      <Field label="Password" testId="login-password" name="password" type="password" required />
      {error && (
        <p role="alert" data-testid="login-error" className="mb-3 text-red-700">
          {error}
        </p>
      )}
      <Button testId="login-submit" type="submit">
        Sign In
      </Button>
    </form>
  );
}
