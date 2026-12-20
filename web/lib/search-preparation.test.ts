import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({ profile: {} as Record<string, unknown>, results: [] as Record<string, unknown>[],
  preview: null as unknown, previewArgs: [] as unknown[],
  collectionState: "done" as "done" | "loading" | "waiting" | "failed" | "unknown" }));
// PAR-01: the cards' total cost line has its own tests (lib/cost-estimate.test.ts).
// An async server component (it reads the profile): these pages render synchronously here.
vi.mock("@/components/app/phone-ask", () => ({ PhoneAsk: () => null }));
vi.mock("@/lib/cost-estimate-data", () => ({ costLinesFor: async () => new Map() }));
vi.mock("@/lib/margin-data", () => ({ marginAccess: async () => null, marginLinesFor: async () => new Map(), marginTeasersFor: async () => new Set() }));
vi.mock("@/lib/search-collection-server", () => ({ loadSearchCollection: async (profile: { enabled: boolean }, _userId: string,
  sources: { id: string; name: string; enabled: boolean }[]) => sources.map((source) => ({
    ...source, collectionState: profile.enabled ? state.collectionState : "paused",
  })) }));
vi.mock("@/components/app/auto-refresh", () => ({ AutoRefresh: ({ every = 3000 }: { every?: number }) => createElement("span", { "data-refresh-every": every }) }));
vi.mock("@/lib/auth", () => ({ requireUser: vi.fn().mockResolvedValue({ id: "user" }) }));
vi.mock("@/lib/config", () => ({ webConfig: async () => ({ zoneNotice: { enabled: true } }) }));
vi.mock("@/components/app/free-result-limit", () => ({ FreeResultLimit: () => null }));
vi.mock("@/components/app/trial-hidden-offer", () => ({ TrialHiddenOffer: () => null, TrialHiddenCard: () => null }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }), notFound: () => { throw Error("not-found"); } }));
// The low-results bot imports the searches' server actions, which are server-only.
vi.mock("@/components/app/low-results-notice", () => ({ LowResultsNotice: () => null }));
// Aviso de zona: its own page test (lib/zone-notice-page.test.ts).
vi.mock("@/lib/zone-notice-server", () => ({ allCount: () => null, dismissedZones: async () => [], zoneNotice: async () => ({ state: "none" }) }));
vi.mock("@/components/app/phone-form", () => ({ PhonePrompt: () => createElement("aside", { "data-phone-prompt": true }) }));
vi.mock("@/components/app/zone-notice", () => ({ ZoneNoticePanel: () => null }));
vi.mock("@/components/app/search-actions", () => ({ FrequencySelect: () => null, PauseButton: () => null }));
vi.mock("@/components/app/sort-select", () => ({ SortSelect: () => null }));
vi.mock("@/components/app/pro-cta", () => ({ ProBanner: () => null, VisibleResultsReport: () => null }));
// Valor justo §6.3: it imports the searches' server actions, which are server-only.
vi.mock("@/components/app/results-viewed-report", () => ({ ResultsViewedReport: () => null }));
// search_preparation_viewed: the reporter imports server actions; here, what the page hands it.
vi.mock("@/components/app/preparation-viewed-report", () => ({
  PreparationViewedReport: ({ profileId, matching, shown }: { profileId: number; matching: number | null; shown: number }) =>
    createElement("span", { "data-preparation-viewed": `${profileId}:${matching}:${shown}` }),
}));
// The expiry panel starts a payment: server actions; its own test is lib/expired-missed.test.ts.
vi.mock("@/components/app/expired-missed", () => ({ ExpiredMissed: () => null }));
vi.mock("@/components/app/listing-card", () => ({
  LISTING_ROWS: "listings",
  ListingCard: ({ card }: { card: { listing_id: number } }) => createElement("article", null, `Publicación ${card.listing_id}`),
}));
vi.mock("@/lib/supabase/server", () => ({
  createClient: async () => ({
    from: (table: string) => {
      const builder = {
        select: () => builder,
        eq: () => builder,
        order: () => builder,
        maybeSingle: async () => ({ data: state.profile }),
        then: (resolve: (value: unknown) => unknown) => Promise.resolve({ data: table === "sources"
          ? [{ id: "mercadolibre", name: "MercadoLibre", enabled: true }]
          : [state.profile] }).then(resolve),
      };
      return builder;
    },
    rpc: async (name: string, args?: unknown) => ({ data: name === "search_results" ? state.results
      : name === "preview_search" ? (state.previewArgs.push(args), state.preview)
      : name === "search_result_counts" ? [{ all_count: state.results.length }]
      : name === "dashboard_summary" ? [{ profile_id: 1, name: "Mi Fiesta", filters: {}, enabled: state.profile.enabled,
          pending: !state.profile.bootstrapped_at || Boolean(state.profile.rematch_requested_at), new_this_week: 0, opportunities_this_week: 0 }]
      : null }),
  }),
}));

import SearchResultsPage from "@/app/app/searches/[id]/page";
import Dashboard from "@/app/app/page";
import { SearchPreparation } from "@/components/app/search-preparation";
import { cleanPreparationViewed } from "@/lib/search-preparation";

