import { NextRequest } from "next/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

// Oferta en el momento, pieza B and the pass button: /r/<id> with the switch on and off.
type Row = Record<string, unknown>;
const m = vi.hoisted(() => ({
  tables: {} as Record<string, Row[]>, claims: null as Row | null, switches: null as Row | null,
  rpc: vi.fn(), inserts: [] as Row[],
}));
vi.mock("server-only", () => ({}));
vi.mock("@/lib/supabase/admin", () => ({
  createAdminClient: () => ({
    rpc: m.rpc,
    from: (table: string) => {
      const filters: [string, unknown][] = [];
      const query = {
        select: () => query,
        eq: (column: string, value: unknown) => (filters.push([column, value]), query),
        maybeSingle: async () => ({ data: (m.tables[table] ?? []).find((row) => filters.every(([key, value]) => row[key] === value)) ?? null, error: null }),
        insert: async (row: Row) => (m.inserts.push({ table, ...row }), { error: null }),
      };
      return query;
    },
  }),
}));
vi.mock("@/lib/supabase/server", () => ({ createClient: async () => ({
  auth: { getClaims: async () => ({ data: m.claims ? { claims: m.claims } : null }) },
}) }));
vi.mock("@/lib/config", () => ({ webConfig: async () => ({ inMomentOffer: m.switches }) }));
vi.mock("@/lib/origin", () => ({ requestOrigin: () => SITE }));

import * as alerts from "@/app/r/[notificationId]/route";

const SITE = "https://www.eseauto.com.ar";
const OWNER = "8d3a7c4e-1f2b-4c5d-9e6f-0a1b2c3d4e5f";
const SOURCE = "https://auto.mercadolibre.com.ar/MLA-1_JM";
const OFFER = { plan: "pass_7", amount: 5000, currency: "ARS", days: 7 };

function open(query: string, { method = "GET", preview = false }: { method?: "GET" | "HEAD"; preview?: boolean } = {}) {
  const request = new NextRequest(`${SITE}/r/42?${query}`, { method, headers: { "user-agent": preview ? "WhatsApp/2.23" : "Mozilla/5.0 (iPhone)" } });
  return alerts[method](request, { params: Promise.resolve({ notificationId: "42" }) });
}
const tracked = () => m.rpc.mock.calls.filter(([name]) => name === "track_notification_click");
const events = () => m.inserts.filter((row) => row.table === "events").map((row) => [row.name, (row.props as Row).piece]);

beforeEach(() => {
  vi.resetAllMocks();
  m.claims = null;
  m.inserts = [];
  m.switches = { email: true, interstitial: true, detail_card: true };
  m.tables = {
    notifications: [{ id: 42, user_id: OWNER, kind: "new_match", listing_id: 501, payload: {
      profile_name: "Mi búsqueda secreta",
      listing: { make: "Ford", model: "Fiesta", year: 2017, price: 11000, currency: "USD", images: ["https://img.example/a.jpg"] },
      match: { score: 74, level: "good" } } }],
    listings: [{ id: 501, url: SOURCE, source: "mercadolibre", sources: { name: "Mercado Libre" } }],
    profiles: [{ id: OWNER, email_only: true, email: "ana@example.com" }],
  };
  m.rpc.mockImplementation(async (name: string) => name === "track_notification_click"
    ? { data: [{ listing_id: 501, url: SOURCE }], error: null }
    : name === "in_moment_offer" ? { data: OFFER, error: null } : { data: null, error: null });
});

describe("/r/<id> for an email-only account without a session", () => {
  it("switch on: the public page, the same click recorded, and its view", async () => {
    const response = await open("to=detail");
    expect(response.status).toBe(200);
    expect(response.headers.get("content-type")).toContain("text/html");
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(response.headers.get("set-cookie")).toBeNull();
    const html = await response.text();
    expect(html).toContain("Ford Fiesta 2017");
    expect(html).toContain("Ver en Mercado Libre");
    expect(html).toContain('href="/r/42?to=listing"');
    expect(html).toContain('href="/r/42?to=pass&amp;p=interstitial"');
    // Nothing of the account: a forwarded alert exposes nothing.
    expect(html).not.toContain("Mi búsqueda secreta");
    expect(html).not.toContain("ana@example.com");
    expect(tracked()).toHaveLength(1);
    expect(tracked()[0][1]).toMatchObject({ p_to: "detail" });
    expect(events()).toEqual([["in_moment_offer_viewed", "interstitial"]]);
  });

  it("switch off, a paid plan or a failed read: straight to the source, as before", async () => {
    m.switches = { email: true, interstitial: false, detail_card: true };
    expect((await open("to=detail")).headers.get("location")).toBe(SOURCE);
    expect(m.rpc.mock.calls.map(([name]) => name)).toEqual(["track_notification_click"]);
    m.switches = { email: true, interstitial: true, detail_card: true };
    m.rpc.mockImplementation(async (name: string) => name === "track_notification_click"
      ? { data: [{ listing_id: 501, url: SOURCE }], error: null } : { data: null, error: null });
    expect((await open("to=detail")).headers.get("location")).toBe(SOURCE);
    m.rpc.mockImplementation(async (name: string) => name === "track_notification_click"
      ? { data: [{ listing_id: 501, url: SOURCE }], error: null } : { data: null, error: { message: "function does not exist" } });
    expect((await open("to=detail")).headers.get("location")).toBe(SOURCE);
    expect(events()).toEqual([]);
  });

  it("HEAD and link previews keep going to the source without recording anything", async () => {
    expect((await open("to=detail", { preview: true })).headers.get("location")).toBe(SOURCE);
    expect((await open("to=detail", { method: "HEAD" })).headers.get("location")).toBe(SOURCE);
    expect(tracked()).toHaveLength(0);
    expect(events()).toEqual([]);
  });

  it("a signed-in browser goes to the detail page, never the interstitial", async () => {
    m.claims = { sub: OWNER };
    expect((await open("to=detail")).headers.get("location")).toBe(`${SITE}/app/listings/501?n=42`);
    expect(events()).toEqual([]);
  });
});

describe("/r/<id>?to=pass", () => {
  it("records the click with its piece and leads to the pass's checkout", async () => {
    for (const piece of ["email", "interstitial"]) {
      const response = await open(`to=pass&p=${piece}`);
      expect(response.status).toBe(302);
      expect(response.headers.get("location")).toBe(`${SITE}/app/cuenta?next=%2Fapp%2Fpro%3Fplan%3Dpass_7`);
    }
    expect(tracked().map(([, args]) => args.p_to)).toEqual(["pass", "pass"]);
    expect(events()).toEqual([["in_moment_offer_clicked", "email"], ["in_moment_offer_clicked", "interstitial"]]);
  });

  it("works with the switches off (links already sent) and counts no preview", async () => {
    m.switches = null;
    expect((await open("to=pass&p=email", { preview: true })).headers.get("location")).toBe(`${SITE}/app/cuenta?next=%2Fapp%2Fpro%3Fplan%3Dpass_7`);
    expect(tracked()).toHaveLength(0);
    expect(events()).toEqual([]);
  });
});
