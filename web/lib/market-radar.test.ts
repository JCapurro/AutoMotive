import { describe, expect, it } from "vitest";

import { forbiddenTermsIn } from "./copy";
import {
  bandPrice, bandText, daysText, MARKET, MARKET_TOP_MODELS, marketHref, marketList, type MarketModel, marketNotes, marketQuery,
  parseMarketModels, parseMarketReport, peopleText, shortBandsText, splitBands, versusCountry, weeklyAverage, weekText, zoneLabel,
} from "./market-radar";
import { planBlock, planComparison } from "./plan-lines";
import { DEFAULT_PLAN_LIMITS, planLimits } from "./pro";

const BAND = { year_from: 2016, year_to: 2017, active: 20, price_n: 19, median: 15_000, p25: 13_549, p75: 16_500, country_median: 15_600,
  days: { median: 28.4, n: 6, week_start: "2026-12-07" } };
const RAW = {
  make: "Volkswagen", model: "Golf", zone: "amba", week_start: "2026-12-21", min_n: { price: 8, days: 5, people: 3 },
  people: 97, people_as_of: "2026-12-28", people_days: 90,
  weeks: [{ week_start: "2026-12-21", active: 25, new: 4, gone: 2 }, { week_start: "2026-12-14", active: 26, new: 8, gone: 10 }],
  bands: [{ ...BAND, year_from: 2010, year_to: 2011, median: null, p25: null, p75: null, country_median: null, days: null }, BAND],
};

describe("parseMarketReport", () => {
  it("reads the report, weeks oldest first and bands newest first", () => {
    const r = parseMarketReport(RAW)!;
    expect(r.weeks.map((w) => w.weekStart)).toEqual(["2026-12-14", "2026-12-21"]);
    expect(r.bands.map((b) => b.yearFrom)).toEqual([2016, 2010]);
    expect(r).toMatchObject({ make: "Volkswagen", model: "Golf", zone: "amba", people: 97, peopleAsOf: "2026-12-28", peopleDays: 90, minPeople: 3 });
    expect(r.bands[0]).toEqual({ yearFrom: 2016, yearTo: 2017, active: 20, price: { median: 15_000, p25: 13_549, p75: 16_500 }, countryMedian: 15_600, days: { median: 28.4, n: 6 } });
  });
  it("keeps «no data» as null, never zero", () => {
    const r = parseMarketReport({ ...RAW, people: null })!;
    expect(r.people).toBeNull();
    expect(r.bands[1]).toMatchObject({ price: null, countryMedian: null, days: null });
    expect([bandPrice(r.bands[1]), versusCountry(r.bands[1]), daysText(r.bands[1])]).toEqual([null, null, null]);
  });
  it("is null for a model without stats or anything malformed, and drops a broken row", () => {
    for (const bad of [null, undefined, [], "x", {}, { ...RAW, week_start: "ayer" }, { ...RAW, model: "" }]) expect(parseMarketReport(bad)).toBeNull();
    const r = parseMarketReport({ ...RAW, weeks: [...RAW.weeks, { week_start: "2026-12-07", active: -1 }], bands: [BAND, { year_from: "x" }] })!;
    expect([r.weeks.length, r.bands.length]).toEqual([2, 1]);
    // A median outside its own range isn't a price.
    expect(parseMarketReport({ ...RAW, bands: [{ ...BAND, median: 20_000 }] })!.bands[0].price).toBeNull();
  });
});

describe("parseMarketModels", () => {
  it("reads the zones in order and the models", () => {
    const m = parseMarketModels({ week_start: "2026-12-21", zone: "amba", zones: [{ id: "amba", label: "AMBA" }, { id: 3 }],
      models: [{ make: "Honda", model: "S2000", active: 0, people: 3 }, { make: "Fiat", model: "Uno", active: 9, people: null }, { make: "Fiat" }] })!;
    expect(m.zones).toEqual([{ id: "amba", label: "AMBA" }]);
    expect(m.models).toEqual([{ make: "Honda", model: "S2000", active: 0, people: 3 }, { make: "Fiat", model: "Uno", active: 9, people: null }]);
    expect(zoneLabel(m.zones, "amba")).toBe("AMBA");
    expect(zoneLabel(m.zones, "todas")).toBe("Todo el país");
  });
  it("is null before the first computed week", () => {
    expect(parseMarketModels({ week_start: null, zone: "todas", zones: [], models: [] })).toBeNull();
  });
});

describe("the address", () => {
  it("round-trips make, model and zone, and leaves the whole country out", () => {
    const q = { make: "Land Rover", model: "Range Rover", zone: "cordoba" };
    const url = new URL(marketHref(q), "https://x.test");
    expect(marketQuery(Object.fromEntries(url.searchParams))).toEqual(q);
    expect(marketHref({ make: "Fiat", model: null, zone: "todas" })).toBe("/app/mercado?marca=Fiat");
    expect(marketHref({})).toBe("/app/mercado");
  });
  it("needs a make for a model, and takes only text", () => {
    expect(marketQuery({ modelo: "Golf" })).toEqual({ make: null, model: null, zone: "todas" });
    expect(marketQuery({ marca: ["a", "b"], zona: " " })).toEqual({ make: null, model: null, zone: "todas" });
    expect(marketQuery({ marca: "x".repeat(500) }).make).toHaveLength(80);
  });
});

