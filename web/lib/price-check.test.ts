import { describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));

import { parsePriceCheckCode, priceCheckCode, priceCheckSignature } from "@/lib/alert-session";
import { landingKind } from "@/lib/acquisition";
import { PRICE_GAP } from "@/lib/copy";
import {
  PRICE_CHECK_COPY,
  PRICE_CHECK_FORBIDDEN,
  priceCheckConfig,
  priceCheckPath,
  priceCheckPrompt,
  priceCheckSummary,
  pricePoints,
  publicPriceGap,
  sinceRestate,
  shareText,
  whatsappHref,
} from "@/lib/price-check";

const SECRET = "price-check-test-secret-0123456789abcdef";
const PREVIOUS = "price-check-old-secret-0123456789abcdef!";

describe("the signed code of a listing's page", () => {
  it("matches the worker, which signs it for the winback_seen_car email", () => {
    // The same vectors are in worker/tests/test_notifications_links.py (PriceCheckPathTest).
    expect(priceCheckSignature(SECRET, 54891)).toBe("CoQ-npbKPKWj");
    expect(priceCheckSignature(SECRET, 42)).toBe("jNMB-bVO_WIt");
  });

  it("is the id and 12 characters of HMAC", () => {
    const code = priceCheckCode(54891, [SECRET]);
    expect(code).toMatch(/^54891-[A-Za-z0-9_-]{12}$/);
    expect(code).toBe(`54891-${priceCheckSignature(SECRET, 54891)}`);
    expect(parsePriceCheckCode(code!, [SECRET])).toBe(54891);
  });

  it("can't be moved to another listing or forged", () => {
    const sig = priceCheckSignature(SECRET, 54891);
    expect(parsePriceCheckCode(`54892-${sig}`, [SECRET])).toBeNull();
    expect(parsePriceCheckCode(`54891-${"A".repeat(12)}`, [SECRET])).toBeNull();
    expect(parsePriceCheckCode("54891", [SECRET])).toBeNull();
    expect(parsePriceCheckCode(`054891-${sig}`, [SECRET])).toBeNull();
    expect(parsePriceCheckCode(`54891-${sig}x`, [SECRET])).toBeNull();
    expect(parsePriceCheckCode(`54891-${sig}`, [])).toBeNull();
  });

  it("differs from an email's signature of the same id", () => {
    expect(priceCheckSignature(SECRET, 42)).not.toBe(priceCheckSignature(PREVIOUS, 42));
    expect(priceCheckSignature(SECRET, 42)).toHaveLength(12);
  });

  it("keeps working with the previous secret while rotating", () => {
    const old = priceCheckCode(7, [PREVIOUS])!;
    expect(parsePriceCheckCode(old, [SECRET, PREVIOUS])).toBe(7);
    expect(priceCheckCode(7, [SECRET, PREVIOUS])).toBe(priceCheckCode(7, [SECRET]));
  });

  it("has no code without a secret or with a bad id", () => {
    expect(priceCheckCode(7, [])).toBeNull();
    expect(priceCheckCode(0, [SECRET])).toBeNull();
    expect(priceCheckCode(1.5, [SECRET])).toBeNull();
  });
});

describe("the switch", () => {
  it("is off unless enabled is true; share needs enabled", () => {
    expect(priceCheckConfig(null)).toEqual({ enabled: false, share: false, maxGapPct: 40, readsPerIpMinute: 20 });
    expect(priceCheckConfig({ enabled: "true", share: true })).toEqual({ enabled: false, share: false, maxGapPct: 40, readsPerIpMinute: 20 });
    expect(priceCheckConfig({ enabled: true })).toEqual({ enabled: true, share: false, maxGapPct: 40, readsPerIpMinute: 20 });
    expect(priceCheckConfig({ enabled: true, share: true, max_gap_pct: 0, reads_per_ip_minute: 0 })).toEqual({ enabled: true, share: true, maxGapPct: 0, readsPerIpMinute: 0 });
    expect(priceCheckConfig({ enabled: true, reads_per_ip_minute: 2.5 }).readsPerIpMinute).toBe(20);
    expect(priceCheckConfig({ enabled: true, max_gap_pct: -3 }).maxGapPct).toBe(40);
  });
});

