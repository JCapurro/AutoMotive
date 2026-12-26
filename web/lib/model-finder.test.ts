import { describe, expect, it } from "vitest";

import {
  allowedBodies,
  type Answers,
  BUDGETS,
  budgetLabel,
  finderCookieValue,
  type MarketBand,
  type MarketModel,
  MIN_TRUSTED_DAYS,
  modelFinderConfig,
  parseAnswers,
  parseFinderCookie,
  pickBand,
  recommend,
  searchPrompt,
  trustedDays,
  trustedBands,
  VENTA_LINE,
  yearlyDrop,
} from "@/lib/model-finder";

const band = (year_from: number, median_usd: number, active = 50, zone = "todas", days: number | null = null): MarketBand => ({
  year_from, zone, active, median_usd, days,
});

function car(make: string, model: string, over: Partial<MarketModel> = {}): MarketModel {
  return {
    make, model,
    body_types: ["hatchback"],
    transmissions: ["manual", "automatic"],
    fuels: ["nafta"],
    timing_belt: null,
    seats: 5,
    segment: "B",
    length_mm: 4000,
    fuel_l_100km: 6.5,
    bands: [band(2016, 9_000), band(2018, 11_000), band(2020, 13_000)],
    ...over,
  };
}

const answers = (over: Partial<Answers> = {}): Answers => ({
  budget: "12-16", use: "ambas", people: "3-4", gearbox: "igual", priorities: [], ...over,
});

const budget = (id: string) => BUDGETS.find((b) => b.id === id)!;

describe("parseAnswers", () => {
  it("takes the five answers", () => {
    expect(parseAnswers({ budget: "8-12", use: "ciudad", people: "1-2", gearbox: "manual", priorities: ["valor", "consumo"] }))
      .toEqual({ budget: "8-12", use: "ciudad", people: "1-2", gearbox: "manual", priorities: ["valor", "consumo"] });
  });
  it("refuses unknown values, more than two priorities and missing fields", () => {
    expect(parseAnswers({ budget: "1-2", use: "ciudad", people: "1-2", gearbox: "manual", priorities: [] })).toBeNull();
    expect(parseAnswers({ budget: "8-12", use: "ciudad", people: "1-2", gearbox: "manual", priorities: ["valor", "venta", "consumo"] })).toBeNull();
    expect(parseAnswers({ budget: "8-12", use: "ciudad", people: "1-2", gearbox: "manual", priorities: ["rapido"] })).toBeNull();
    expect(parseAnswers({ budget: "8-12" })).toBeNull();
    expect(parseAnswers(null)).toBeNull();
  });
});

describe("allowedBodies", () => {
  it("work means pickups and vans", () => {
    expect([...allowedBodies("trabajo", "1-2")]).toEqual(["pickup", "utilitario"]);
  });
  it("five or more means SUV, estate or MPV", () => {
    expect([...allowedBodies("ruta", "5+")].sort()).toEqual(["monovolumen", "rural", "suv"]);
  });
  it("city for one or two means a hatchback or a sedan", () => {
    expect([...allowedBodies("ciudad", "1-2")].sort()).toEqual(["hatchback", "sedan"]);
  });
  it("never coupés or convertibles", () => {
    expect(allowedBodies("ambas", "3-4").has("coupe")).toBe(false);
  });
});

describe("pickBand", () => {
  it("takes the newest band that fits, with enough on sale", () => {
    const bands = [band(2016, 9_000), band(2018, 11_000), band(2020, 13_000, 3), band(2022, 17_000)];
    expect(pickBand(bands, budget("12-16"), 5)?.year_from).toBe(2018);
  });
  it("leaves out a model whose best fit is far under the budget's floor", () => {
    expect(pickBand([band(2016, 7_000)], budget("12-16"), 5)).toBeNull();
    expect(pickBand([band(2016, 9_500)], budget("12-16"), 5)?.year_from).toBe(2016);
  });
  it("has no ceiling for the top budget", () => {
    expect(pickBand([band(2024, 60_000)], budget("30-mas"), 5)?.year_from).toBe(2024);
  });
});

