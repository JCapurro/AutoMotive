import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

// /app/saved/comparar: who sees it, which cars it takes and what it says of each.
type Call = [table: string, method: string, ...args: unknown[]];
const state = vi.hoisted(() => ({
  feature: { data: true as boolean | null, error: null as { code: string } | null },
  plansHaveIt: true,
  rows: {} as Record<string, unknown[]>,
  tracks: [] as unknown[],
  costs: new Map<number, string>(),
  calls: [] as Call[],
}));
vi.mock("server-only", () => ({}));
vi.mock("next/navigation", () => ({ notFound: () => { throw new Error("NOT_FOUND"); } }));
vi.mock("@/app/app/saved/actions", () => ({ trackCompare: vi.fn() }));
vi.mock("@/lib/auth", () => ({ requireUser: async () => ({ id: "account" }) }));
vi.mock("@/lib/cost-estimate-data", () => ({ costLinesFor: async () => state.costs }));
vi.mock("@/lib/config", async () => {
  const { DEFAULT_PLAN_LIMITS: d } = await import("@/lib/pro");
  return { webConfig: async () => ({ minComparables: 5, planLimits: { free: d.free, pass: { ...d.pass, compareSaved: state.plansHaveIt }, pro: { ...d.pro, compareSaved: state.plansHaveIt } } }) };
});
vi.mock("@/lib/supabase/server", () => ({
  createClient: async () => ({
    rpc: async (name: string) => (name === "my_plan_feature" ? state.feature : { data: state.tracks, error: null }),
    from: (table: string) => {
      const builder: Record<string, unknown> = new Proxy({}, {
        get: (_target, method: string) =>
          method === "then"
            ? (resolve: (value: unknown) => void) => resolve({ data: state.rows[table] ?? [] })
            : (...args: unknown[]) => { state.calls.push([table, method, ...args]); return builder; },
      });
      return builder;
    },
  }),
}));

import ComparePage from "@/app/app/saved/comparar/page";

const DAY = 86_400_000;
const base = {
  title: "x", make: "Ford", model: "Fiesta", trim: "SE", year: 2014, price: 6900, currency: "USD", price_usd: 6900, price_partial: false,
  price_source: "published", description_facts: null, mileage_km: 98_000, transmission: "manual", fuel: "nafta", color: "gris", attributes: {},
  seller_type: "private", dealer_inferred: false, seller_listing_count: null, location_text: "Quilmes", images: [], status: "active",
  published_at: new Date(Date.now() - 12 * DAY).toISOString(), first_seen_at: new Date(Date.now() - 12 * DAY).toISOString(), enriched_at: "2026-12-31",
};
const match = (listing_id: number, median: number, red_flags: unknown[] = []) => ({ listing_id, search_profile_id: 1, score: 60, price_ref: { n: 40, level_used: "model", median, diff_pct: null }, red_flags });
const track = (listing_id: number, drops: number, cum: number) => ({ listing_id, drops, rises: 0, first_at: "2026-12-01T12:00:00Z", first_price: 7800, first_currency: "USD", last_price: 6900, last_currency: "USD", cum_pct: cum / 78, cum_usd: cum, last_drop_at: null });

async function page(autos?: string) {
  const props = { params: Promise.resolve({}), searchParams: Promise.resolve(autos ? { autos } : {}) } as Parameters<typeof ComparePage>[0];
  return renderToStaticMarkup(await ComparePage(props));
}
/** The text of a row of the table with every car. */
function rowText(html: string, key: string): string {
  const from = html.indexOf(`data-row="${key}"`, html.indexOf('data-testid="compare-all"'));
  const next = html.indexOf("data-row=", from + 10);
  return html.slice(from, next < 0 ? undefined : next).replace(/<[^>]+>/g, "|").replace(/\|+/g, "|");
}

beforeEach(() => {
  Object.assign(state, {
    feature: { data: true, error: null }, plansHaveIt: true, calls: [],
    tracks: [track(1, 2, 900), track(2, 0, 0)],
    costs: new Map([[1, "Costo total estimado: USD 7.200 – 7.400 (ARS 12.276.000 – 12.617.000)"]]),
    rows: {
      user_listing_interactions: [{ listing_id: 1 }, { listing_id: 2 }],
      listings: [{ ...base, id: 2, year: 2013, trim: null, price: 13_000_000, currency: "ARS", price_usd: 7900, mileage_km: null }, { ...base, id: 1 }],
      matches: [match(1, 8100, [{ id: "no_owners", text: "Preguntá cuántos dueños tuvo.", severity: "info" }, { id: "much_cheaper", text: "Muy por debajo de lo publicado.", severity: "warning" }]), match(2, 7900)],
    },
  });
});

describe("who sees it", () => {
  it("is a 404 while no plan has the key", async () => {
    Object.assign(state, { feature: { data: false, error: null }, plansHaveIt: false });
    await expect(page("1,2")).rejects.toThrow("NOT_FOUND");
  });
  it("tells another plan what it does and who has it, and reads no car", async () => {
    state.feature = { data: false, error: null };
    const html = await page("1,2");
    expect(html).toContain("Disponible con Particular y Pro.");
    expect(html).toContain('href="/app/pro"');
    expect(html).not.toContain("Fiesta");
    expect(state.calls).toEqual([]);
  });
  it("doesn't call a failed check another plan", async () => {
    state.feature = { data: null, error: { code: "57014" } };
    const html = await page("1,2");
    expect(html).toContain("No pudimos cargar la comparación");
    expect(html).not.toContain("compare-locked");
  });
});

