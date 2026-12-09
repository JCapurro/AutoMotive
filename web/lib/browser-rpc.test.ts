import { createRequire } from "node:module";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({ createClient: vi.fn(), rpc: vi.fn(), getSession: vi.fn() }));
vi.mock("@/lib/supabase/client", () => ({ createClient: mocks.createClient }));

/** A load of the client's chunk that fails: the dynamic import rejects, as when createClient throws inside it. */
const chunkFails = () => mocks.createClient.mockImplementationOnce(() => {
  throw new Error("Failed to load chunk");
});

/**
 * lib/supabase/browser-rpc.ts: the public pages' events and session check
 * without the Supabase client in the first download. Without a session the
 * event is the anon POST supabase-js would send; with one, the client does it
 * as before. Never throws, keeps the order, survives a failed chunk.
 */
const ANON = "anon-key";
const URL_ = "http://supabase.test";

async function load({ cookie = "", search = "", hash = "" } = {}) {
  vi.resetModules();
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", URL_);
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_ANON_KEY", ANON);
  vi.stubGlobal("window", { location: { search, hash } });
  vi.stubGlobal("document", { cookie });
  return import("@/lib/supabase/browser-rpc");
}

const fetchMock = vi.fn();
const tick = () => new Promise((resolve) => setTimeout(resolve, 0));