describe("trustedBands", () => {
  it("drops a band cheaper than the one before it in the same zone", () => {
    const bands = [band(2022, 13_000), band(2024, 14_500), band(2026, 10_000), band(2024, 15_000, 10, "amba"), band(2026, 16_000, 10, "amba")];
    expect(trustedBands(bands).map((b) => `${b.zone} ${b.year_from}`).sort())
      .toEqual(["amba 2024", "amba 2026", "todas 2022", "todas 2024"]);
  });
});

describe("yearlyDrop", () => {
  it("is the share lost per year of age, from three or more country bands", () => {
    // 10 % a year: each 2-year band is 0.81 of the next one.
    const drop = yearlyDrop([band(2016, 8_100), band(2018, 10_000), band(2020, 12_345.68)]);
    expect(drop).toBeCloseTo(0.1, 2);
  });
  it("is unknown with fewer bands", () => {
    expect(yearlyDrop([band(2018, 10_000), band(2020, 12_000)])).toBeNull();
    expect(yearlyDrop([band(2016, 9_000, 5, "amba"), band(2018, 10_000, 5, "amba"), band(2020, 12_000, 5, "amba")])).toBeNull();
  });
});

describe("searchPrompt", () => {
  it("names the model, the years and the budget's ceiling", () => {
    expect(searchPrompt("Fiat", "Cronos", 2022, 2023, 16_000)).toBe("Busco un Fiat Cronos 2020 a 2023 hasta USD 16.000");
    expect(searchPrompt("Toyota", "Hilux", 2024, 2025, null)).toBe("Busco un Toyota Hilux 2022 a 2025");
  });
});