describe("the search the CTA starts with", () => {
  it("is the comparison's years and the price in dollars", () => {
    expect(priceCheckPrompt({ make: "Volkswagen", model: "Golf", year: 2017, price_usd: 14900 }, { yearTol: 1, partial: false })).toBe(
      "Busco un Volkswagen Golf 2016 a 2018 hasta USD 14.900",
    );
  });

  it("rounds the price to hundreds and leaves out what it doesn't know", () => {
    expect(priceCheckPrompt({ make: "Fiat", model: "Cronos", year: 2020, price_usd: 13_456.5 }, { yearTol: 0, partial: false })).toBe(
      "Busco un Fiat Cronos 2020 hasta USD 13.500",
    );
    expect(priceCheckPrompt({ make: "Fiat", model: "Cronos", year: null, price_usd: null }, { yearTol: 1, partial: false })).toBe("Busco un Fiat Cronos");
  });

  it("never puts a down payment as the top price", () => {
    expect(priceCheckPrompt({ make: "Fiat", model: "Cronos", year: 2020, price_usd: 4800 }, { yearTol: 1, partial: true })).toBe(
      "Busco un Fiat Cronos 2019 a 2021",
    );
  });

  it("is null without make and model", () => {
    expect(priceCheckPrompt({ make: null, model: "Golf", year: 2017, price_usd: 1 }, { yearTol: 1, partial: false })).toBeNull();
  });
});

describe("the sentence", () => {
  const refs = { n: 42, level_used: "trim_transmission", median: 13500, p25: 13000, p75: 14300, median_km: 100000, diff_pct: null };
  const active = { status: "active", price_usd: 14900, price_partial: false, description_facts: null };

  it("says the gap in PRICE_GAP's words", () => {
    expect(priceCheckSummary(active, refs, 5, 40)).toBe("USD 1.400 arriba de lo que suelen pedir por autos parecidos (+10%).");
    expect(priceCheckSummary({ ...active, price_usd: 12900 }, refs, 5, 40)).toBe("USD 600 debajo de lo que suelen pedir por autos parecidos (-4%).");
    expect(priceCheckSummary({ ...active, price_usd: 13550 }, refs, 5, 40)).toBe(PRICE_GAP.inLine);
  });

  it("doesn't compare under minN, a down payment or a gone listing", () => {
    expect(priceCheckSummary(active, { ...refs, n: 4 }, 5, 40)).toBeNull();
    expect(priceCheckSummary({ ...active, price_partial: true }, refs, 5, 40)).toBeNull();
    expect(priceCheckSummary({ ...active, description_facts: { price_check: { published_kind: "down_payment" } } }, refs, 5, 40)).toBeNull();
    expect(priceCheckSummary({ ...active, status: "gone" }, refs, 5, 40)).toBe("Ya no está disponible.");
  });

  it("doesn't state a reference dominated by one repeated listing (Peugeot 208 of 02/12)", () => {
    // comparables(120257) in production: 27 of 59 were one cloned Facebook listing at ARS 9.000.000.
    const cloned = { n: 59, level_used: "trim_transmission", median: 5438.07, p25: 5438.07, p75: 12042.3, median_km: null, diff_pct: -155.54,
                     dealer_median: 12422.73, dealer_n: 11, private_median: 12000, private_n: 7 };
    const peugeot = { status: "active", price_usd: 13897, price_partial: false, description_facts: null };
    expect(publicPriceGap(peugeot, cloned, 5, 40)).toEqual({ gap: null, unreliable: true });
    expect(priceCheckSummary(peugeot, cloned, 5, 40)).toBeNull();
    // The app's priceGap is untouched, and 0 turns the rule off.
    expect(publicPriceGap(peugeot, cloned, 5, 0).gap?.diff).toBe(-155.54);
    // A gap inside the range is still told.
    expect(publicPriceGap(active, refs, 5, 40)).toMatchObject({ unreliable: false, gap: { gap: 1400 } });
    expect(PRICE_CHECK_COPY.unreliable).toBe("Todavía no podemos comparar este precio con autos parecidos.");
  });

  it("never says caro, barato, vale, tasación or precio real", () => {
    const texts = [...Object.values(PRICE_CHECK_COPY), ...Object.values(PRICE_GAP)];
    for (const text of texts) {
      for (const word of PRICE_CHECK_FORBIDDEN) expect(text.toLowerCase()).not.toMatch(new RegExp(`(^|[^\\p{L}])${word}([^\\p{L}]|$)`, "u"));
    }
    expect(PRICE_CHECK_COPY.method).toContain("precios publicados");
  });
});

