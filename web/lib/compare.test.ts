import { describe, expect, it } from "vitest";

import { chooseHref, COMPARE, type CompareCar, compareHref, type CompareFact, type CompareKey, comparePlans, compareRows, fillCompare, parseCompareIds } from "./compare";
import { forbiddenTermsIn } from "./copy";
import { planBlock, planComparison } from "./plan-lines";
import { DEFAULT_PLAN_LIMITS, planLimits } from "./pro";

const gap = { text: "Sin datos suficientes", missing: true };
const car = (id: number, facts: Partial<Record<CompareKey, CompareFact>>): CompareCar => ({
  id, name: `Auto ${id}`, model: "Ford Fiesta", image: null, gone: false,
  facts: {
    price: gap, gap, cost: gap, drops: gap, year: gap, km: gap, trim: gap, transmission: gap, fuel: gap, color: gap, seller: gap,
    location: gap, age: gap, flags: gap, ...facts,
  },
});
const row = (cars: CompareCar[], key: CompareKey) => compareRows(cars).find((r) => r.key === key)!;

describe("parseCompareIds", () => {
  it("keeps up to four distinct ids in order, and nothing else", () => {
    expect(parseCompareIds("12,34")).toEqual([12, 34]);
    expect(parseCompareIds("34,12,34,x,-1,0,1.5,56,78,90")).toEqual([34, 12, 56, 78]);
    for (const bad of [undefined, "", ["1", "2"], "abc", "99999999999999999999"]) expect(parseCompareIds(bad)).toEqual([]);
  });
  it("goes and comes back with the same cars", () => {
    expect(compareHref([12, 34])).toBe("/app/saved/comparar?autos=12,34");
    expect(chooseHref([12, 34])).toBe("/app/saved?autos=12,34");
    expect(chooseHref([])).toBe("/app/saved");
  });
});

describe("compareRows", () => {
  it("says how far apart the numbers are, between the highest and the lowest", () => {
    const cars = [
      car(1, { price: { text: "USD 7.900", n: 7900 }, km: { text: "146.000 km", n: 146_000 }, year: { text: "2013", n: 2013 } }),
      car(2, { price: { text: "USD 6.900", n: 6900 }, km: { text: "98.000 km", n: 98_000 }, year: { text: "2014", n: 2014 } }),
    ];
    expect(row(cars, "price").spread).toBe("USD 1.000 de diferencia");
    expect(row(cars, "km").spread).toBe("48.000 km de diferencia");
    expect(row(cars, "year").spread).toBe("1 año de diferencia");
    const third = car(3, { price: { text: "USD 9.900", n: 9900 }, year: { text: "2018", n: 2018 } });
    expect(row([...cars, third], "price").spread).toBe("USD 3.000 de diferencia");
    expect(row([...cars, third], "year").spread).toBe("5 años de diferencia");
    // One of them doesn't say its mileage: no difference is invented.
    expect(row([...cars, third], "km").spread).toBeNull();
  });
  it("tells what changes from what is the same, whatever the case", () => {
    const fuel = (text: string) => ({ fuel: { text } });
    expect(row([car(1, fuel("Nafta")), car(2, fuel("nafta"))], "fuel").same).toBe(true);
    expect(row([car(1, fuel("Nafta")), car(2, fuel("Diésel"))], "fuel").same).toBe(false);
    // An ad that doesn't say it is not the same as one that does.
    expect(row([car(1, fuel("Nafta")), car(2, { fuel: { text: COMPARE.missing, missing: true } })], "fuel").same).toBe(false);
    expect(row([car(1, {}), car(2, {})], "fuel").same).toBe(true);
    const flags = (...texts: string[]) => ({ flags: { text: "", flags: texts.map((text) => ({ text, warning: false })) } });
    expect(row([car(1, flags("a", "b")), car(2, flags("a", "b"))], "flags").same).toBe(true);
    expect(row([car(1, flags("a", "b")), car(2, flags("a"))], "flags").same).toBe(false);
    expect(row([car(1, { price: { text: "ARS 1", note: "≈ USD 1" } }), car(2, { price: { text: "ARS 1", note: "≈ USD 2" } })], "price").same).toBe(false);
  });
});

describe("the copy", () => {
  it("describes and never picks a winner", () => {
    for (const text of Object.values(COMPARE).flat().map((t) => fillCompare(t, { n: 2, plans: "Particular y Pro" }))) {
      expect(forbiddenTermsIn(text), text).toEqual([]);
      expect(text, text).not.toMatch(/mejor|gana|conviene más|recomend|[{}]/i);
    }
  });
});

describe("the plans", () => {
  const LINE = "Comparador: hasta 4 favoritos lado a lado";
  const cells = (limits: typeof DEFAULT_PLAN_LIMITS) => planComparison(limits).flatMap((g) => g.rows).find((r) => r.label === "Comparar favoritos lado a lado")?.cells;
  it("have it from Particular on, and say so", () => {
    expect(planBlock(DEFAULT_PLAN_LIMITS, "pass")).toMatchObject({ lead: "Todo lo de la prueba, más:", items: expect.arrayContaining([LINE]) });
    expect(planBlock(DEFAULT_PLAN_LIMITS, "free").items).not.toContain(LINE);
    // Pro's card says «Todo lo de Particular, más:» and doesn't repeat it.
    expect(planBlock(DEFAULT_PLAN_LIMITS, "pro").items).not.toContain(LINE);
    expect(cells(DEFAULT_PLAN_LIMITS)).toEqual({ free: false, pass: true, pro: true });
    expect(comparePlans(DEFAULT_PLAN_LIMITS)).toBe("Particular y Pro");
  });
  it("follow the key: in every plan, in none, or only when it is true", () => {
    const every = { ...DEFAULT_PLAN_LIMITS, free: { ...DEFAULT_PLAN_LIMITS.free, compareSaved: true } };
    expect(planBlock(every, "free").items).toContain(LINE);
    expect(planBlock(every, "pass").items).not.toContain(LINE);
    const stored = planLimits({ free: { compare_saved: "true" }, pass: { compare_saved: 1 }, pro: {} });
    expect([stored.free, stored.pass, stored.pro].map((c) => c.compareSaved)).toEqual([false, false, false]);
    expect(cells(stored)).toBeUndefined();
    expect(comparePlans(stored)).toBeNull();
    expect(comparePlans(planLimits({ pass: {}, pro: { compare_saved: true } }))).toBe("Pro");
  });
});
