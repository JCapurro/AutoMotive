import { beforeEach, describe, expect, it, vi } from "vitest";

// The link preview (WhatsApp, X) reads og:* and twitter:*: without them the
// layout's site-wide title showed under the car's picture.
const m = vi.hoisted(() => ({ priceCheckData: vi.fn(), priceLookupOn: vi.fn() }));
vi.mock("server-only", () => ({}));
vi.mock("@/lib/price-check-server", () => ({ priceCheckData: m.priceCheckData }));
vi.mock("@/lib/price-lookup-server", () => ({ priceLookupOn: m.priceLookupOn }));
vi.mock("@/lib/config", () => ({ webConfig: async () => ({ minComparables: 5, priceCheck: { maxGapPct: 40 } }) }));
vi.mock("@/lib/supabase/admin", () => ({ createAdminClient: () => ({}) }));
vi.mock("@/lib/catalog", () => ({ loadCatalog: async () => [] }));

import { generateMetadata as listingMetadata } from "@/app/precio/[code]/page";
import { generateMetadata as lookupMetadata } from "@/app/precio/page";
import { PRICE_CHECK_COPY } from "@/lib/price-check";
import { PRICE_LOOKUP_COPY } from "@/lib/price-lookup";

const listing = {
  id: 1, title: "Ford Fiesta Titanium 2017", make: "Ford", model: "Fiesta", trim: "Titanium", year: 2017, mileage_km: 80000,
  transmission: null, price: 10000, currency: "USD", price_usd: 10000, price_partial: false, description_facts: null,
  location_text: null, source: "example", source_name: "Example", url: "https://example.test/1", status: "active" as const,
  published_at: null, first_seen_at: null,
};
const props = (code: string) => ({ params: Promise.resolve({ code }) }) as unknown as Parameters<typeof listingMetadata>[0];

beforeEach(() => {
  vi.resetAllMocks();
  m.priceLookupOn.mockResolvedValue(true);
});

describe("/precio/<código>", () => {
  it("shares the car's title and summary, not the site's", async () => {
    m.priceCheckData.mockResolvedValue({ listing: { ...listing, status: "gone" }, comparables: null, snapshots: [], throttled: false });
    const meta = await listingMetadata(props("1-abc"));
    const title = `Ford Fiesta Titanium 2017: ${PRICE_CHECK_COPY.eyebrow.toLowerCase()}`;
    expect(meta.title).toBe(title);
    expect(meta.description).toBe(PRICE_CHECK_COPY.gone);
    expect(meta.openGraph).toMatchObject({
      type: "website", locale: "es_AR", siteName: "eseauto.com.ar", title, description: PRICE_CHECK_COPY.gone, url: "/precio/1-abc",
    });
    // The picture comes from the route's opengraph-image file: none named here.
    expect(meta.openGraph).not.toHaveProperty("images");
    expect(meta.twitter).toMatchObject({ card: "summary_large_image", title, description: PRICE_CHECK_COPY.gone });
  });

  it("falls back to the same line as the description when there is no summary", async () => {
    m.priceCheckData.mockResolvedValue({ listing, comparables: null, snapshots: [], throttled: false });
    const meta = await listingMetadata(props("1-abc"));
    expect(meta.description).toBe(PRICE_CHECK_COPY.ogLine);
    expect(meta.openGraph?.description).toBe(PRICE_CHECK_COPY.ogLine);
    expect(meta.twitter?.description).toBe(PRICE_CHECK_COPY.ogLine);
  });

  it("leaves «no encontramos este auto» as it was", async () => {
    m.priceCheckData.mockResolvedValue(null);
    expect(await listingMetadata(props("nope"))).toEqual({ title: "No encontramos este auto", robots: { index: false, follow: false } });
  });
});

describe("/precio", () => {
  it("shares the page's own title and description, with the site's picture", async () => {
    const meta = await lookupMetadata();
    const { title, metaDescription: description } = PRICE_LOOKUP_COPY;
    expect(meta.title).toBe(title);
    expect(meta.description).toBe(description);
    expect(meta.openGraph).toMatchObject({
      type: "website", locale: "es_AR", siteName: "eseauto.com.ar", title, description, url: "/precio", images: ["/opengraph-image"],
    });
    expect(meta.twitter).toMatchObject({ card: "summary_large_image", title, description });
  });

  it("leaves the switched-off page as it was", async () => {
    m.priceLookupOn.mockResolvedValue(false);
    expect(await lookupMetadata()).toEqual({ title: "No encontramos esta página", robots: { index: false, follow: false } });
  });
});
