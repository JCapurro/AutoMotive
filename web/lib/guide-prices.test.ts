import { describe, expect, it } from "vitest";

import { guideBudgets, guideKm, guidePrice, guidePriceRange, guidePricesDate, guidePricesEnabled, parseGuidePriceTable } from "@/lib/guide-prices";
import { forbiddenTermsIn } from "@/lib/copy";
import { GUIDE_PRICES_COPY, hasMoney } from "@/lib/guides";
import { HERO_BUDGETS } from "@/lib/landing-hero";

/** «Precios publicados» in the guides (20270127120000_guide_prices). */
const year = (y: number, extra: Record<string, unknown> = {}) => ({ year: y, n: 10, median: 10574, p25: 9927, p75: 11480, median_km: 78000, ...extra });

describe("guidePricesEnabled", () => {
  it("is on only with enabled exactly true", () => {
    expect(guidePricesEnabled({ enabled: true, min_n: 8, min_years: 2 })).toBe(true);
    for (const value of [null, undefined, {}, { enabled: "true" }, { enabled: 1 }, { enabled: false }, [true], "true", true]) {
      expect(guidePricesEnabled(value)).toBe(false);
    }
  });
});

describe("parseGuidePriceTable", () => {
  it("reads the RPC's json, newest year first", () => {
    const table = parseGuidePriceTable({ as_of: "2026-12-02", n: 20, years: [year(2019), year(2020, { median_km: null })] });
    expect(table).toEqual({
      asOf: "2026-12-02",
      n: 20,
      years: [
        { year: 2020, n: 10, median: 10574, p25: 9927, p75: 11480, medianKm: null },
        { year: 2019, n: 10, median: 10574, p25: 9927, p75: 11480, medianKm: 78000 },
      ],
    });
  });
  it("gives null for anything malformed", () => {
    const ok = { as_of: "2026-12-02", n: 20, years: [year(2019), year(2020)] };
    for (const value of [
      null, undefined, "x", [], 1,
      { ...ok, as_of: "02/12/2026" }, { ...ok, as_of: null }, { ...ok, n: 0 }, { ...ok, n: "20" }, { ...ok, years: [] }, { ...ok, years: "x" },
      { ...ok, years: [year(2019), year(2019)] },
      { ...ok, years: [year(2019, { year: "2019" })] }, { ...ok, years: [year(2019, { year: 2019.5 })] },
      { ...ok, years: [year(2019, { n: 0 })] }, { ...ok, years: [year(2019, { median: null })] },
      { ...ok, years: [year(2019, { p25: 0 })] }, { ...ok, years: [year(2019, { p25: 12000 })] },
      { ...ok, years: [year(2019, { median_km: -1 })] }, { ...ok, years: [year(2019, { median_km: "78000" })] },
      { ...ok, years: [null] },
    ]) {
      expect(parseGuidePriceTable(value)).toBeNull();
    }
  });
});

describe("guideBudgets (the ceilings the guide's search offers)", () => {
  const table = (low: number, high: number) => ({
    asOf: "2027-01-01", n: 20,
    years: [{ year: 2019, n: 10, median: high, p25: high - 500, p75: high, medianKm: null }, { year: 2012, n: 10, median: low, p25: low, p75: low + 500, medianKm: null }],
  });

  it("are round figures of this model's own prices, five at most, the dearest one covered", () => {
    expect(guideBudgets(table(2632, 5493))).toEqual([3000, 4000, 5000, 6000]); // Corsa
    expect(guideBudgets(table(5263, 12025))).toEqual([6000, 8000, 9000, 12000, 14000]); // Fiesta
    expect(guideBudgets(table(25066, 41390))).toEqual([30000, 35000, 40000, 50000]); // Maverick
    for (const [low, high] of [[2310, 7719], [11994, 27750], [3000, 100000]]) {
      const budgets = guideBudgets(table(low, high));
      expect(budgets.length).toBeLessThanOrEqual(5);
      expect(new Set(budgets).size).toBe(budgets.length);
      expect(budgets[0]).toBeGreaterThan(low);
      expect(budgets.at(-1)).toBeGreaterThanOrEqual(high);
    }
  });

  it("are the home's without a table, or with one too narrow to choose from", () => {
    expect(guideBudgets(null)).toBe(HERO_BUDGETS);
    expect(guideBudgets(table(15000, 15500))).toBe(HERO_BUDGETS);
    expect(guideBudgets(table(90000, 300000))).toBe(HERO_BUDGETS);
  });
});

describe("formatting", () => {
  it("rounds prices to the nearest USD 100", () => {
    expect(guidePrice(12085)).toBe("USD 12.100");
    expect(guidePrice(10549.9)).toBe("USD 10.500");
    expect(guidePriceRange(11480, 13293)).toBe("11.500 y 13.300");
  });
  it("rounds km to the nearest 1.000, with «0 km» under 1.000", () => {
    expect(guideKm(66400)).toBe("66.000 km");
    expect(guideKm(12600)).toBe("13.000 km");
    expect(guideKm(999)).toBe("0 km");
    expect(guideKm(0)).toBe("0 km");
    expect(guideKm(null)).toBe("—");
  });
  it("reads as_of as an Argentine date, without the year", () => {
    expect(guidePricesDate("2026-12-02")).toBe("2 de diciembre");
    expect(guidePricesDate("2027-01-01")).toBe("1 de enero");
  });
});

describe("GUIDE_PRICES_COPY", () => {
  it("speaks of published prices, never of value or sale", () => {
    const all = Object.values(GUIDE_PRICES_COPY).join(" ");
    for (const word of [/\bvale\b/i, /tasaci/i, /precio real/i, /precio de mercado/i, /\bcaro\b/i, /\bbarato\b/i, /vendedor/i]) {
      expect(all).not.toMatch(word);
    }
    expect(forbiddenTermsIn(all)).toEqual([]);
    expect(hasMoney(all)).toBe(false);
  });
});