describe("recommend", () => {
  const opts = { zone: "amba", currentYear: 2026 };

  it("filters by body, passengers and gearbox", () => {
    const market = [
      car("Fiat", "Cronos", { body_types: ["sedan"] }),
      car("Ford", "Ranger", { body_types: ["pickup"] }),
      car("Audi", "TT", { body_types: ["coupe"] }),
      car("Smart", "Fortwo", { seats: 2 }),
      car("Chevrolet", "Celta", { transmissions: ["manual"] }),
    ];
    const names = (a: Answers) => recommend(market, a, opts).picks.map((p) => p.model);
    expect(names(answers())).toEqual(expect.arrayContaining(["Cronos", "Celta"]));
    expect(names(answers())).not.toContain("Ranger");
    expect(names(answers())).not.toContain("TT");
    expect(names(answers())).not.toContain("Fortwo");
    expect(names(answers({ gearbox: "automatica" }))).not.toContain("Celta");
    expect(names(answers({ use: "trabajo" }))).toEqual(["Ranger"]);
  });

  it("uses the zone when it has enough, else the country, and says which", () => {
    const market = [
      car("Fiat", "Cronos", { bands: [band(2020, 13_000, 100), band(2020, 13_500, 30, "amba")] }),
      car("Fiat", "Argo", { bands: [band(2020, 12_500, 100), band(2020, 12_000, 2, "amba")] }),
    ];
    const picks = recommend(market, answers(), opts).picks;
    expect(picks.find((p) => p.model === "Cronos")).toMatchObject({ nearby: true, active: 30, priceUsd: 13_500 });
    expect(picks.find((p) => p.model === "Argo")).toMatchObject({ nearby: false, active: 100, priceUsd: 12_500 });
    expect(picks.find((p) => p.model === "Argo")?.reason).toMatch(/en el país$/);
  });

  it("ranks by the chosen priority", () => {
    const market = [
      car("A", "Gastador", { fuel_l_100km: 9.5 }),
      car("B", "Ahorrador", { fuel_l_100km: 5.2 }),
      car("C", "Medio", { fuel_l_100km: 7 }),
    ];
    const picks = recommend(market, answers({ priorities: ["consumo"] }), opts).picks;
    expect(picks.map((p) => p.model)).toEqual(["Ahorrador", "Medio", "Gastador"]);
    expect(picks[0].reason).toBe("Gasta unos 5,2 litros cada 100 km y hay 50 a la venta en el país");
  });

  it("values a slow depreciation, and says it only when it is true", () => {
    const market = [
      car("A", "Firme", { bands: [band(2016, 11_000), band(2018, 12_000), band(2020, 13_000)] }),
      car("B", "Cae", { bands: [band(2016, 6_000), band(2018, 9_000), band(2020, 13_000)] }),
    ];
    const picks = recommend(market, answers({ priorities: ["valor"] }), opts).picks;
    expect(picks[0].model).toBe("Firme");
    expect(picks[0].reason).toMatch(/^Pierde poco valor por año/);
    expect(picks[1].reason).not.toMatch(/valor/);
  });

  it("sells fast only with data: a model without days is neither preferred nor dropped", () => {
    const market = [
      car("A", "SinDato", { bands: [band(2020, 13_000, 50)] }),
      car("B", "Rapido", { bands: [band(2020, 13_000, 50, "todas", 14)] }),
      car("C", "Lento", { bands: [band(2020, 13_000, 50, "todas", 60)] }),
    ];
    const picks = recommend(market, answers({ priorities: ["venta"] }), opts).picks;
    expect(picks.map((p) => p.model)).toEqual(["Rapido", "SinDato", "Lento"]);
    expect(picks[0].reason).toBe(`${VENTA_LINE.charAt(0).toUpperCase()}${VENTA_LINE.slice(1)} y hay 50 a la venta en el país`);
    expect(picks[1].days).toBeNull();
  });

  it("a band of 0 days (or under the floor) counts as no data: no line, no points", () => {
    const market = [
      car("Ford", "Ranger", { body_types: ["pickup"], bands: [band(2020, 13_000, 50, "todas", 0)] }),
      car("Toyota", "Hilux", { body_types: ["pickup"], bands: [band(2020, 13_000, 50, "todas", MIN_TRUSTED_DAYS - 0.5)] }),
      car("VW", "Amarok", { body_types: ["pickup"], bands: [band(2020, 13_000, 50, "todas", 25)] }),
      car("Nissan", "Frontier", { body_types: ["pickup"], bands: [band(2020, 13_000, 50, "todas", 40)] }),
    ];
    const picks = recommend(market, answers({ use: "trabajo", priorities: ["venta"] }), opts).picks;
    expect(picks.find((p) => p.model === "Ranger")?.days).toBeNull();
    expect(picks.find((p) => p.model === "Hilux")?.days).toBeNull();
    // 0 days no longer puts the Ranger first: the trusted fast one leads, the unknown ones sit in the middle.
    expect(picks.map((p) => p.model)).toEqual(["Amarok", "Ranger", "Hilux", "Frontier"]);
    for (const p of picks) expect(p.reason).not.toMatch(/\d+ días|0 días/);
    expect(picks[0].reason).toMatch(new RegExp(`^${VENTA_LINE.charAt(0).toUpperCase()}`));
    expect(picks.find((p) => p.model === "Ranger")?.reason).not.toMatch(/avisos duran/);
  });

  it("an untrusted country band falls back to a trusted zone band, never to 0", () => {
    const market = [car("A", "Uno", { bands: [band(2020, 13_000, 50, "todas", 0), band(2020, 13_000, 20, "amba", 18)] })];
    expect(recommend(market, answers(), { ...opts, zone: "amba" }).picks[0].days).toBe(18);
    expect(trustedDays(0)).toBeNull();
    expect(trustedDays(null)).toBeNull();
    expect(trustedDays(MIN_TRUSTED_DAYS)).toBe(MIN_TRUSTED_DAYS);
  });

  it("cheap maintenance prefers a chain", () => {
    const market = [car("A", "Correa", { timing_belt: true }), car("B", "Cadena", { timing_belt: false })];
    const picks = recommend(market, answers({ priorities: ["mantenimiento"] }), opts).picks;
    expect(picks[0].model).toBe("Cadena");
    expect(picks[0].reason).toMatch(/^Distribución por cadena/);
  });

  it("space prefers seven seats and length", () => {
    const market = [
      car("A", "Chico", { body_types: ["suv"], length_mm: 4100 }),
      car("B", "Grande", { body_types: ["suv"], length_mm: 4800, seats: 7 }),
    ];
    const picks = recommend(market, answers({ people: "5+", priorities: ["espacio"] }), opts).picks;
    expect(picks[0].model).toBe("Grande");
    expect(picks[0].reason).toMatch(/^Lleva hasta 7/);
  });

  it("keeps at most two of a make and five in all", () => {
    const market = ["1", "2", "3", "4"].map((n) => car("Fiat", `M${n}`)).concat(["1", "2", "3", "4"].map((n) => car("Ford", `F${n}`)), [car("Kia", "Rio")]);
    const picks = recommend(market, answers(), opts).picks;
    expect(picks).toHaveLength(5);
    expect(picks.filter((p) => p.make === "Fiat")).toHaveLength(2);
    expect(picks.filter((p) => p.make === "Ford")).toHaveLength(2);
  });

  it("returns nothing when nothing fits", () => {
    expect(recommend([car("Audi", "Q5", { bands: [band(2020, 40_000)] })], answers(), opts).picks).toEqual([]);
  });

  it("never states a year after this one, and the search carries the band", () => {
    const pick = recommend([car("VW", "Tera", { bands: [band(2024, 12_000), band(2026, 15_000)] })], answers(), opts).picks[0];
    expect(pick).toMatchObject({ yearFrom: 2026, yearTo: 2026, prompt: "Busco un VW Tera 2024 a 2026 hasta USD 16.000" });
  });

  it("skips a broken new band and recommends the one before", () => {
    const pick = recommend([car("Fiat", "Cronos", { bands: [band(2022, 13_000), band(2024, 14_500), band(2026, 10_000)] })], answers(), opts).picks[0];
    expect(pick.yearFrom).toBe(2024);
  });
});