beforeEach(() => {
  vi.clearAllMocks();
  fetchMock.mockResolvedValue(new Response(null, { status: 204 }));
  vi.stubGlobal("fetch", fetchMock);
  mocks.rpc.mockResolvedValue({ data: null, error: null });
  mocks.getSession.mockResolvedValue({ data: { session: null }, error: null });
  mocks.createClient.mockReturnValue({ rpc: mocks.rpc, auth: { getSession: mocks.getSession } });
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("sendEvent without a session", () => {
  it("posts what supabase-js posts with the anon key, at once, in order, without loading the client", async () => {
    const { sendEvent } = await load({ cookie: "hero_bucket=10; ads_consent=granted" });
    sendEvent("log_landing_event", { p_name: "landing_viewed", p_variant: "b" });
    sendEvent("log_landing_event", { p_name: "landing_search_started", p_variant: "b", p_how: "model" });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe(`${URL_}/rest/v1/rpc/log_landing_event`);
    expect(init).toEqual({
      method: "POST",
      headers: {
        "X-Client-Info": "supabase-ssr/0.12.7 createBrowserClient",
        "Content-Profile": "public",
        "Content-Type": "application/json",
        apikey: ANON,
        Authorization: `Bearer ${ANON}`,
      },
      body: JSON.stringify({ p_name: "landing_viewed", p_variant: "b" }),
    });
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({ p_name: "landing_search_started", p_variant: "b", p_how: "model" });
    await tick();
    expect(mocks.createClient).not.toHaveBeenCalled();
  });

  it("names the installed @supabase/ssr version in X-Client-Info, as its createBrowserClient does (update browser-rpc.ts when the package moves)", async () => {
    const installed = (createRequire(import.meta.url)("@supabase/ssr/package.json") as { version: string }).version;
    const { sendEvent } = await load();
    sendEvent("log_landing_event", { p_name: "landing_viewed" });
    expect(fetchMock.mock.calls[0][1].headers["X-Client-Info"]).toBe(`supabase-ssr/${installed} createBrowserClient`);
  });

  it("a failed request or a missing fetch never throws nor leaves an unhandled rejection", async () => {
    const unhandled = vi.fn();
    process.on("unhandledRejection", unhandled);
    try {
      const { sendEvent } = await load();
      fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
      expect(() => sendEvent("log_guide_event", { p_name: "guide_viewed", p_slug_make: "a", p_slug_model: "b" })).not.toThrow();
      vi.stubGlobal("fetch", undefined);
      expect(() => sendEvent("log_guide_event", { p_name: "guide_viewed", p_slug_make: "a", p_slug_model: "b" })).not.toThrow();
      await new Promise((resolve) => setTimeout(resolve, 10));
      expect(unhandled).not.toHaveBeenCalled();
    } finally {
      process.off("unhandledRejection", unhandled);
    }
  });

  it("without the Supabase settings nothing is sent (as createClient threw before)", async () => {
    vi.resetModules();
    vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", "");
    vi.stubEnv("NEXT_PUBLIC_SUPABASE_ANON_KEY", "");
    vi.stubGlobal("window", { location: { search: "", hash: "" } });
    vi.stubGlobal("document", { cookie: "" });
    const { sendEvent } = await import("@/lib/supabase/browser-rpc");
    expect(() => sendEvent("log_price_check_event", { p_name: "price_check_viewed", p_listing_id: 1 })).not.toThrow();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("sendEvent with a possible session", () => {
  it.each([
    { cookie: "sb-abc-auth-token=base64-e30" },
    { cookie: "a=1; sb-abc-auth-token.0=base64-e30" },
    { cookie: "sb-abc-auth-token-code-verifier=x" },
    { search: "?code=123" },
    { hash: "#access_token=x&refresh_token=y" },
    { search: "?error=access_denied&error_description=x" },
  ])("goes through the client: %o", async (where) => {
    const { sendEvent } = await load(where);
    sendEvent("log_model_finder_event", { p_name: "model_finder_started", p_props: {} });
    expect(fetchMock).not.toHaveBeenCalled();
    await vi.waitFor(() => expect(mocks.rpc).toHaveBeenCalledWith("log_model_finder_event", { p_name: "model_finder_started", p_props: {} }));
    expect(mocks.createClient).toHaveBeenCalledTimes(1);
  });

  it("keeps the order of the calls made while the client loads, with one client", async () => {
    const { sendEvent } = await load({ cookie: "sb-abc-auth-token=base64-e30" });
    sendEvent("log_guide_event", { p_name: "guide_viewed", p_slug_make: "a", p_slug_model: "b" });
    sendEvent("log_guide_event", { p_name: "guide_prices_cta_clicked", p_slug_make: "a", p_slug_model: "b" });
    sendEvent("log_guide_event", { p_name: "guide_cta_clicked", p_slug_make: "a", p_slug_model: "b" });
    await vi.waitFor(() => expect(mocks.rpc).toHaveBeenCalledTimes(3));
    expect(mocks.rpc.mock.calls.map((c) => c[1].p_name)).toEqual(["guide_viewed", "guide_prices_cta_clicked", "guide_cta_clicked"]);
    expect(mocks.createClient).toHaveBeenCalledTimes(1);
  });

  it("a chunk that fails to load loses that event quietly and is tried again by the next call", async () => {
    const unhandled = vi.fn();
    process.on("unhandledRejection", unhandled);
    try {
      chunkFails();
      const { sendEvent } = await load({ cookie: "sb-abc-auth-token=base64-e30" });
      expect(() => sendEvent("log_landing_event", { p_name: "landing_viewed", p_variant: "a" })).not.toThrow();
      await new Promise((resolve) => setTimeout(resolve, 10));
      expect(mocks.rpc).not.toHaveBeenCalled();
      sendEvent("log_landing_event", { p_name: "landing_dialog_opened", p_variant: "a" });
      await vi.waitFor(() => expect(mocks.rpc).toHaveBeenCalledWith("log_landing_event", { p_name: "landing_dialog_opened", p_variant: "a" }));
      expect(fetchMock).not.toHaveBeenCalled();
      expect(unhandled).not.toHaveBeenCalled();
    } finally {
      process.off("unhandledRejection", unhandled);
    }
  });

  it("a client that throws (no settings) or an rpc that rejects never throws", async () => {
    const unhandled = vi.fn();
    process.on("unhandledRejection", unhandled);
    try {
      mocks.createClient.mockImplementation(() => {
        throw new Error("Missing NEXT_PUBLIC_SUPABASE_URL");
      });
      const first = await load({ cookie: "sb-abc-auth-token=base64-e30" });
      expect(() => first.sendEvent("log_guide_event", { p_name: "guide_viewed", p_slug_make: "a", p_slug_model: "b" })).not.toThrow();
      mocks.createClient.mockReturnValue({ rpc: mocks.rpc, auth: { getSession: mocks.getSession } });
      mocks.rpc.mockReturnValue(Promise.reject(new Error("Could not find the function")));
      const second = await load({ cookie: "sb-abc-auth-token=base64-e30" });
      second.sendEvent("log_guide_event", { p_name: "guide_viewed", p_slug_make: "a", p_slug_model: "b" });
      await new Promise((resolve) => setTimeout(resolve, 10));
      expect(unhandled).not.toHaveBeenCalled();
    } finally {
      process.off("unhandledRejection", unhandled);
    }
  });
});

describe("hasSession", () => {
  it("is false at once without session state, without loading the client", async () => {
    const { hasSession } = await load({ cookie: "hero_bucket=3" });
    await expect(hasSession()).resolves.toBe(false);
    expect(mocks.createClient).not.toHaveBeenCalled();
  });

  it("asks the client's getSession when there may be one", async () => {
    mocks.getSession.mockResolvedValueOnce({ data: { session: { access_token: "t" } }, error: null });
    const { hasSession } = await load({ cookie: "sb-abc-auth-token=base64-e30" });
    await expect(hasSession()).resolves.toBe(true);
    mocks.getSession.mockResolvedValueOnce({ data: { session: null }, error: null });
    await expect(hasSession()).resolves.toBe(false);
  });

  it("retries a failed chunk once, then rejects (the form reads that as a visitor)", async () => {
    mocks.getSession.mockResolvedValue({ data: { session: { access_token: "t" } }, error: null });
    chunkFails();
    const once = await load({ cookie: "sb-abc-auth-token=base64-e30" });
    await expect(once.hasSession()).resolves.toBe(true);
    chunkFails();
    chunkFails();
    const twice = await load({ cookie: "sb-abc-auth-token=base64-e30" });
    await expect(twice.hasSession()).rejects.toThrow();
  });

  it("warmBrowserClient loads the client only when there may be a session", async () => {
    const visitor = await load();
    visitor.warmBrowserClient();
    await tick();
    expect(mocks.createClient).not.toHaveBeenCalled();
    const member = await load({ cookie: "sb-abc-auth-token=base64-e30" });
    member.warmBrowserClient();
    await vi.waitFor(() => expect(mocks.createClient).toHaveBeenCalledTimes(1));
  });
});
