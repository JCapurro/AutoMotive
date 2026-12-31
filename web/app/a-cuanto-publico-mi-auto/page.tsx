import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { SellerPrice } from "@/components/price-check/seller-price";
import { SiteFooter } from "@/components/site-footer";
import { SiteHeader } from "@/components/site-header";
import { loadCatalog } from "@/lib/catalog";
import { webConfig } from "@/lib/config";
import { PRICE_CHECK_COPY, PRICE_CHECK_PATH } from "@/lib/price-check";
import { priceLookupOn } from "@/lib/price-lookup-server";
import { SELLER_PRICE_COPY, SELLER_PRICE_PATH } from "@/lib/seller-price";
import { createAdminClient } from "@/lib/supabase/admin";

// Behind /precio's switches, which change without a deploy.
export const dynamic = "force-dynamic";

export async function generateMetadata(): Promise<Metadata> {
  if (!(await priceLookupOn())) return { title: "No encontramos esta página", robots: { index: false, follow: false } };
  const title = SELLER_PRICE_COPY.title;
  const description = SELLER_PRICE_COPY.metaDescription;
  return {
    title,
    description,
    alternates: { canonical: SELLER_PRICE_PATH },
    // A page's own openGraph drops the layout's picture, so the site's one is named again.
    openGraph: { type: "website", locale: "es_AR", siteName: "eseauto.com.ar", title, description, url: SELLER_PRICE_PATH, images: ["/opengraph-image"] },
    twitter: { card: "summary_large_image", title, description },
  };
}

/** «¿A cuánto publico mi auto?»: /precio's comparison for whoever is selling. */
export default async function SellerPricePage() {
  if (!(await priceLookupOn())) notFound();
  const [cfg, catalog] = await Promise.all([webConfig(), loadCatalog(createAdminClient())]);

  return (
    <div className="flex min-h-dvh flex-col">
      <SiteHeader signedIn={false} page="vender" />
      <main className="flex-1 pt-3 pb-16 md:pt-8">
        <div className="mx-auto w-full max-w-3xl space-y-8 px-4 sm:px-6">
          <header className="border-b-2 border-foreground pb-4">
            <h1 className="type-display text-[2.1rem] leading-[1.02] text-balance md:text-5xl">{SELLER_PRICE_COPY.title}</h1>
            <p className="mt-3 text-[15px]">{SELLER_PRICE_COPY.intro}</p>
          </header>
          <SellerPrice
            makes={catalog.map((m) => ({ make: m.make, models: m.models.map((x) => x.model) }))}
            minN={cfg.minComparables}
            window={cfg.comparables}
            agencyHref={cfg.dealerProgram.enabled ? "/planes#plan-agencias" : null}
          />
          <p className="text-sm text-muted-foreground">
            {PRICE_CHECK_COPY.method}{" "}
            <Link href={PRICE_CHECK_PATH} className="underline underline-offset-4">{SELLER_PRICE_COPY.toBuyer}</Link>
          </p>
        </div>
      </main>
      <SiteFooter />
    </div>
  );
}
