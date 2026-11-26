"use client";

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useSyncExternalStore } from "react";

import { type PortalState, SESSION_KEY } from "./portal-state";

const noopSubscribe = () => () => {};

/** Portal state once on the client (null during SSR); bounces to login if not signed in. */
export function useRequireLogin(): PortalState | null {
  const router = useRouter();
  const raw = useSyncExternalStore(
    noopSubscribe,
    () => sessionStorage.getItem(SESSION_KEY) ?? "",
    () => null,
  );
  const state = useMemo(() => (raw ? (JSON.parse(raw) as PortalState) : null), [raw]);
  const loggedIn = state?.loggedIn ?? false;

  useEffect(() => {
    if (raw !== null && !loggedIn) router.replace("/mock-pharmacy/login");
  }, [raw, loggedIn, router]);

  return loggedIn ? state : null;
}