const now = Date.parse("2026-10-06T15:00:00Z");
beforeEach(() => {
  state.profile = { id: 1, user_id: "user", name: "Mi Fiesta", filters: {}, enabled: true, radius_km: 30,
    created_at: new Date(now - 30_000).toISOString(), bootstrapped_at: null, rematch_requested_at: null };
  state.results = [];
  state.collectionState = "done";
  state.preview = null;
  state.previewArgs = [];
});

async function resultsHtml() {
  return renderToStaticMarkup(await SearchResultsPage({ params: Promise.resolve({ id: "1" }), searchParams: Promise.resolve({}) }));
}

describe("first search preparation", () => {
  it("keeps polling and avoids an empty result while a platform is still collecting after backfill", async () => {
    state.profile.bootstrapped_at = new Date(now).toISOString();
    state.collectionState = "loading";
    const html = await resultsHtml();
    expect(html).toContain('data-collection-state="loading"');
    expect(html).toContain('data-testid="search-preparation"');
    expect(html).toContain('data-refresh-every="3000"');
    expect(html).not.toContain("Todavía no hay publicaciones");
    state.collectionState = "done";
    const completed = await resultsHtml();
    expect(completed).toContain('data-collection-state="idle"');
    expect(completed).not.toContain("data-refresh-every");
    expect(completed).not.toContain('data-testid="search-preparation"');
  });
  it("keeps retrying failed collection while showing only an inactive tick", async () => {
    state.profile.bootstrapped_at = new Date(now).toISOString();
    state.collectionState = "failed";
    const html = await resultsHtml();
    expect(html).toContain('data-refresh-every="10000"');
    expect(html).toContain('data-collection-state="idle"');
    expect(html).not.toContain('data-collection-state="failed"');
    expect(html).not.toContain("No se pudo completar la recolección");
    expect(html).not.toContain('data-testid="search-preparation"');
  });
  it("shows the saved criteria and source catalog below the search title", async () => {
    state.profile.filters = { year_min: 2016, year_max: 2018, transmission: "manual" };
    const html = await resultsHtml();
    expect(html).toContain('data-testid="search-criteria"');
    expect(html).toContain("2016–2018");
    expect(html).toContain("Manual");
    expect(html).toContain("MercadoLibre");
    expect(html.indexOf("Mi Fiesta")).toBeLessThan(html.indexOf('data-testid="search-criteria"'));
    expect(html.indexOf('data-testid="search-criteria"')).toBeLessThan(html.indexOf('data-testid="search-preparation"'));
  });
  it("explains the wait briefly and hides zero-result controls before the first pass completes", async () => {
    const html = await resultsHtml();
    expect(html).toContain("Cargando…");
    expect(html).toContain('disabled=""');
    expect(html).toContain("Tu búsqueda ya está vigilando");
    expect(html).toContain("al menos 2 minutos");
    expect(html).toContain("esta página se actualiza sola");
    expect(html).not.toContain("Tiempo transcurrido");
    expect(html).not.toContain("No hay publicaciones");
    expect(html).not.toContain('data-testid="result-filters"');
    expect(html).not.toContain("Buscando…");
  });
  it("says how many published listings already match while the first pass runs, and reports the wait", async () => {
    state.profile = { ...state.profile, filters: { make: "Ford", model: "Fiesta" }, origin_lat: -34.6, origin_lon: -58.4 };
    state.preview = { count: 1234, sample: [] };
    const html = await resultsHtml();
    expect(html).toContain('data-testid="preparation-matching"');
    expect(html).toContain("1.234 publicaciones que coinciden");
    expect(html).toContain("uno o dos minutos");
    expect(html).not.toContain("al menos 2 minutos");
    expect(html).toContain('data-preparation-viewed="1:1234:0"');
    expect(state.previewArgs).toEqual([{ p_filters: { make: "Ford", model: "Fiesta" }, p_origin_lat: -34.6, p_origin_lon: -58.4, p_radius_km: 30 }]);
  });
  it("keeps the text without a number when the count fails or finds nothing, and still reports the wait", async () => {
    for (const preview of [null, { count: 0 }, { count: "x" }]) {
      state.preview = preview;
      const html = await resultsHtml();
      expect(html).not.toContain('data-testid="preparation-matching"');
      expect(html).toContain("al menos 2 minutos");
      expect(html).toContain('data-preparation-viewed="1:null:0"');
    }
  });
  it("asks for no count when edited filters are being recalculated, or once the search is ready", async () => {
    state.preview = { count: 9 };
    state.profile.bootstrapped_at = new Date(now - 86_400_000).toISOString();
    state.profile.rematch_requested_at = new Date(now - 20_000).toISOString();
    state.results = [{ listing_id: 1 }];
    const again = await resultsHtml();
    expect(again).toContain('data-preparation-viewed="1:null:1"');
    expect(again).not.toContain('data-testid="preparation-matching"');
    state.profile.rematch_requested_at = null;
    const ready = await resultsHtml();
    expect(ready).not.toContain("data-preparation-viewed");
    expect(state.previewArgs).toEqual([]);
  });
  it("shows a true empty result only after processing finishes", async () => {
    state.profile.bootstrapped_at = new Date(now).toISOString();
    const html = await resultsHtml();
    expect(html).not.toContain('data-testid="search-preparation"');
    expect(html).toContain("Todavía no hay publicaciones que coincidan");
    expect(html).toContain('data-testid="result-filters"');
  });
  it("keeps the same compact loading state when returning after a long wait", async () => {
    state.profile.created_at = new Date(now - 6 * 60_000).toISOString();
    const html = await resultsHtml();
    expect(html).toContain("Cargando…");
    expect(html).not.toContain("más tiempo del esperado");
    expect(html).not.toContain("6:00");
    expect(html).not.toContain("No hay publicaciones");
  });
  it("keeps previous results visible while recalculating edited filters", async () => {
    state.profile.bootstrapped_at = new Date(now - 86_400_000).toISOString();
    state.profile.created_at = new Date(now - 86_400_000).toISOString();
    state.profile.rematch_requested_at = new Date(now - 20_000).toISOString();
    state.results = [{ listing_id: 1 }];
    const html = await resultsHtml();
    expect(html).toContain("Cargando…");
    expect(html).toContain("Publicación 1");
    expect(html).not.toContain("0:20");
    expect(html).not.toContain("más tiempo del esperado");
  });
  it("does not promise active processing or keep polling a paused search", async () => {
    state.profile.enabled = false;
    const html = await resultsHtml();
    expect(html).toContain("Reanudá la búsqueda");
    expect(html).not.toContain('data-testid="search-preparation"');
    expect(html).not.toContain("Cargando…");
    expect(html).not.toContain("data-refresh-every");
  });
  it("shows pending status and an automatic refresh on the dashboard, including the assisted flow", async () => {
    const html = renderToStaticMarkup(await Dashboard());
    expect(html).toContain("Cargando…");
    expect(html).toContain('disabled=""');
    expect(html).not.toContain("minutos");
    expect(html).not.toContain('data-testid="dashboard-preparation"');
    expect(html).not.toContain("Todavía no hay oportunidades");
  });
  it("renders completed results as soon as the real completion flag arrives", async () => {
    state.profile.bootstrapped_at = new Date(now).toISOString();
    state.results = [{ listing_id: 1 }];
    const html = await resultsHtml();
    expect(html).toContain("Publicación 1");
    expect(html).not.toContain('data-testid="search-preparation"');
  });
});

