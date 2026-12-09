import { afterEach, beforeEach, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
const cookieJar = new Map<string, string>();
const headerJar = new Map<string, string>();
vi.mock("next/headers", () => ({
  cookies: async () => ({ get: (k: string) => (cookieJar.has(k) ? { value: cookieJar.get(k) } : undefined) }),
  headers: async () => ({ get: (k: string) => headerJar.get(k) ?? null }),
}));
const pending: (() => Promise<void>)[] = [];
vi.mock("next/server", () => ({ after: (fn: () => Promise<void>) => pending.push(fn) }));
const rpc = vi.fn();
vi.mock("@/lib/supabase/admin", () => ({ createAdminClient: () => ({ rpc }) }));

import { gaClientId, IDENTITY_EVENTS, readAdIdentity, rememberAdIdentity } from "./ad-identity";

beforeEach(() => {
  rpc.mockResolvedValue({ error: null });
  cookieJar.clear();
  headerJar.clear();
  pending.length = 0;
});
afterEach(() => vi.clearAllMocks());

const flush = async () => { for (const fn of pending.splice(0)) await fn(); };

it("reads GA's client_id from the _ga cookie", () => {
  expect(gaClientId("GA1.1.123456789.1700000000")).toBe("123456789.1700000000");
  expect(gaClientId("GA1.2.5.6")).toBe("5.6");
  expect(gaClientId("garbage")).toBeUndefined();
  expect(gaClientId(undefined)).toBeUndefined();
});

it("reads every identifier of the browser", async () => {
  cookieJar.set("_fbp", "fb.1.1.2").set("_fbc", "fb.1.1.click").set("x_twclid", "tw").set("_ga", "GA1.1.11.22");
  headerJar.set("x-forwarded-for", "190.0.0.1, 10.0.0.1").set("user-agent", "UA");
  expect(await readAdIdentity()).toEqual({ consent: "granted", fbp: "fb.1.1.2", fbc: "fb.1.1.click", twclid: "tw", gaClientId: "11.22", ip: "190.0.0.1", ua: "UA" });
});

it("keeps nothing but the refusal after «Rechazar»", async () => {
  cookieJar.set("ads_consent", "denied").set("_fbp", "fb.1.1.2");
  expect(await readAdIdentity()).toEqual({ consent: "denied" });
});

it("stores after the response, for the user or whoever the resolver names", async () => {
  headerJar.set("user-agent", "UA");
  rememberAdIdentity("u-1");
  rememberAdIdentity(async () => null);
  expect(rpc).not.toHaveBeenCalled();
  await flush();
  expect(rpc).toHaveBeenCalledTimes(1);
  expect(rpc).toHaveBeenCalledWith("remember_ad_identity", {
    p_user: "u-1", p_consent: "granted", p_fbp: null, p_fbc: null, p_twclid: null, p_ga_client_id: null, p_ip: null, p_user_agent: "UA",
  });
});

it("never throws when storing fails", async () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  rpc.mockRejectedValue(new Error("down"));
  rememberAdIdentity("u-1");
  await expect(flush()).resolves.toBeUndefined();
});

it("remembers on the signup and the actions that reach the ads platforms, never on system events", () => {
  for (const name of ["signup_completed", "listing_detail_viewed", "search_profile_updated", "phone_added", "contact_message_copied"]) {
    expect(IDENTITY_EVENTS.has(name)).toBe(true);
  }
  for (const name of ["alert_sent", "lifecycle_email_sent", "trial_ended", "search_paused_by_plan"]) {
    expect(IDENTITY_EVENTS.has(name)).toBe(false);
  }
});
