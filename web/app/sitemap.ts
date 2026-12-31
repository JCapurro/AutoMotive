import type { MetadataRoute } from "next";

import { siteUrl } from "@/lib/env";
import { guidePath, makePath, METHOD_PATH } from "@/lib/guides";
import { publishedGuideIndex } from "@/lib/guides-data";
import { MODEL_FINDER_PATH } from "@/lib/model-finder";
import { modelFinderOn } from "@/lib/model-finder-server";
import { PRICE_CHECK_PATH } from "@/lib/price-check";
import { priceLookupOn } from "@/lib/price-lookup-server";
import { SELLER_PRICE_PATH } from "@/lib/seller-price";

// PAR-04: the published guides change without a deploy (revalidatePath on publishing).
export const revalidate = 3600;

const STATIC: MetadataRoute.Sitemap = [
  { url: `${siteUrl}/`, changeFrequency: "weekly", priority: 1 },
  { url: `${siteUrl}/planes`, changeFrequency: "monthly", priority: 0.8 },
  { url: `${siteUrl}/login`, changeFrequency: "yearly", priority: 0.5 },
  { url: `${siteUrl}/privacidad`, changeFrequency: "yearly", priority: 0.2 },
  { url: `${siteUrl}/terminos`, changeFrequency: "yearly", priority: 0.2 },
];

/** The newest of some ISO dates (undefined without any). */
function latest(dates: string[]): string | undefined {
  return [...dates].sort().at(-1);
}

/** The model finder (/elegir), only while it is on. */
async function modelFinderEntry(): Promise<MetadataRoute.Sitemap> {
  try {
    return (await modelFinderOn()) ? [{ url: `${siteUrl}${MODEL_FINDER_PATH}`, changeFrequency: "monthly", priority: 0.6 }] : [];
  } catch {
    return [];
  }
}

/** «¿Está bien de precio?» (/precio) and «¿A cuánto publico mi auto?», only while they are on. */
async function priceLookupEntry(): Promise<MetadataRoute.Sitemap> {
  try {
    return (await priceLookupOn()) ? [
      { url: `${siteUrl}${PRICE_CHECK_PATH}`, changeFrequency: "monthly", priority: 0.7 },
      { url: `${siteUrl}${SELLER_PRICE_PATH}`, changeFrequency: "monthly", priority: 0.7 },
    ] : [];
  } catch {
    return [];
  }
}

/** F7, punto 11: the landing and the pages anyone can read; PAR-04: /guias and each published guide. */
export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const lookup = [...(await priceLookupEntry()), ...(await modelFinderEntry())];
  let guides: Awaited<ReturnType<typeof publishedGuideIndex>> = [];
  try {
    guides = await publishedGuideIndex();
  } catch {
    // A database problem never takes the sitemap down: the static entries stay.
    return [...STATIC, ...lookup];
  }
  return [
    ...STATIC,
    ...lookup,
    { url: `${siteUrl}/guias`, lastModified: latest(guides.map((g) => g.updatedAt)), changeFrequency: "weekly", priority: 0.6 },
    { url: `${siteUrl}${METHOD_PATH}`, changeFrequency: "yearly", priority: 0.3 },
    // One page per make: its date is its newest model's.
    ...[...new Set(guides.map((g) => g.slugMake))].map((slugMake) => ({
      url: `${siteUrl}${makePath(slugMake)}`,
      lastModified: latest(guides.filter((g) => g.slugMake === slugMake).map((g) => g.updatedAt)),
      changeFrequency: "weekly" as const,
      priority: 0.5,
    })),
    ...guides.map((g) => ({
      url: `${siteUrl}${guidePath(g.slugMake, g.slugModel)}`,
      lastModified: g.updatedAt,
      changeFrequency: "monthly" as const,
      priority: 0.5,
    })),
  ];
}