describe("which cars", () => {
  it("only the account's saved or followed ones, in the address's order", async () => {
    const html = await page("1,2,999");
    expect(state.calls).toContainEqual(["user_listing_interactions", "eq", "user_id", "account"]);
    expect(state.calls).toContainEqual(["user_listing_interactions", "or", "saved.eq.true,status.in.(interested,contacted,visit_scheduled,purchased)"]);
    expect(state.calls).toContainEqual(["listings", "in", "id", [1, 2]]);
    expect(html.indexOf("Ford Fiesta SE 2014")).toBeLessThan(html.indexOf("Ford Fiesta 2013"));
    expect(html).toContain('href="/app/saved?autos=1,2"');
    // Two cars: one table for every screen, nobody to take out.
    expect(html).not.toContain("compare-pair");
    expect(html).not.toContain(">Quitar<");
  });
  it("asks for another one with fewer than two", async () => {
    state.rows.user_listing_interactions = [{ listing_id: 1 }];
    const html = await page("1,2");
    expect(html).toContain("Elegí al menos dos autos");
    expect(html).toContain('href="/app/saved?autos=1"');
    expect(await page()).toContain("Elegí al menos dos autos");
  });
  it("with three, two at a time on a phone, and each one can be taken out", async () => {
    state.rows.user_listing_interactions.push({ listing_id: 3 });
    state.rows.listings.push({ ...base, id: 3, year: 2016 });
    const html = await page("1,2,3");
    expect(html).toContain('aria-label="Primer auto"');
    expect(html).toContain('aria-label="Segundo auto"');
    expect(html).toContain('href="/app/saved/comparar?autos=1,3"');
  });
});

describe("what it says", () => {
  it("the same numbers as the cards and the listing page", async () => {
    const html = await page("1,2");
    expect(rowText(html, "price")).toMatch(/USD 1\.000 de diferencia\|USD 6\.900\|ARS 13\.000\.000\|≈ USD 7\.900/);
    expect(rowText(html, "gap")).toMatch(/USD 1\.200 debajo\|-15%\|En línea/);
    expect(rowText(html, "cost")).toMatch(/USD 7\.200 – 7\.400\|\(ARS 12\.276\.000 – 12\.617\.000\)\|Sin datos suficientes/);
    expect(rowText(html, "drops")).toMatch(/2 bajas · -USD 900 \(-11,5%\) desde el 0?1\/12\|Sin bajas desde que lo vemos/);
    expect(rowText(html, "age")).toContain("Publicado hace 12 días");
    // Warnings first, and a car with nothing to check says so.
    expect(rowText(html, "flags")).toMatch(/Muy por debajo de lo publicado\.\|Preguntá cuántos dueños tuvo\.\|Nada puntual para verificar/);
  });
  it("says «No lo informa» for what the ad leaves out, and marks what is the same", async () => {
    const html = await page("1,2");
    expect(rowText(html, "km")).toMatch(/98\.000 km\|No lo informa/);
    expect(rowText(html, "km")).not.toContain("de diferencia");
    expect(rowText(html, "trim")).toMatch(/SE\|No lo informa/);
    expect(rowText(html, "fuel")).toMatch(/Combustible\|Igual\|Nafta\|Nafta/);
    expect(html).toMatch(/data-row="fuel" data-same="true"/);
  });
  it("no score and no winner", async () => {
    expect((await page("1,2")).replace(/<[^>]+>/g, " ")).not.toMatch(/Opportunity|oportunidad|puntaje|mejor|gana/i);
  });
  it("a car that is gone keeps its data, without an offer to compare", async () => {
    state.rows.listings = [{ ...base, id: 1, status: "gone" }, { ...base, id: 2 }];
    const html = await page("1,2");
    expect(rowText(html, "gap")).toMatch(/Ya no está disponible\|USD 1\.000 debajo/);
    expect(rowText(html, "price")).toContain("el último que vimos");
  });
  it("never subtracts an installment, nor reads drops of a price that isn't the published one", async () => {
    state.rows.listings = [{ ...base, id: 1, price: 500, price_usd: 500, price_partial: true }, { ...base, id: 2, price_source: "description" }];
    const html = await page("1,2");
    expect(rowText(html, "price")).toContain("parece un anticipo o una cuota");
    expect(rowText(html, "price")).not.toContain("de diferencia");
    expect(rowText(html, "drops")).toMatch(/Sin datos suficientes\|Sin datos suficientes/);
  });
  it("without a match, says there is no data instead of nothing to check", async () => {
    state.rows.matches = [];
    const html = await page("1,2");
    expect(rowText(html, "flags")).toMatch(/Sin datos suficientes\|Sin datos suficientes/);
    expect(rowText(html, "gap")).toMatch(/Sin datos suficientes\|Sin datos suficientes/);
  });
});
