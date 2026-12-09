import { createHash } from "node:crypto";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
vi.mock("next/headers", () => ({ cookies: vi.fn(), headers: vi.fn() }));
vi.mock("next/server", () => ({ after: vi.fn() }));
vi.mock("@/lib/meta-pixel", () => ({ metaPixelId: "123", CONSENT_COOKIE: "ads_consent", trackingAllowed: () => true }));
vi.mock("@/lib/google-analytics", () => ({ googleAnalyticsId: "G-TEST" }));
vi.mock("@/lib/x-pixel", () => ({
  xPixelId: "rimgs",
  TWCLID_COOKIE: "x_twclid",
  X_EVENTS: { purchase: "", signup: "", firstSearch: "", reengaged: "tw-rimgs-back1", searchEdited: "", alertClicked: "tw-rimgs-alrt1", emailClicked: "", phoneAdded: "", contact: "" },
}));
const rpc = vi.fn();
const update = vi.fn();
vi.mock("@/lib/supabase/admin", () => ({
  createAdminClient: () => ({ rpc, from: () => ({ update: (values: unknown) => ({ eq: (_: string, id: number) => update(values, id) }) }) }),
}));

import type { OutboxRow } from "./ad-conversions";

const fetchMock = vi.fn();
const hash = (v: string) => createHash("sha256").update(v).digest("hex");

const row = (over: Partial<OutboxRow> = {}): OutboxRow => ({
  id: 1, user_id: "u-1", event_name: "Reengaged", event_id: "reengaged:u-1:2026-12-09",
  event_time: new Date().toISOString(), action_source: "website",
  custom_data: { trigger: "listing_detail_viewed", days_since_signup: 9 },
  meta_sent_at: null, x_sent_at: null, ga_sent_at: null, outcome: {}, attempts: 1, consent: "granted",
  fbp: "fb.1.1.2", fbc: null, twclid: "tw-click", ga_client_id: "111.222", ip: "190.0.0.1", user_agent: "UA",
  email: null, phone: null, ...over,
});

beforeEach(() => {
  vi.resetModules();
  vi.stubEnv("META_CAPI_TOKEN", "meta-token");
  vi.stubEnv("X_PIXEL_TOKEN", "x-token");
  vi.stubEnv("GA4_API_SECRET", "ga-secret");
  vi.stubEnv("SITE_URL", "https://eseauto.com.ar");
  vi.stubEnv("META_CAPI_TEST_CODE", "");
  vi.stubGlobal("fetch", fetchMock);
  fetchMock.mockResolvedValue({ ok: true, status: 200 });
  update.mockResolvedValue({ error: null });
});
afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs(); vi.clearAllMocks(); });

const mod = () => import("./ad-conversions");

describe("metaEvent", () => {
  it("carries the event id, the hashed user and the browser it last saw", async () => {
    const { metaEvent } = await mod();
    expect(metaEvent(row())).toEqual({
      event_name: "Reengaged", event_id: "reengaged:u-1:2026-12-09", event_time: expect.any(Number),
      action_source: "website", event_source_url: "https://eseauto.com.ar/app",
      user_data: { external_id: [hash("u-1")], fbp: "fb.1.1.2", client_ip_address: "190.0.0.1", client_user_agent: "UA" },
      custom_data: { trigger: "listing_detail_viewed", days_since_signup: 9 },
    });
  });

  it("hashes email and phone only when the claim returned them (ads.send_hashed_contact)", async () => {
    const { metaEvent } = await mod();
    const event = metaEvent(row({ email: " Juana@Mail.com ", phone: "+5491122334455" })) as { user_data: Record<string, unknown> };
    expect(event.user_data.em).toEqual([hash("juana@mail.com")]);
    expect(event.user_data.ph).toEqual([hash("5491122334455")]);
    expect((metaEvent(row()) as { user_data: Record<string, unknown> }).user_data).not.toHaveProperty("em");
  });

  it("reports a website event without a browser as the server's, and keeps email ones as email", async () => {
    const { metaEvent } = await mod();
    expect(metaEvent(row({ user_agent: null }))).toMatchObject({ action_source: "system_generated" });
    expect(metaEvent(row({ user_agent: null }))).not.toHaveProperty("event_source_url");
    expect(metaEvent(row({ action_source: "email" }))).toMatchObject({ action_source: "email" });
  });

  it("sends nothing without consent, without a token or past 6 days", async () => {
    const { metaEvent } = await mod();
    expect(metaEvent(row({ consent: "denied" }))).toBe("no_consent");
    expect(metaEvent(row({ event_time: new Date(Date.now() - 7 * 86_400_000).toISOString() }))).toBe("too_old");
    vi.stubEnv("META_CAPI_TOKEN", "");
    expect(metaEvent(row())).toBe("off");
  });
});

describe("xConversion", () => {
  it("sends the click and the browser, never contact data", async () => {
    const { xConversion } = await mod();
    expect(xConversion(row({ email: "a@b.c", phone: "+54911" }))).toEqual({
      conversion_time: expect.any(String), event_id: "tw-rimgs-back1", conversion_id: "reengaged:u-1:2026-12-09",
      identifiers: [{ twclid: "tw-click", ip_address: "190.0.0.1", user_agent: "UA" }],
    });
  });

  it("skips server-born events, events without an X id and people it can't match", async () => {
    const { xConversion } = await mod();
    expect(xConversion(row({ event_name: "TrialEnded", action_source: "system_generated" }))).toBe("not_for_platform");
    expect(xConversion(row({ event_name: "SubscriptionCanceled", action_source: "system_generated" }))).toBe("not_for_platform");
    expect(xConversion(row({ event_name: "SearchEdited" }))).toBe("off");
    expect(xConversion(row({ event_name: "AlertClicked", action_source: "email", twclid: null, user_agent: null }))).toBe("no_identifier");
    expect(xConversion(row({ consent: "denied" }))).toBe("no_consent");
  });
});

