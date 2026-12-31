import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { PriceLookup } from "@/components/price-check/price-lookup";
import { SiteFooter } from "@/components/site-footer";
import { SiteHeader } from "@/components/site-header";
import { loadCatalog } from "@/lib/catalog";
import { webConfig } from "@/lib/config";
import { PRICE_CHECK_COPY, PRICE_CHECK_PATH } from "@/lib/price-check";
import { PRICE_LOOKUP_COPY } from "@/lib/price-lookup";
import { priceLookupOn } from "@/lib/price-lookup-server";
import { SELLER_PRICE_COPY, SELLER_PRICE_PATH } from "@/lib/seller-price";
import { createAdminClient } from "@/lib/supabase/admin";

// The switch changes without a deploy.
export const dynamic = "force-dynamic";

export async function generateMetadata(): Promise<Metadata> {
  if (!(await priceLookupOn())) return { title: "No encontramos esta página", robots: { index: false, follow: false } };
  const title = PRICE_LOOKUP_COPY.title;
  const description = PRICE_LOOKUP_COPY.metaDescription;
  return {
    title,
    description,
    alternates: { canonical: PRICE_CHECK_PATH },
    // A page's own openGraph drops the layout's picture, so the site's one is named again.
    openGraph: { type: "website", locale: "es_AR", siteName: "eseauto.com.ar", title, description, url: PRICE_CHECK_PATH, images: ["/opengraph-image"] },
    twitter: { card: "summary_large_image", title, description },
  };
}

/** «¿Está bien de precio?», fase 2: a pasted link or a car typed by hand. */
export default async function PriceLookupPage() {
  if (!(await priceLookupOn())) notFound();
  const [cfg, catalog] = await Promise.all([webConfig(), loadCatalog(createAdminClient())]);

  return (
    <div className="flex min-h-dvh flex-col">
      <SiteHeader signedIn={false} page="precio" />
      <main className="flex-1 pt-3 pb-16 md:pt-8">
        <div className="mx-auto w-full max-w-3xl space-y-8 px-4 sm:px-6">
          <header className="border-b-2 border-foreground pb-4">
            <h1 className="type-display text-[2.1rem] leading-[1.02] text-balance md:text-5xl">{PRICE_LOOKUP_COPY.title}</h1>
            <p className="mt-3 text-[15px]">{PRICE_LOOKUP_COPY.intro}</p>
          </header>
          <PriceLookup
            makes={catalog.map((m) => ({ make: m.make, models: m.models.map((x) => x.model) }))}
            minN={cfg.minComparables}
            window={cfg.comparables}
          />
          <p className="text-sm text-muted-foreground">
            {PRICE_CHECK_COPY.method}{" "}
            <Link href={SELLER_PRICE_PATH} className="underline underline-offset-4">{SELLER_PRICE_COPY.toSeller}</Link>
          </p>
        </div>
      </main>
      <SiteFooter />
    </div>
  );
}
