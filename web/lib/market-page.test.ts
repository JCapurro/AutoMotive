import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

// /app/mercado: who sees the report, who sees what it is, and what each state says.
const state = vi.hoisted(() => ({
  feature: { data: true as boolean | null, error: null as { code: string } | null },
  proHasIt: true,
  models: null as unknown,
  report: null as unknown,
  failed: null as string | null,
  calls: [] as [string, unknown][],
}));
vi.mock("server-only", () => ({}));
vi.mock("next/navigation", () => ({
  notFound: () => { throw new Error("NOT_FOUND"); },
  useRouter: () => ({ push: vi.fn() }),
}));
vi.mock("@/app/app/mercado/actions", () => ({ trackMarketRadar: vi.fn() }));
vi.mock("@/lib/auth", () => ({ requireUser: async () => ({ id: "account" }) }));
vi.mock("@/lib/config", async () => {
  const { DEFAULT_PLAN_LIMITS } = await import("@/lib/pro");
  return { webConfig: async () => ({ planLimits: { ...DEFAULT_PLAN_LIMITS, pro: { ...DEFAULT_PLAN_LIMITS.pro, marketRadar: state.proHasIt } } }) };
});
vi.mock("@/lib/supabase/server", () => ({
  createClient: async () => ({
    rpc: async (name: string, args: unknown) => {
      state.calls.push([name, args]);
      if (name === "my_plan_feature") return state.feature;
      if (name === state.failed) return { data: null, error: { code: "57014" } };
      return { data: name === "market_radar" ? state.report : state.models, error: null };
    },
  }),
}));

import MarketPage from "@/app/app/mercado/page";

const MODELS = {
  week_start: "2026-12-21", zone: "amba", zones: [{ id: "amba", label: "AMBA" }, { id: "cuyo", label: "Cuyo" }],
  models: [{ make: "Fiat", model: "Uno", active: 9, people: null }, { make: "Volkswagen", model: "Golf", active: 1185, people: 65 }],
};
const REPORT = {
  make: "Volkswagen", model: "Golf", zone: "amba", week_start: "2026-12-21", min_n: { price: 8, days: 5, people: 3 },
  people: 65, people_as_of: "2026-12-28", people_days: 90,
  weeks: [{ week_start: "2026-12-14", active: 1170, new: 110, gone: 90 }, { week_start: "2026-12-21", active: 1185, new: 120, gone: 40 }],
  bands: [
    { year_from: 2016, year_to: 2017, active: 209, price_n: 190, median: 16_800, p25: 15_000, p75: 18_700, country_median: 17_300, days: { median: 38, n: 12, week_start: "2026-12-21" } },
    { year_from: 2004, year_to: 2005, active: 4, price_n: 4, median: null, p25: null, p75: null, country_median: null, days: null },
  ],
};
const page = async (params: Record<string, string> = {}) =>
  renderToStaticMarkup(await MarketPage({ params: Promise.resolve({}), searchParams: Promise.resolve(params) } as Parameters<typeof MarketPage>[0]));
const reads = () => state.calls.map(([name]) => name).filter((name) => name !== "my_plan_feature");

beforeEach(() => {
  Object.assign(state, { feature: { data: true, error: null }, proHasIt: true, models: MODELS, report: REPORT, failed: null, calls: [] });
  vi.spyOn(console, "error").mockImplementation(() => undefined);
});

describe("who sees it", () => {
  it("is a 404 while no plan has the key, except for who has the feature (an admin)", async () => {
    state.proHasIt = false;
    state.feature = { data: false, error: null };
    await expect(page()).rejects.toThrow("NOT_FOUND");
    state.feature = { data: true, error: null };
    expect(await page()).toContain('data-testid="market-list"');
  });
  it("says what it is and where to get it in another plan, and reads nothing", async () => {
    state.feature = { data: false, error: null };
    const html = await page({ marca: "Volkswagen", modelo: "Golf" });
    expect(html).toContain('data-testid="market-locked"');
    expect(html).toContain('href="/app/pro"');
    expect(html).not.toMatch(/USD|Volkswagen/);
    expect(reads()).toEqual([]);
  });
  it("doesn't call a failed check another plan", async () => {
    state.feature = { data: null, error: { code: "57014" } };
    const html = await page();
    expect(html).toContain('data-testid="market-error"');
    expect(html).not.toContain("market-locked");
  });
});

describe("the report", () => {
  it("starts with what people look for, and no report is read", async () => {
    const html = await page({ zona: "amba" });
    expect(html).toContain("65 personas");
    expect(html).toContain('href="/app/mercado?marca=Volkswagen&amp;modelo=Golf&amp;zona=amba"');
    expect(html).not.toContain("Fiat Uno");
    expect(state.calls.filter(([n]) => n !== "my_plan_feature")).toEqual([["market_radar_models", { p_zone: "amba" }]]);
  });
  it("shows a model: prices with their range, supply, demand and days, and the short samples as such", async () => {
    const html = await page({ marca: "volkswagen", modelo: "GOLF", zona: "amba" });
    const text = html.replace(/<[^>]+>/g, "|");
    for (const part of ["USD 16.800", "15.000 y 18.700", "3 % menos", "65 personas", "38 días", "Sin datos suficientes para 2004-05.", "AMBA · semana del 21 al 27 de diciembre", "1.185"]) {
      expect(text, part).toContain(part);
    }
    expect(html).toContain(`value="Golf" selected=""`);
    // Never a word about when a car sells, nor a zero where the sample is short.
    expect(text).not.toMatch(/se venden? en|USD 0/);
  });
  it("offers the whole country where no year has enough listings", async () => {
    state.report = { ...REPORT, bands: [REPORT.bands[1]] };
    const html = await page({ marca: "Volkswagen", modelo: "Golf", zona: "amba" });
    expect(html).toContain("hay muy pocos avisos de cada año");
    expect(html).toContain('href="/app/mercado?marca=Volkswagen&amp;modelo=Golf"');
    expect(html).not.toContain("market-band");
    state.report = { ...REPORT, zone: "todas", bands: [REPORT.bands[1]] };
    expect(await page({ marca: "Volkswagen", modelo: "Golf" })).not.toContain("Ver todo el país");
  });
  it("draws no empty charts when nothing was published", async () => {
    state.report = { ...REPORT, people: null, bands: [], weeks: REPORT.weeks.map((w) => ({ ...w, active: 0, new: 0, gone: 0 })) };
    const html = await page({ marca: "Volkswagen", modelo: "Golf", zona: "cuyo" });
    expect(html).not.toContain("market-weekly-active");
    expect(html).toContain("No hay avisos publicados de este modelo en esta zona");
  });
  it("tells a model without data from a failed read, and keeps the make's list", async () => {
    state.report = null;
    expect(await page({ marca: "Fiat", modelo: "Nada" })).toContain("Todavía no tenemos datos de este modelo");
    state.failed = "market_radar";
    const html = await page({ marca: "Fiat", modelo: "Uno" });
    expect(html).toContain("No pudimos cargar el mercado");
    expect(html).toContain("Fiat Uno");
    state.failed = "market_radar_models";
    expect(await page()).toContain('data-testid="market-error"');
  });
  it("says so before the first computed week", async () => {
    state.models = { week_start: null, zone: "todas", zones: [], models: [] };
    expect(await page()).toContain("Todavía estamos juntando los datos del mercado");
  });
});
