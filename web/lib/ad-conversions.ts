import "server-only";

import { googleAnalyticsId } from "@/lib/google-analytics";
import { capiEnabled, GRAPH, sha256 } from "@/lib/meta-capi";
import { metaPixelId } from "@/lib/meta-pixel";
import { createAdminClient } from "@/lib/supabase/admin";
import { X_CONVERSIONS_ENDPOINT, xCapiEnabled } from "@/lib/x-capi";
import { X_EVENTS, type XConversion, xPixelId } from "@/lib/x-pixel";
import type { Database, Json } from "@/types/database";

/**
 * Server events to the ads platforms (docs/DICCIONARIO_EVENTOS_META_GA.md §6):
 * «Volvió» (Reengaged) and the events born on the server or in an email.
 * A trigger on public.events fills public.ad_conversions_outbox
 * (20270208120000); /api/ads/drain, called by the worker every minute, sends
 * them here: Meta (Conversions API), X (Conversion API), GA4 (Measurement
 * Protocol), each on its own, so one platform failing doesn't resend the others.
 *
 * Each platform is off while its keys are missing: META_CAPI_TOKEN, X_PIXEL_TOKEN
 * plus the event's X_EVENTS id, NEXT_PUBLIC_GA4_ID plus GA4_API_SECRET.
 * Identifiers: the ones the browser left (public.ad_identity) and the
 * hashed user id; email and phone, hashed, only to Meta and only with
 * app_config.ads.send_hashed_contact on. Never logs a token or a body.
 */

export type OutboxRow = Database["public"]["Functions"]["claim_ad_conversions"]["Returns"][number];
export type Platform = "meta" | "x" | "ga";

/** sent, or why not: final ones close the platform; `failed:` is retried. */
export type Outcome = "sent" | "off" | "no_consent" | "no_identifier" | "not_for_platform" | "too_old" | `rejected:${string}` | `failed:${string}`;

/** Each Meta event's name in X (its X_EVENTS key; none = never sent to X) and in GA4. */
export const PLATFORM_NAMES: Record<string, { x?: XConversion; ga: string }> = {
  Reengaged: { x: "reengaged", ga: "reengaged" },
  SearchEdited: { x: "searchEdited", ga: "search_edited" },
  AlertClicked: { x: "alertClicked", ga: "alert_clicked" },
  EmailClicked: { x: "emailClicked", ga: "email_clicked" },
  TrialEnded: { ga: "trial_ended" },
  PhoneAdded: { x: "phoneAdded", ga: "phone_added" },
  Contact: { x: "contact", ga: "contact_seller" },
  SubscriptionCanceled: { ga: "subscription_canceled" },
};

export const MAX_ATTEMPTS = 5;
const DAY = 86_400_000;

function data(row: OutboxRow): Record<string, Json> {
  const value = row.custom_data;
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, Json>) : {};
}

/** Meta's phone format: digits with the country code (profiles.phone is E.164). */
function phoneDigits(phone: string): string {
  return phone.replace(/\D/g, "");
}

/** The Conversions API event, or why it isn't sent. */
export function metaEvent(row: OutboxRow, siteUrl = process.env.SITE_URL ?? ""): Record<string, unknown> | Outcome {
  if (!capiEnabled()) return "off";
  if (row.consent === "denied") return "no_consent";
  if (Date.now() - new Date(row.event_time).getTime() > 6 * DAY) return "too_old";
  // A website event needs the browser; without one it is reported as the server's.
  const source = row.action_source === "website" && !row.user_agent ? "system_generated" : row.action_source;
  const phone = row.phone ? phoneDigits(row.phone) : "";
  return {
    event_name: row.event_name,
    event_time: Math.floor(new Date(row.event_time).getTime() / 1000),
    event_id: row.event_id,
    action_source: source,
    ...(source === "website" ? { event_source_url: `${siteUrl}/app` } : {}),
    user_data: {
      external_id: [sha256(row.user_id)],
      ...(row.email ? { em: [sha256(row.email)] } : {}),
      ...(phone ? { ph: [sha256(phone)] } : {}),
      ...(row.fbp ? { fbp: row.fbp } : {}),
      ...(row.fbc ? { fbc: row.fbc } : {}),
      ...(row.ip ? { client_ip_address: row.ip } : {}),
      ...(row.user_agent ? { client_user_agent: row.user_agent } : {}),
    },
    custom_data: data(row),
  };
}