describe("gaEvent", () => {
  it("sends the stored client_id, the user id and flat params in snake_case", async () => {
    const { gaEvent } = await mod();
    const custom_data = { content_ids: ["55"], content_type: "product", alert_kind: "match", days_since_signup: 3 };
    expect(gaEvent(row({ event_name: "AlertClicked", custom_data }))).toEqual({
      client_id: "111.222", user_id: "u-1", timestamp_micros: expect.any(Number),
      events: [{ name: "alert_clicked", params: { item_id: "55", content_type: "product", alert_kind: "match", days_since_signup: 3 } }],
    });
  });

  it("needs the secret, a client_id and an event under 72 h", async () => {
    const { gaEvent } = await mod();
    expect(gaEvent(row({ ga_client_id: null }))).toBe("no_identifier");
    expect(gaEvent(row({ event_time: new Date(Date.now() - 3 * 86_400_000).toISOString() }))).toBe("too_old");
    expect(gaEvent(row({ event_name: "Unknown" }))).toBe("not_for_platform");
    vi.stubEnv("GA4_API_SECRET", "");
    expect(gaEvent(row())).toBe("off");
  });
});

describe("sendRow", () => {
  it("posts each platform once, with its token and Meta's test code", async () => {
    vi.stubEnv("META_CAPI_TEST_CODE", "TEST123");
    const { sendRow } = await mod();
    const result = await sendRow(row(), new Date("2026-12-09T12:00:00Z"));
    const urls = fetchMock.mock.calls.map((c) => c[0] as string);
    expect(urls).toEqual(expect.arrayContaining([
      "https://graph.facebook.com/v23.0/123/events",
      "https://ads-api.x.com/12/measurement/conversions/rimgs",
      "https://www.google-analytics.com/mp/collect?measurement_id=G-TEST&api_secret=ga-secret",
    ]));
    const meta = fetchMock.mock.calls.find((c) => String(c[0]).includes("graph.facebook"))!;
    expect(meta[1].headers.Authorization).toBe("Bearer meta-token");
    expect(JSON.parse(meta[1].body).test_event_code).toBe("TEST123");
    expect(result).toEqual({
      outcome: { meta: "sent", x: "sent", ga: "sent" },
      sentAt: { meta_sent_at: "2026-12-09T12:00:00.000Z", x_sent_at: "2026-12-09T12:00:00.000Z", ga_sent_at: "2026-12-09T12:00:00.000Z" },
      done: true,
    });
  });

  it("retries only the platform that failed, and gives up after the last attempt", async () => {
    const { sendRow, MAX_ATTEMPTS } = await mod();
    fetchMock.mockImplementation(async (url: string) => (url.includes("graph.facebook") ? { ok: false, status: 503 } : { ok: true, status: 200 }));
    const first = await sendRow(row());
    expect(first.outcome).toMatchObject({ meta: "failed:http_503", x: "sent", ga: "sent" });
    expect(first.done).toBe(false);

    fetchMock.mockClear();
    const again = await sendRow(row({ x_sent_at: "t", ga_sent_at: "t", outcome: first.outcome as never, attempts: MAX_ATTEMPTS }));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(again.done).toBe(true);
  });

  it("doesn't retry what a platform rejected or a final skip", async () => {
    const { sendRow } = await mod();
    fetchMock.mockResolvedValue({ ok: false, status: 400 });
    const result = await sendRow(row({ ga_client_id: null }));
    expect(result.outcome).toMatchObject({ meta: "rejected:http_400", x: "rejected:http_400", ga: "no_identifier" });
    expect(result.done).toBe(true);
  });

  it("sends nothing at all when the person rejected tracking", async () => {
    const { sendRow } = await mod();
    const result = await sendRow(row({ consent: "denied" }));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(result).toMatchObject({ outcome: { meta: "no_consent", x: "no_consent", ga: "no_consent" }, done: true });
  });
});

describe("drainAdConversions", () => {
  it("claims, sends and records each row; a retry gets its backoff", async () => {
    fetchMock.mockImplementation(async (url: string) => (url.includes("x.com") ? { ok: false, status: 500 } : { ok: true, status: 200 }));
    rpc.mockResolvedValueOnce({ data: [row({ attempts: 2 })], error: null });
    const { drainAdConversions } = await mod();
    const summary = await drainAdConversions({ batch: 50 });
    expect(rpc).toHaveBeenCalledWith("claim_ad_conversions", { p_limit: 50 });
    expect(summary).toEqual({ claimed: 1, sent: { meta: 1, x: 0, ga: 1 }, retrying: 1 });
    const [values, id] = update.mock.calls[0];
    expect(id).toBe(1);
    expect(values).toMatchObject({ outcome: { meta: "sent", x: "failed:http_500", ga: "sent" }, meta_sent_at: expect.any(String) });
    expect(values).not.toHaveProperty("done_at");
    expect(new Date(values.next_attempt_at).getTime() - Date.now()).toBeGreaterThan(3 * 60_000);
  });

  it("never logs a token", async () => {
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    fetchMock.mockRejectedValue(new Error("boom meta-token"));
    rpc.mockResolvedValueOnce({ data: [row()], error: null });
    update.mockResolvedValue({ error: { message: "db down" } });
    const { drainAdConversions } = await mod();
    await drainAdConversions();
    expect(JSON.stringify(error.mock.calls)).not.toContain("meta-token");
  });
});
