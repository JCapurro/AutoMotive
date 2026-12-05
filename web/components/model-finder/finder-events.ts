"use client";

import { analyticsEvent } from "@/lib/google-analytics";
import { FINDER_COOKIE, FINDER_COOKIE_MAX_AGE, finderCookieValue } from "@/lib/model-finder";
import { createClient } from "@/lib/supabase/client";
import type { Json } from "@/types/database";

export type FinderEventName = "model_finder_started" | "model_finder_answered" | "model_finder_results" | "model_finder_search_clicked";

/**
 * /elegir's events (log_model_finder_event, signed in or not). Like the home's
 * (components/landing-events.ts), a base without the RPC, the switch off or a
 * cap reached says nothing, and it never breaks the page. GA4 gets the same
 * event, with the visitor's consent.
 */
export function logFinderEvent(name: FinderEventName, props: Record<string, Json> = {}): void {
  analyticsEvent(name, Object.fromEntries(Object.entries(props).map(([k, v]) => [k, Array.isArray(v) ? v.join(",") : v])) as Record<string, string | number | boolean>);
  try {
    void createClient()
      .rpc("log_model_finder_event", { p_name: name, p_props: props })
      .then(() => undefined, () => undefined);
  } catch {
    // No Supabase in this browser: the event is lost, the page works.
  }
}

/** «Buscar este»: the search created from here, on another page, is logged as model_finder_search_created. */
export function rememberFinderPick(make: string, model: string): void {
  document.cookie = `${FINDER_COOKIE}=${finderCookieValue(make, model)}; path=/; max-age=${FINDER_COOKIE_MAX_AGE}; samesite=lax`;
}
