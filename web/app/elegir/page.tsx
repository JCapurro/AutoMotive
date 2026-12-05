import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { ModelFinder } from "@/components/model-finder/model-finder";
import { SiteFooter } from "@/components/site-footer";
import { SiteHeader } from "@/components/site-header";
import { latestFx } from "@/lib/cost-estimate-data";
import { MODEL_FINDER_COPY, MODEL_FINDER_PATH } from "@/lib/model-finder";
import { modelFinderOn } from "@/lib/model-finder-server";

// The switch changes without a deploy.
export const dynamic = "force-dynamic";

export async function generateMetadata(): Promise<Metadata> {
  if (!(await modelFinderOn())) return { title: "No encontramos esta página", robots: { index: false, follow: false } };
  const title = MODEL_FINDER_COPY.title;
  const description = MODEL_FINDER_COPY.metaDescription;
  return {
    title,
    description,
    alternates: { canonical: MODEL_FINDER_PATH },
    openGraph: { type: "website", locale: "es_AR", siteName: "eseauto.com.ar", title, description, url: MODEL_FINDER_PATH, images: ["/opengraph-image"] },
    twitter: { card: "summary_large_image", title, description },
  };
}

/** Asistente «¿No sabés qué modelo?»: five questions, three to five models, each one a search. */
export default async function ModelFinderPage() {
  if (!(await modelFinderOn())) notFound();
  let rate: number | null = null;
  try {
    rate = (await latestFx())?.rate ?? null;
  } catch {
    // Without a quote the budget is asked in dollars only.
  }

  return (
    <div className="flex min-h-dvh flex-col">
      <SiteHeader signedIn={false} page="elegir" />
      <main className="flex-1 pt-3 pb-16 md:pt-8">
        <div className="mx-auto w-full max-w-xl space-y-6 px-4 sm:px-6">
          <header className="border-b-2 border-foreground pb-4">
            <h1 className="type-display text-[2.1rem] leading-[1.02] text-balance md:text-5xl">{MODEL_FINDER_COPY.title}</h1>
            <p className="mt-3 text-[15px]">{MODEL_FINDER_COPY.intro}</p>
          </header>
          <ModelFinder fxRate={rate} />
        </div>
      </main>
      <SiteFooter />
    </div>
  );
}