it("tells a trial what it will get, and a used-up trial that nothing new will come (docs/PRUEBA_HONESTA.md)", () => {
  const trial = renderToStaticMarkup(SearchPreparation({ email: "a@b.com", trialEnds: "5 nov 2026" }));
  expect(trial).toContain("los mejores te llegan");
  expect(trial).toContain("en un resumen diario");
  expect(trial).not.toContain("cada auto nuevo");
  const full = renderToStaticMarkup(SearchPreparation({ email: "a@b.com", trialEnds: "5 nov 2026", trialFull: 50 }));
  expect(full).toContain("tu prueba ya usó sus 50 resultados, así que no vamos a avisarte de los autos nuevos.");
  expect(renderToStaticMarkup(SearchPreparation({ email: "a@b.com" }))).toContain("cada auto nuevo que encaje te llega");
  // A trial plan without immediate alerts: only the digest.
  const daily = renderToStaticMarkup(SearchPreparation({ email: "a@b.com", trialEnds: "5 nov 2026", immediate: false }));
  expect(daily).toContain("te llegan a <span");
  expect(daily).toContain("en un resumen diario");
  expect(daily).not.toContain("en el momento");
});
it("renders an accessible loading state with brief guidance and no timer", () => {
  const html = renderToStaticMarkup(createElement(SearchPreparation));
  expect(html).toContain('role="status"');
  expect(html).toContain('disabled=""');
  expect(html).toContain("motion-reduce:animate-none");
  expect(html).toContain("al menos 2 minutos");
  expect(html).not.toContain("Tiempo transcurrido");
  expect(html).not.toContain("Acá van a aparecer");
});

it("says one matching listing in the singular", () => {
  const html = renderToStaticMarkup(SearchPreparation({ matching: 1 }));
  expect(html).toContain("1 publicación que coincide");
  expect(html).toContain("La estamos revisando");
  expect(html).not.toContain("publicaciones");
});

describe("search_preparation_viewed's check", () => {
  it("takes a search id, a count or none, and the cards shown; nothing else", () => {
    expect(cleanPreparationViewed(7, 120, 0)).toEqual({ profileId: 7, matching: 120, shown: 0 });
    expect(cleanPreparationViewed(7, null, 3)).toEqual({ profileId: 7, matching: null, shown: 3 });
    for (const bad of [[0, 1, 0], [1.5, 1, 0], ["7", 1, 0], [7, -1, 0], [7, 1.5, 0], [7, 100_001, 0], [7, undefined, 0], [7, 1, -1], [7, 1, "0"]]) {
      expect(cleanPreparationViewed(bad[0], bad[1], bad[2])).toBeNull();
    }
  });
});
