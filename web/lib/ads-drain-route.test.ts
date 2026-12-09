import { afterEach, expect, it, vi } from "vitest";

const drain = vi.fn();
vi.mock("@/lib/ad-conversions", () => ({ drainAdConversions: (...args: unknown[]) => drain(...args) }));

const SECRET = "d".repeat(32);
const call = async (authorization?: string) => {
  const { POST } = await import("@/app/api/ads/drain/route");
  return POST(new Request("https://eseauto.com.ar/api/ads/drain", { method: "POST", headers: authorization ? { authorization } : {} }));
};

afterEach(() => { vi.unstubAllEnvs(); vi.clearAllMocks(); });

it("doesn't exist without a long enough secret", async () => {
  vi.stubEnv("ADS_DRAIN_SECRET", "short");
  expect((await call(`Bearer short`)).status).toBe(404);
  expect(drain).not.toHaveBeenCalled();
});

it("refuses a wrong secret", async () => {
  vi.stubEnv("ADS_DRAIN_SECRET", SECRET);
  expect((await call()).status).toBe(401);
  expect((await call(`Bearer ${"x".repeat(32)}`)).status).toBe(401);
  expect(drain).not.toHaveBeenCalled();
});

it("drains with the right secret and answers the counts", async () => {
  vi.stubEnv("ADS_DRAIN_SECRET", SECRET);
  drain.mockResolvedValue({ claimed: 1, sent: { meta: 1, x: 0, ga: 0 }, retrying: 0 });
  const response = await call(`Bearer ${SECRET}`);
  expect(response.status).toBe(200);
  expect(await response.json()).toEqual({ claimed: 1, sent: { meta: 1, x: 0, ga: 0 }, retrying: 0 });
});

it("answers 503 when the queue can't be read", async () => {
  vi.stubEnv("ADS_DRAIN_SECRET", SECRET);
  vi.spyOn(console, "error").mockImplementation(() => {});
  drain.mockRejectedValue(new Error("claim_ad_conversions: down"));
  expect((await call(`Bearer ${SECRET}`)).status).toBe(503);
});
