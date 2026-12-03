import { describe, expect, it } from "vitest";

import { guideKm, guidePrice, guidePriceRange, guidePricesDate, guidePricesEnabled, parseGuidePriceTable } from "@/lib/guide-prices";
import { forbiddenTermsIn } from "@/lib/copy";
import { GUIDE_PRICES_COPY, hasMoney } from "@/lib/guides";

/** «Precios publicados» in the guides (20270130120000_guide_prices). */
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
