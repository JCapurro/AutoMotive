import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({ sendEvent: vi.fn() }));
vi.mock("@/lib/supabase/browser-rpc", () => ({ sendEvent: mocks.sendEvent }));

/**
 * The public pages' event helpers send the same RPC and arguments as when they
 * called the Supabase client themselves (lib/supabase/browser-rpc.ts sends them).
 */
beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal("window", {});
  vi.stubGlobal("document", { cookie: "" });
});

describe("public events", () => {
  it("logLandingEvent: log_landing_event, with p_how only when given", async () => {
    const { logLandingEvent } = await import("@/components/landing-events");
    logLandingEvent("landing_viewed", "b");
    logLandingEvent("landing_search_started", "b", "model");
    expect(mocks.sendEvent.mock.calls).toEqual([
      ["log_landing_event", { p_name: "landing_viewed", p_variant: "b" }],
      ["log_landing_event", { p_name: "landing_search_started", p_variant: "b", p_how: "model" }],
    ]);
  });

  it("logGuideEvent, logFinderEvent and logPriceCheckEvent", async () => {
    const { logGuideEvent } = await import("@/components/guides/guide-events");
    const { logFinderEvent } = await import("@/components/model-finder/finder-events");
    const { logPriceCheckEvent } = await import("@/components/price-check/price-check-events");
    logGuideEvent("guide_cta_clicked", "toyota", "corolla");
    logFinderEvent("model_finder_started");
    logFinderEvent("model_finder_answered", { step: "priorities", value: ["valor", "consumo"] });
    logPriceCheckEvent("price_check_outbound_clicked", 42);
    expect(mocks.sendEvent.mock.calls).toEqual([
      ["log_guide_event", { p_name: "guide_cta_clicked", p_slug_make: "toyota", p_slug_model: "corolla" }],
      ["log_model_finder_event", { p_name: "model_finder_started", p_props: {} }],
      ["log_model_finder_event", { p_name: "model_finder_answered", p_props: { step: "priorities", value: ["valor", "consumo"] } }],
      ["log_price_check_event", { p_name: "price_check_outbound_clicked", p_listing_id: 42 }],
    ]);
  });
});
