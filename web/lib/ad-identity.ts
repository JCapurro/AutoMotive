import "server-only";

import { cookies, headers } from "next/headers";
import { after } from "next/server";

import { CONSENT_COOKIE } from "@/lib/meta-pixel";
import { createAdminClient } from "@/lib/supabase/admin";
import { TWCLID_COOKIE } from "@/lib/x-pixel";

/**
 * The browser's ad identifiers, kept per user (public.ad_identity) so the
 * events born on the server or in an email (lib/ad-conversions.ts) can be
 * matched by Meta, X and GA4: the last consent, _fbp, _fbc, twclid, GA's
 * client_id, IP and user agent. Remembered when the person acts on the site
 * (lib/events.ts), clicks an alert or a plan email (/r, /m) or signs up.
 * «Rechazar» (ads_consent=denied) wipes what was kept and nothing is sent.
 */
export type AdIdentity = {
  consent: "granted" | "denied";
  fbp?: string;
  fbc?: string;
  twclid?: string;
  gaClientId?: string;
  ip?: string;
  ua?: string;
};

/** The events of lib/events.ts after which the identity is remembered: the ones that reach the ads platforms, and the signup. */
export const IDENTITY_EVENTS: ReadonlySet<string> = new Set([
  "signup_completed",
  "phone_added",
  "search_profile_updated",
  "contact_message_copied",
  // public.ad_reengage_actions() (20270208120000), tracked from the web.
  "listing_detail_viewed",
  "search_results_viewed",
  "listing_outbound_clicked",
  "search_zone_widened",
  "search_created",
  "trial_offer_viewed",
  "risk_checklist_viewed",
  "total_cost_expanded",
  "listing_saved",
  "listing_shared",
  "listing_status_changed",
  "listing_discarded",
  "price_history_expanded",
  "seller_questions_generated",
  "risk_checklist_copied",
  "checkout_started",
  "trial_offer_plan_selected",
  "quota_plan_selected",
  "in_moment_offer_clicked",
]);

/** GA4's client_id from the _ga cookie (GA1.1.<random>.<timestamp>): the last two parts. */
export function gaClientId(cookie: string | undefined): string | undefined {
  const match = /^GA\d+\.\d+\.(\d+\.\d+)$/.exec(cookie?.trim() ?? "");
  return match?.[1];
}

/** From a Server Action or Route Handler (including inside after()). */
export async function readAdIdentity(): Promise<AdIdentity> {
  const [store, h] = await Promise.all([cookies(), headers()]);
  if (store.get(CONSENT_COOKIE)?.value === "denied") return { consent: "denied" };
  const ip = (h.get("x-forwarded-for") ?? "").split(",")[0].trim() || h.get("x-real-ip") || undefined;
  return {
    consent: "granted",
    fbp: store.get("_fbp")?.value || undefined,
    fbc: store.get("_fbc")?.value || undefined,
    twclid: store.get(TWCLID_COOKIE)?.value || undefined,
    gaClientId: gaClientId(store.get("_ga")?.value),
    ip,
    ua: h.get("user-agent")?.slice(0, 512) || undefined,
  };
}

/** Stores it: what this request lacks keeps the stored value (see public.remember_ad_identity). */
export async function storeAdIdentity(userId: string, identity: AdIdentity): Promise<void> {
  const { error } = await createAdminClient().rpc("remember_ad_identity", {
    p_user: userId,
    p_consent: identity.consent,
    p_fbp: identity.fbp ?? null,
    p_fbc: identity.fbc ?? null,
    p_twclid: identity.twclid ?? null,
    p_ga_client_id: identity.gaClientId ?? null,
    p_ip: identity.ip ?? null,
    p_user_agent: identity.ua ?? null,
  });
  if (error) console.error("ad identity not stored:", error.message);
}

/**
 * After the response (never slows the action): reads this request's cookies
 * and headers and stores them for `user`, or for whoever `user()` resolves to
 * (null = nobody: an alert opened by someone else's session). Never throws.
 */
export function rememberAdIdentity(user: string | (() => Promise<string | null>)): void {
  try {
    after(async () => {
      try {
        const userId = typeof user === "string" ? user : await user();
        if (!userId) return;
        await storeAdIdentity(userId, await readAdIdentity());
      } catch (error) {
        console.error("ad identity not stored:", error instanceof Error ? error.message : "unknown");
      }
    });
  } catch {
    // Outside a request (tests, scripts): nothing to remember.
  }
}
