import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, expect, it, vi } from "vitest";

type Call = [table: string, method: string, ...args: unknown[]];
const state = vi.hoisted(() => ({
  calls: [] as Call[],
  interactions: [] as Record<string, unknown>[],
  listings: [] as Record<string, unknown>[],
  matches: [] as Record<string, unknown>[],
  profile: { seller_filter_access: false } as Record<string, unknown>,
  canCompare: null as boolean | null,
}));
// PAR-01: the cards' total cost line has its own tests (lib/cost-estimate.test.ts).
// An async server component (it reads the profile): these pages render synchronously here.
vi.mock("@/components/app/phone-ask", () => ({ PhoneAsk: () => null }));
vi.mock("@/lib/cost-estimate-data", () => ({ costLinesFor: async () => new Map() }));
vi.mock("@/lib/margin-data", () => ({ marginAccess: async () => null, marginLinesFor: async () => new Map(), marginTeasersFor: async () => new Set() }));
vi.mock("@/lib/auth", () => ({ requireUser: async () => ({ id: "account" }) }));
vi.mock("@/lib/dealer-server", () => ({ dealerBadges: vi.fn(async () => new Map()) }));
vi.mock("@/lib/config", async () => {
  const { DEFAULT_PLAN_LIMITS } = await import("@/lib/pro");
  return { webConfig: async () => ({ watchlistStaleDays: 30, planLimits: DEFAULT_PLAN_LIMITS }) };
});
vi.mock("@/app/app/listings/actions", () => ({ setStatus: vi.fn(), setSaved: vi.fn(), recordPurchase: vi.fn() }));
vi.mock("@/lib/supabase/server", () => ({
  createClient: async () => ({
    rpc: async () => ({ data: state.canCompare }),
    from: (table: string) => {
      const rows = () =>
        table === "user_listing_interactions" ? state.interactions : table === "listings" ? state.listings
          : table === "matches" ? state.matches : table === "profiles" ? state.profile : [];
      const builder: Record<string, unknown> = new Proxy({}, {
        get: (_target, method: string) =>
          method === "then"
            ? (resolve: (value: unknown) => void) => resolve({ data: rows() })
            : (...args: unknown[]) => {
                state.calls.push([table, method, ...args]);
                return builder;
              },
      });
      return builder;
    },
  }),
}));

import SavedPage from "@/app/app/saved/page";

const listing = {
  id: 5, title: "Ford Fiesta", make: "Ford", model: "Fiesta", trim: null, year: 2018, price: 9000, currency: "USD",
  price_usd: 9000, mileage_km: 80000, location_text: "Rosario", published_at: null, first_seen_at: new Date().toISOString(),
  images: [], status: "active", probable_repost_of: null, body_type: null,
};

beforeEach(() => {
  state.calls = [];
  state.interactions = [{ listing_id: 5, status: "contacted", saved: false, note: "Llamé\nel martes <b>", updated_at: "2026-10-28" }];
  state.listings = [listing];
  state.matches = [];
  state.profile = { seller_filter_access: false };
  state.canCompare = null;
});

async function render(e?: string, autos?: string) {
  return renderToStaticMarkup(await SavedPage({ params: Promise.resolve({}), searchParams: Promise.resolve({ ...(e ? { e } : {}), ...(autos ? { autos } : {}) }) }));
}
const interactionCalls = () => state.calls.filter((c) => c[0] === "user_listing_interactions");

it("lists saved and followed listings, purchased included, without reading the note (X-01, Juan 02/11)", async () => {
  await render();
  const calls = interactionCalls();
  expect(calls.find((c) => c[1] === "select")?.[2]).not.toMatch(/\bnote\b/);
  expect(calls).toContainEqual(["user_listing_interactions", "or", "saved.eq.true,status.in.(interested,contacted,visit_scheduled,purchased)"]);
  expect(calls.some((c) => c[1] === "eq")).toBe(false);
});

it.each(["contacted", "visit_scheduled", "purchased"])("filters by status with ?e=%s", async (e) => {
  await render(e);
  const calls = interactionCalls();
  expect(calls).toContainEqual(["user_listing_interactions", "eq", "status", e]);
  expect(calls.some((c) => c[1] === "or")).toBe(false);
});

it("falls back to Todos on an unknown ?e=", async () => {
  const html = await render("interested");
  expect(interactionCalls().some((c) => c[1] === "eq")).toBe(false);
  expect(html).toMatch(/<a[^>]*aria-current="page"[^>]*>Todos<\/a>/);
});

it("draws the filter pills with the active one marked", async () => {
  const html = await render("visit_scheduled");
  for (const label of ["Todos", "Contactados", "Visita agendada", "Comprados"]) expect(html).toContain(`>${label}</a>`);
  expect(html).toMatch(/<a[^>]*aria-current="page"[^>]*>Visita agendada<\/a>/);
  expect(html.match(/aria-current="page"/g)).toHaveLength(1);
});

