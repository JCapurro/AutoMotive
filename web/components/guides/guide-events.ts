"use client";

import { analyticsEvent } from "@/lib/google-analytics";
import { GUIDE_COOKIE, GUIDE_COOKIE_MAX_AGE, guideCookieValue } from "@/lib/guide-origin";
import { trackingAllowed } from "@/lib/meta-pixel";
import { sendEvent } from "@/lib/supabase/browser-rpc";

/** guide_viewed counts every load, robots included; guide_read, the loads where someone moved, touched or typed. */
export type GuideEventName =
  | "guide_viewed" | "guide_read" | "guide_search_started" | "guide_cta_clicked" | "guide_questions_copied" | "guide_prices_cta_clicked";

/**
 * PAR-04: the guide pages are static, so their events leave from the browser
 * (log_guide_event, signed in or not; a base without the RPC or a cap reached
 * says nothing). Never breaks the page. Sent without the Supabase client
 * unless this browser may have a session (lib/supabase/browser-rpc.ts).
 */
export function logGuideEvent(name: GuideEventName, slugMake: string, slugModel: string): void {
  sendEvent("log_guide_event", { p_name: name, p_slug_make: slugMake, p_slug_model: slugModel });
}

/** «Crear mi búsqueda»: the search saved from here, on another page, is logged as guide_search_created (app/app/searches/actions.ts). */
export function rememberGuide(slugMake: string, slugModel: string): void {
  if (!trackingAllowed(document.cookie)) return;
  document.cookie = `${GUIDE_COOKIE}=${guideCookieValue(slugMake, slugModel)}; path=/; max-age=${GUIDE_COOKIE_MAX_AGE}; samesite=lax`;
}

/** What only a person does to a page: a robot loads it and may scroll it by script, which fires none of these. */
const HUMAN_SIGNS = ["pointerdown", "pointermove", "touchstart", "wheel", "keydown"] as const;

/** Calls `onSign` once, at the first sign of a person on the page. Returns how to stop waiting. */
export function onHumanSign(onSign: () => void): () => void {
  const options = { capture: true, passive: true } as const;
  const stop = () => HUMAN_SIGNS.forEach((name) => window.removeEventListener(name, listener, options));
  const listener = (event: Event) => {
    if (!event.isTrusted) return;
    stop();
    onSign();
  };
  HUMAN_SIGNS.forEach((name) => window.addEventListener(name, listener, options));
  return stop;
}

/** GA4 view_item of a guide (with the visitor's consent, like every analyticsEvent). */
export function guideViewItem(slugMake: string, slugModel: string, name: string): void {
  analyticsEvent("view_item", {
    items: [{ item_id: `guide:${slugMake}/${slugModel}`, item_name: name, item_category: "guide" }],
  });
}