/** The X conversion, or why it isn't sent. Never the email or the phone. */
export function xConversion(row: OutboxRow): Record<string, unknown> | Outcome {
  const key = PLATFORM_NAMES[row.event_name]?.x;
  if (!key || row.action_source === "system_generated") return "not_for_platform";
  const eventId = X_EVENTS[key];
  if (!eventId || !xCapiEnabled()) return "off";
  if (row.consent === "denied") return "no_consent";
  if (Date.now() - new Date(row.event_time).getTime() > 6 * DAY) return "too_old";
  const identifier = {
    ...(row.twclid ? { twclid: row.twclid } : {}),
    // X only takes the IP together with the user agent.
    ...(row.ip && row.user_agent ? { ip_address: row.ip, user_agent: row.user_agent } : {}),
  };
  if (!Object.keys(identifier).length) return "no_identifier";
  return {
    conversion_time: new Date(row.event_time).toISOString(),
    event_id: eventId,
    conversion_id: row.event_id,
    identifiers: [identifier],
  };
}

/** GA4 params are flat: lists become a comma-separated string. */
function gaParams(row: OutboxRow): Record<string, string | number | boolean> {
  const params: Record<string, string | number | boolean> = {};
  for (const [key, value] of Object.entries(data(row))) {
    if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") params[key] = value;
    else if (Array.isArray(value)) params[key === "content_ids" ? "item_id" : key] = value.join(",");
  }
  return params;
}

/** The Measurement Protocol body, or why it isn't sent. GA4 takes events up to 72 h old. */
export function gaEvent(row: OutboxRow): Record<string, unknown> | Outcome {
  const name = PLATFORM_NAMES[row.event_name]?.ga;
  if (!name) return "not_for_platform";
  if (!googleAnalyticsId || !process.env.GA4_API_SECRET) return "off";
  if (row.consent === "denied") return "no_consent";
  if (!row.ga_client_id) return "no_identifier";
  const time = new Date(row.event_time).getTime();
  if (Date.now() - time > 3 * DAY - 3_600_000) return "too_old";
  return {
    client_id: row.ga_client_id,
    user_id: row.user_id,
    timestamp_micros: time * 1000,
    events: [{ name, params: gaParams(row) }],
  };
}

/** A 4xx (but a timeout or a rate limit) won't pass on retry; the rest may. */
function failure(status: number): Outcome {
  return status >= 400 && status < 500 && status !== 408 && status !== 429 ? `rejected:http_${status}` : `failed:http_${status}`;
}

async function post(url: string, init: { headers: Record<string, string>; body: unknown }): Promise<Outcome> {
  try {
    const response = await fetch(url, {
      method: "POST",
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
      headers: { "Content-Type": "application/json", ...init.headers },
      body: JSON.stringify(init.body),
    });
    return response.ok ? "sent" : failure(response.status);
  } catch {
    return "failed:network";
  }
}

export async function sendMeta(event: Record<string, unknown>): Promise<Outcome> {
  return post(`${GRAPH}/${metaPixelId}/events`, {
    headers: { Authorization: `Bearer ${process.env.META_CAPI_TOKEN}` },
    body: { data: [event], ...(process.env.META_CAPI_TEST_CODE ? { test_event_code: process.env.META_CAPI_TEST_CODE } : {}) },
  });
}

export async function sendX(conversion: Record<string, unknown>): Promise<Outcome> {
  return post(`${X_CONVERSIONS_ENDPOINT}/${xPixelId}`, {
    headers: { "X-Pixel-Token": process.env.X_PIXEL_TOKEN ?? "" },
    body: { conversions: [conversion] },
  });
}