it("shows each card's status and a compact status select, never a note", async () => {
  const html = await render();
  expect(html).toContain(">Contactado</span>");
  expect(html).not.toContain("card-note");
  expect(html).not.toContain("Llamé");
  expect(html).toMatch(/<div[^>]*class="[^"]*relative z-10[^"]*"[^>]*>[\s\S]*?<select[^>]*aria-label="Estado"/);
});

it("says what an empty filter means, without the first-time screen", async () => {
  state.interactions = [];
  const html = await render("contacted");
  expect(html).toContain("No marcaste publicaciones como contactadas.");
  expect(html).not.toContain("Todavía no guardaste publicaciones");
  expect(await render()).toContain("Todavía no guardaste publicaciones");
});

it("says «vendedor sin dato» when the best match's strict filter didn't know the seller (PRO-01, option C)", async () => {
  state.profile = { seller_filter_access: true };
  state.matches = [{ listing_id: 5, search_profile_id: 1, score: 70, level: "good",
                     search_profiles: { name: "Fiesta", filters: { seller_types: ["private"] } },
                     match_reasons: { seller: { result: "unknown", detail: "la publicación no lo informa", kind: "hard" } } }];
  const html = await render();
  expect(state.calls.find((c) => c[0] === "matches" && c[1] === "select")?.[2]).toContain("match_reasons");
  expect(state.calls.find((c) => c[0] === "matches" && c[1] === "select")?.[2]).toContain("filters");
  expect(html).toContain('data-testid="card-seller-unknown"');
  state.matches = [{ ...state.matches[0], match_reasons: { seller_type: { result: "unknown", detail: "x", kind: "soft" } } }];
  expect(await render()).not.toContain("card-seller-unknown");
});

it("not once the strict filter stopped applying: stale reasons of a sold listing after a downgrade (PRO-01, option C)", async () => {
  state.listings = [{ ...listing, status: "gone" }];
  const stale = { listing_id: 5, search_profile_id: 1, score: 70, level: "good",
                  search_profiles: { name: "Fiesta", filters: { seller_types: ["private"] } },
                  match_reasons: { seller: { result: "unknown", detail: "la publicación no lo informa", kind: "hard" } } };
  state.matches = [stale];
  state.profile = { seller_filter_access: false };                 // Pro expired
  expect(await render()).not.toContain("card-seller-unknown");
  state.profile = { seller_filter_access: true };
  state.matches = [{ ...stale, search_profiles: { name: "Fiesta", filters: {} } }];   // seller_types removed
  expect(await render()).not.toContain("card-seller-unknown");
});

// TPA-13: ticking saved cars to see them side by side (lib/compare-page.test.ts has the page).
function saved(...listings: { id: number; status?: string }[]) {
  state.listings = listings.map((l) => ({ ...listing, ...l }));
  state.interactions = listings.map((l) => ({ listing_id: l.id, status: "interested", saved: true, updated_at: "2026-10-28" }));
}

it("offers to compare only with the plan's key and two cars still published", async () => {
  state.canCompare = true;
  expect(await render()).not.toContain('role="checkbox"');
  saved({ id: 5 }, { id: 6, status: "gone" });
  expect(await render()).not.toContain('role="checkbox"');
  saved({ id: 5 }, { id: 6 }, { id: 7, status: "gone" });
  const html = await render();
  expect(html.match(/role="checkbox"/g)).toHaveLength(2);
  expect(html).not.toContain("compare-bar");
  expect(html).not.toContain("compare-locked");
});

it("comes back from the comparison with the same cars ticked, and none that isn't there", async () => {
  state.canCompare = true;
  saved({ id: 5 }, { id: 6 }, { id: 7, status: "gone" });
  const html = await render(undefined, "6,5,7,999");
  expect(html.match(/aria-checked="true"/g)).toHaveLength(2);
  expect(html).toContain("2 de 4 elegidos");
  expect(html).toContain('href="/app/saved/comparar?autos=6,5"');
  const one = await render(undefined, "5");
  expect(one).toContain("Elegí otro para comparar");
  expect(one).not.toContain("/app/saved/comparar");
});

it("tells a plan without it once there are two to compare, and says nothing when the check failed", async () => {
  state.canCompare = false;
  expect(await render()).not.toContain("compare-locked");
  saved({ id: 5 }, { id: 6 });
  const html = await render();
  expect(html).toContain("Disponible con Particular y Pro.");
  expect(html).not.toContain('role="checkbox"');
  state.canCompare = null;
  expect(await render()).not.toContain("compare-locked");
});