describe("budgetLabel", () => {
  it("in dollars", () => {
    expect(budgetLabel(budget("hasta-8"), "USD", null)).toBe("Hasta USD 8.000");
    expect(budgetLabel(budget("12-16"), "USD", null)).toBe("USD 12.000 a 16.000");
    expect(budgetLabel(budget("30-mas"), "USD", null)).toBe("Más de USD 30.000");
  });
  it("in pesos at the rate, to half a million; without a rate, in dollars", () => {
    expect(budgetLabel(budget("12-16"), "ARS", 1_450)).toBe("$ 17,5 a 23 millones");
    expect(budgetLabel(budget("hasta-8"), "ARS", 1_450)).toBe("Hasta $ 11,5 millones");
    expect(budgetLabel(budget("hasta-8"), "ARS", null)).toBe("Hasta USD 8.000");
  });
});

describe("modelFinderConfig", () => {
  it("is off without the row or with anything but true", () => {
    expect(modelFinderConfig(null)).toEqual({ enabled: false, minSupply: 5 });
    expect(modelFinderConfig({ enabled: "true" }).enabled).toBe(false);
    expect(modelFinderConfig({ enabled: true, min_supply: 8 })).toEqual({ enabled: true, minSupply: 8 });
    expect(modelFinderConfig({ enabled: true, min_supply: 0 }).minSupply).toBe(5);
  });
});

describe("the «Buscar este» cookie", () => {
  it("carries the make and model and reads back", () => {
    expect(parseFinderCookie(finderCookieValue("Citroën", "C4 Cactus"))).toEqual({ make: "Citroën", model: "C4 Cactus" });
  });
  it("ignores anything else", () => {
    expect(parseFinderCookie(undefined)).toBeNull();
    expect(parseFinderCookie("%E0%A4%A")).toBeNull();
    expect(parseFinderCookie("Fiat")).toBeNull();
    expect(parseFinderCookie(encodeURIComponent("a|b|c"))).toBeNull();
  });
});