describe("marketList", () => {
  const m = (model: string, active: number, people: number | null, make = "Fiat"): MarketModel => ({ make, model, active, people });
  it("lists what people look for most, only with enough people", () => {
    const models = [m("Uno", 90, null), m("Palio", 10, 5), m("Cronos", 50, 9), m("Mobi", 20, 5)];
    expect(marketList(models, null).map((x) => x.model)).toEqual(["Cronos", "Mobi", "Palio"]);
    expect(marketList(Array.from({ length: 30 }, (_, i) => m(`M${i}`, i, 3 + i)), null)).toHaveLength(MARKET_TOP_MODELS);
  });
  it("lists a make's models by supply, in any case", () => {
    expect(marketList([m("Uno", 9, null), m("Cronos", 50, 9), m("Golf", 99, 9, "Volkswagen")], "FIAT").map((x) => x.model)).toEqual(["Cronos", "Uno"]);
  });
});

describe("the numbers and their words", () => {
  const weeks = [10, 20, 30, 40, 50, 6].map((gone, i) => ({ weekStart: `2026-11-${String(i + 1).padStart(2, "0")}`, active: 1, new: gone, gone }));
  it("averages the last 4 weeks; the ended ones without the week still being confirmed", () => {
    expect(weeklyAverage(weeks, "new")).toBe(32);   // 30, 40, 50, 6
    expect(weeklyAverage(weeks, "gone")).toBe(35);  // 20, 30, 40, 50
    expect(weeklyAverage(weeks.slice(0, 1), "gone")).toBeNull();
    expect(weeklyAverage([], "new")).toBeNull();
  });
  it("names the week from Monday to Sunday", () => {
    expect(weekText("2026-12-21")).toBe("21 al 27 de diciembre");
    expect(weekText("2026-12-28")).toBe("28 de diciembre al 3 de enero");
  });
  it("words a band", () => {
    const b = parseMarketReport(RAW)!.bands[0];
    expect(bandText(b)).toBe("2016-17");
    expect(bandText({ yearFrom: 2016, yearTo: 2016 })).toBe("2016");
    expect(bandPrice(b)).toEqual({ median: "USD 15.000", range: "13.500 y 16.500" });
    expect(versusCountry(b)).toBe("4 % menos");
    expect(versusCountry({ ...b, countryMedian: 14_000 })).toBe("7 % más");
    expect(versusCountry({ ...b, countryMedian: 15_010 })).toBe("Igual");
    expect(daysText(b)).toBe("28 días");
    expect(daysText({ ...b, days: { median: 0.2, n: 5 } })).toBe("1 día");
    expect(peopleText(1240)).toBe("1.240 personas");
  });
  it("keeps the bands with too few listings out of the table, in one line", () => {
    const bands = parseMarketReport({ ...RAW, bands: [...RAW.bands, { ...BAND, year_from: 2008, year_to: 2009, median: null, days: { median: 40, n: 6 } }, { ...BAND, year_from: 2004, year_to: 2005, median: null, days: null }] })!.bands;
    const { shown, short } = splitBands(bands);
    expect(shown.map(bandText)).toEqual(["2016-17", "2008-09"]);
    expect(shortBandsText(short)).toBe("Sin datos suficientes para 2010-11 y 2004-05.");
  });
  it("never says a car is worth a price, nor that an ended listing was sold", () => {
    const flat = (v: unknown): string[] => (typeof v === "string" ? [v] : v && typeof v === "object" ? Object.values(v).flatMap(flat) : []);
    for (const zone of ["todas", "amba"]) {
      for (const text of [...flat(MARKET), ...marketNotes({ peopleDays: 90, minPeople: 3, zone })]) {
        expect(forbiddenTermsIn(text), text).toEqual([]);
        expect(text.replace("no que el auto se vendió", "").replace("No son precios de venta", ""), text).not.toMatch(/vend|venta/i);
      }
    }
  });
});

describe("the plan card and the table", () => {
  const LINE = "Reporte de mercado por modelo y zona: precios, oferta y cuánta gente lo busca";
  const row = (limits: typeof DEFAULT_PLAN_LIMITS) => planComparison(limits).flatMap((g) => g.rows).find((r) => r.label === "Reporte de mercado por modelo y zona");
  it("have the line only with the key on", () => {
    expect(DEFAULT_PLAN_LIMITS.pro.marketRadar).toBe(false);
    expect(planBlock(DEFAULT_PLAN_LIMITS, "pro").items).not.toContain(LINE);
    expect(row(DEFAULT_PLAN_LIMITS)).toBeUndefined();
    const on = { ...DEFAULT_PLAN_LIMITS, pro: planLimits({ pro: { max_profiles: 20, max_locations: null, threshold_alerts: true, model_less_search: true, total_cost: true, compare_saved: true, immediate_alerts_per_day: null, market_radar: true } }).pro };
    expect(on.pro.marketRadar).toBe(true);
    expect(planBlock(on, "pro")).toMatchObject({ lead: "Todo lo de Particular, más:", items: expect.arrayContaining([LINE]) });
    expect(row(on)?.cells).toEqual({ free: false, pass: false, pro: true });
  });
  it("reads the key strictly", () => {
    expect(planLimits({ pro: { market_radar: "true" }, pass: { market_radar: 1 } }).pro.marketRadar).toBe(false);
  });
});
