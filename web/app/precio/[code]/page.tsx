import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { PriceChange, PriceHistory } from "@/components/app/price-history";
import { PriceCheckCta, PriceCheckOutbound, PriceCheckTracker } from "@/components/price-check/price-check-client";
import { PriceVerdict } from "@/components/price-verdict";
import { SiteFooter } from "@/components/site-footer";
import { SiteHeader } from "@/components/site-header";
import { webConfig } from "@/lib/config";
import { ageLine, km, money, vehicle } from "@/lib/format";
import { publishedIsPartial } from "@/lib/price";
import { PRICE_CHECK_COPY, PRICE_CHECK_PATH, priceCheckPrompt, priceCheckSummary, pricePoints, publicPriceGap } from "@/lib/price-check";
import { priceCheckData } from "@/lib/price-check-server";

// The switch, the listing's state and its price change at any time: never cached.
export const dynamic = "force-dynamic";

const WRAP = "mx-auto w-full max-w-3xl px-4 sm:px-6";

export async function generateMetadata({ params }: PageProps<"/precio/[code]">): Promise<Metadata> {
  const { code } = await params;
  const data = await priceCheckData(code);
  if (!data) return { title: "No encontramos este auto", robots: { index: false, follow: false } };
  const cfg = await webConfig();
  const title = `${vehicle(data.listing)}: ${PRICE_CHECK_COPY.eyebrow.toLowerCase()}`;
  const description = priceCheckSummary(data.listing, data.comparables, cfg.minComparables, cfg.priceCheck.maxGapPct) ?? PRICE_CHECK_COPY.ogLine;
  return {
    title,
    description,
    robots: { index: false, follow: false },
    // Without its own openGraph the page shows the site's title under the car's
    // picture when the link is shared. The picture comes from ./opengraph-image.tsx.
    openGraph: { type: "website", locale: "es_AR", siteName: "eseauto.com.ar", title, description, url: `${PRICE_CHECK_PATH}/${code}` },
    twitter: { card: "summary_large_image", title, description },
  };
}

export default async function PriceCheckPage({ params }: PageProps<"/precio/[code]">) {
  const { code } = await params;
  const data = await priceCheckData(code);
  if (!data) notFound();
  const cfg = await webConfig();
  const { listing, comparables } = data;
  const gone = listing.status !== "active";
  const partial = publishedIsPartial(listing);
  const name = vehicle(listing);
  const points = pricePoints(data.snapshots);
  const showHistory = points.length >= 2 && !partial;
  // A reference we don't trust (one cloned listing dominating comparables()) is not stated in public.
  const unreliable = !gone && publicPriceGap(listing, comparables, cfg.minComparables, cfg.priceCheck.maxGapPct).unreliable;
  const prompt = priceCheckPrompt(listing, { yearTol: cfg.comparables.yearTol, partial });
  const facts = [km(listing.mileage_km), listing.price != null ? money(listing.price, listing.currency) : null, listing.location_text].filter(Boolean);

  return (
    <div className="flex min-h-dvh flex-col">
      <SiteHeader signedIn={false} page="precio" />
      <main className="flex-1 pt-3 pb-16 md:pt-8">
        <PriceCheckTracker listingId={listing.id} />
        <div className={`${WRAP} space-y-8`}>
          <header className="border-b-2 border-foreground pb-4">
            <p className="text-[12.5px] font-bold tracking-[0.1em] text-muted-foreground uppercase">{PRICE_CHECK_COPY.eyebrow}</p>
            <h1 data-testid="price-check-title" className="type-display mt-1.5 text-[2.1rem] leading-[1.02] text-balance md:text-5xl">
              {name}
            </h1>
            <p className="mt-3 text-[15px]">{facts.join(" · ")}</p>
            <p data-testid="price-check-age" className="mt-1 text-sm text-muted-foreground">
              {[ageLine(listing), listing.source_name].filter(Boolean).join(" · ")}
            </p>
          </header>

          {gone ? (
            <section data-testid="price-check-gone" className="rounded-lg bg-muted p-4">
              <p className="text-lg font-semibold">{PRICE_CHECK_COPY.gone}</p>
              <p className="mt-1 text-[15px] text-muted-foreground">{PRICE_CHECK_COPY.goneLine}</p>
            </section>
          ) : (
            <section aria-labelledby="price-check-compare">
              <h2 id="price-check-compare" className="type-heading text-lg">{PRICE_CHECK_COPY.compareTitle}</h2>
              {data.throttled ? (
                <div data-testid="price-analysis">
                  <p data-testid="price-check-busy" className="mt-3 rounded-lg bg-muted p-4 text-[15px]">{PRICE_CHECK_COPY.busy}</p>
                </div>
              ) : unreliable ? (
                <div data-testid="price-analysis">
                  <p data-testid="price-check-unreliable" className="mt-3 rounded-lg bg-muted p-4 text-[15px]">{PRICE_CHECK_COPY.unreliable}</p>
                </div>
              ) : (
              <PriceVerdict
                listing={{ ...listing, price_partial: partial }}
                sourceName={listing.source_name}
                refs={comparables}
                minN={cfg.minComparables}
                window={cfg.comparables}
                publicPage
              />
              )}
            </section>
          )}

          {showHistory ? (
            <section aria-labelledby="price-check-history" data-testid="price-check-history">
              <h2 id="price-check-history" className="type-heading text-lg">{PRICE_CHECK_COPY.historyTitle}</h2>
              <div className="mt-2">
                <PriceChange points={points} />
                <PriceHistory points={points} />
              </div>
            </section>
          ) : null}

          <section id="crear-busqueda" aria-labelledby="price-check-cta" className="scroll-mt-6 rounded-md border-2 border-foreground p-4 sm:p-6">
            <h2 id="price-check-cta" className="type-display text-[1.6rem] leading-tight text-balance">{PRICE_CHECK_COPY.ctaTitle}</h2>
            <p className="mt-2 text-[15px] text-muted-foreground">{PRICE_CHECK_COPY.ctaText}</p>
            <PriceCheckCta listingId={listing.id} prompt={prompt ?? ""} />
          </section>

          {!gone ? (
            <p>
              <PriceCheckOutbound
                listingId={listing.id}
                href={listing.url}
                label={PRICE_CHECK_COPY.outbound.replace("{source}", listing.source_name)}
              />
            </p>
          ) : null}

          <p className="text-sm text-muted-foreground">{PRICE_CHECK_COPY.method}</p>
        </div>
      </main>
      <SiteFooter />
    </div>
  );
}
