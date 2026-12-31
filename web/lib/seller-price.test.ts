import { describe, expect, it } from "vitest";

import { forbiddenTermsIn } from "./copy";
import { PRICE_CHECK_FORBIDDEN } from "./price-check";
import { parseTypedCar } from "./price-lookup";
import { SELLER_PRICE_COPY, sellerBasis, sellerPrice } from "./seller-price";
import type { PriceRef } from "./types";

const refs = (over: Partial<Record<"n" | "p25" | "median" | "p75", number | null>> = {}) =>
  ({ n: 266, p25: 12763.16, median: 13625.73, p75: 14912.28, diff_pct: null, level_used: "model", ...over }) as unknown as PriceRef;

describe("sellerPrice", () => {
  it("gives the published range to the nearest USD 100", () => {
    expect(sellerPrice(refs(), 5)).toEqual({ status: "priced", n: 266, p25: 12800, median: 13600, p75: 14900 });
  });
  it("gives no figure with few comparables or without them", () => {
    expect(sellerPrice(refs({ n: 4 }), 5)).toEqual({ status: "few", n: 4 });
    expect(sellerPrice(refs({ n: 0, p25: null, median: null, p75: null }), 5)).toEqual({ status: "few", n: 0 });
    expect(sellerPrice(null, 5)).toEqual({ status: "few", n: 0 });
  });
  it("nor when the published prices are too far apart", () => {
    expect(sellerPrice(refs({ p25: 6000, p75: 12001 }), 5)).toEqual({ status: "spread", n: 266 });
  });
});

describe("the seller's form and texts", () => {
  it("asks for no price", () => {
    expect(parseTypedCar({ make: " Toyota ", model: "Corolla", year: "2016", km: "120.000" }, 2026))
      .toEqual({ car: { make: "Toyota", model: "Corolla", year: 2016, km: 120000 } });
    expect(parseTypedCar({ make: "Toyota", model: "", year: "2016", km: "" }, 2026)).toEqual({ field: "model" });
  });
  it("says what was compared", () => {
    const car = { make: "Toyota", model: "Corolla", year: 2016, km: 120000 };
    expect(sellerBasis(car, 1266, { yearTol: 1, maxAgeDays: 30 }))
      .toBe("Comparamos 1.266 Toyota Corolla de 2015 a 2017, con kilometraje parecido, publicados en los últimos 30 días.");
    expect(sellerBasis({ ...car, km: null }, 12, { yearTol: 0, maxAgeDays: 30 }))
      .toBe("Comparamos 12 Toyota Corolla de 2016, de cualquier kilometraje, publicados en los últimos 30 días.");
  });
  it("describes and never appraises", () => {
    for (const text of Object.values(SELLER_PRICE_COPY)) {
      expect(forbiddenTermsIn(text)).toEqual([]);
      for (const word of PRICE_CHECK_FORBIDDEN) expect(text.toLowerCase()).not.toMatch(new RegExp(`(^|[^\\p{L}])${word}([^\\p{L}]|$)`, "u"));
    }
  });
});