describe("sharing", () => {
  it("is one line with the page's link", () => {
    const url = `https://eseauto.com.ar${priceCheckPath("54891-abcdefghijkl")}`;
    expect(shareText("Volkswagen Golf 1.6 Trendline 2017", "USD 14.900", url)).toBe(
      "Volkswagen Golf 1.6 Trendline 2017, USD 14.900. Mirá cómo está de precio: https://eseauto.com.ar/precio/54891-abcdefghijkl",
    );
    expect(shareText("Fiat Cronos 2020", null, url)).toBe(`Fiat Cronos 2020. Mirá cómo está de precio: ${url}`);
    expect(whatsappHref("a b?")).toBe("https://wa.me/?text=a%20b%3F");
  });
});

describe("the price history", () => {
  it("collapses repeats and keeps the order", () => {
    const at = (d: number) => `2026-11-${String(d).padStart(2, "0")}T12:00:00Z`;
    expect(
      pricePoints([
        { observed_at: at(1), price: 15900, currency: "USD", price_usd: 15900 },
        { observed_at: at(2), price: 15900, currency: "USD", price_usd: 15900 },
        { observed_at: at(13), price: 14900, currency: "USD", price_usd: 14900 },
      ]),
    ).toEqual([
      { at: at(1), price: 15900, currency: "USD" },
      { at: at(13), price: 14900, currency: "USD" },
    ]);
  });
});

describe("the history since the last restate", () => {
  const at = (d: number) => `2026-12-${String(d).padStart(2, "0")}T12:00:00Z`;
  const snaps = [
    { observed_at: at(1), price: 15_400_000, currency: "ARS", price_usd: 10_000, change_kind: "new" },
    { observed_at: at(5), price: 15_100_000, currency: "ARS", price_usd: 9_800, change_kind: "price" },
    { observed_at: at(26), price: 15_590_000, currency: "ARS", price_usd: 10_120, change_kind: "restate" },
    { observed_at: at(27), price: 15_590_000, currency: "ARS", price_usd: 10_120, change_kind: "images" },
    { observed_at: at(28), price: 15_200_000, currency: "ARS", price_usd: 9_870, change_kind: "price" },
  ];

  it("starts at the last restate: the prices before it were on another basis", () => {
    expect(sinceRestate(snaps).map((s) => s.change_kind)).toEqual(["restate", "images", "price"]);
    expect(pricePoints(snaps)).toEqual([
      { at: at(26), price: 15_590_000, currency: "ARS" },
      { at: at(28), price: 15_200_000, currency: "ARS" },
    ]);
  });

  it("is the whole history without a restate", () => {
    const plain = snaps.slice(0, 2);
    expect(sinceRestate(plain)).toEqual(plain);
    expect(pricePoints(plain)).toHaveLength(2);
  });
});

describe("Entró por", () => {
  it("names the page", () => {
    expect(landingKind("/precio/54891-abcdefghijkl")).toBe("Precio");
  });
});

describe("/admin/config", () => {
  it("validates price_check and names its fields", async () => {
    const { configFieldLabel, PRICE_CHECK_CONFIG_MESSAGE, validateConfigChange } = await import("@/lib/admin-config");
    const current = { enabled: false, share: false };
    expect(validateConfigChange("price_check", { enabled: true, share: false }, current)).toBeNull();
    expect(validateConfigChange("price_check", { enabled: true, share: false, events_per_minute: 60, max_gap_pct: 35 }, current)).toBeNull();
    expect(validateConfigChange("price_check", { enabled: true, share: false, max_gap_pct: -1 }, current)).toBe(PRICE_CHECK_CONFIG_MESSAGE);
    expect(validateConfigChange("price_check", { enabled: true, share: false, events_per_minute_total: 300, reads_per_ip_minute: 20 }, current)).toBeNull();
    expect(validateConfigChange("price_check", { enabled: true, share: false, events_per_minute_total: 2.5 }, current)).toBe(PRICE_CHECK_CONFIG_MESSAGE);
    expect(validateConfigChange("price_check", { enabled: true, share: false, reads_per_ip_minute: -1 }, current)).toBe(PRICE_CHECK_CONFIG_MESSAGE);
    expect(configFieldLabel("price_check", "events_per_minute_total")).toBe("Tope de eventos de la página por minuto, todos los avisos juntos");
    expect(validateConfigChange("price_check", { enabled: "yes", share: false }, current)).toBe(PRICE_CHECK_CONFIG_MESSAGE);
    expect(validateConfigChange("price_check", { enabled: true }, current)).toBe(PRICE_CHECK_CONFIG_MESSAGE);
    expect(configFieldLabel("price_check", "share")).toBe("Botón «Mandar por WhatsApp» en la ficha");
  });
});