export async function sendGa(body: Record<string, unknown>): Promise<Outcome> {
  const query = new URLSearchParams({ measurement_id: googleAnalyticsId, api_secret: process.env.GA4_API_SECRET ?? "" });
  // The Measurement Protocol answers 2xx even to a malformed event: the debug endpoint is the only check.
  return post(`https://www.google-analytics.com/mp/collect?${query}`, { headers: {}, body });
}

const BUILD = { meta: metaEvent, x: xConversion, ga: gaEvent } as const;
const SEND = { meta: sendMeta, x: sendX, ga: sendGa } as const;
const SENT_AT = { meta: "meta_sent_at", x: "x_sent_at", ga: "ga_sent_at" } as const;

export type RowResult = {
  outcome: Record<string, Outcome | boolean>;
  sentAt: Partial<Record<"meta_sent_at" | "x_sent_at" | "ga_sent_at", string>>;
  done: boolean;
};

/** Sends one row to every platform it hasn't reached yet. Pure of the database: what to record comes back. */
export async function sendRow(row: OutboxRow, now = new Date()): Promise<RowResult> {
  const previous = (row.outcome && typeof row.outcome === "object" && !Array.isArray(row.outcome) ? row.outcome : {}) as Record<string, Outcome | boolean>;
  const outcome: Record<string, Outcome | boolean> = { ...previous };
  const sentAt: RowResult["sentAt"] = {};
  let retry = false;
  await Promise.all(
    (Object.keys(BUILD) as Platform[]).map(async (platform) => {
      if (row[SENT_AT[platform]]) return;
      const prior = previous[platform];
      if (typeof prior === "string" && !prior.startsWith("failed:")) return;
      const built = BUILD[platform](row);
      const result = typeof built === "string" ? built : await SEND[platform](built);
      outcome[platform] = result;
      if (result === "sent") sentAt[SENT_AT[platform]] = now.toISOString();
      else if (result.startsWith("failed:")) retry = true;
    }),
  );
  return { outcome, sentAt, done: !retry || row.attempts >= MAX_ATTEMPTS };
}

/** Minutes until the next try: 2, 4, 8, 16. */
export function backoffMinutes(attempts: number): number {
  return 2 ** Math.max(1, Math.min(attempts, 4));
}

export type DrainSummary = { claimed: number; sent: Record<Platform, number>; retrying: number };

/** Sends what is due, a batch at a time, within `budgetMs`. Never throws for one row. */
export async function drainAdConversions({ batch = 50, budgetMs = 20_000 } = {}): Promise<DrainSummary> {
  const db = createAdminClient();
  const started = Date.now();
  const summary: DrainSummary = { claimed: 0, sent: { meta: 0, x: 0, ga: 0 }, retrying: 0 };
  while (Date.now() - started < budgetMs) {
    const { data: rows, error } = await db.rpc("claim_ad_conversions", { p_limit: batch });
    if (error) throw new Error(`claim_ad_conversions: ${error.message}`);
    if (!rows?.length) break;
    summary.claimed += rows.length;
    for (let i = 0; i < rows.length; i += 5) {
      await Promise.all(
        rows.slice(i, i + 5).map(async (row) => {
          const now = new Date();
          const result = await sendRow(row, now);
          for (const platform of ["meta", "x", "ga"] as const) if (result.sentAt[SENT_AT[platform]]) summary.sent[platform] += 1;
          if (!result.done) summary.retrying += 1;
          const { error: saveError } = await db
            .from("ad_conversions_outbox")
            .update({
              ...result.sentAt,
              outcome: result.outcome as Json,
              ...(result.done
                ? { done_at: now.toISOString() }
                : { next_attempt_at: new Date(now.getTime() + backoffMinutes(row.attempts) * 60_000).toISOString() }),
            })
            .eq("id", row.id);
          // The claim's 5-minute lease retries the row; the platforms dedupe on event_id.
          if (saveError) console.error("ad conversion result not saved:", saveError.message);
        }),
      );
    }
    if (rows.length < batch) break;
  }
  return summary;
}
