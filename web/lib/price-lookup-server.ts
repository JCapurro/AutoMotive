import "server-only";

import { priceCheckCode } from "@/lib/alert-session";
import { webConfig } from "@/lib/config";
import { claimThrottle, clientIpKey, DAY, HOUR } from "@/lib/email-only";
import { priceCheckPath } from "@/lib/price-check";
import type { PriceCheckData } from "@/lib/price-check-server";
import type { PastedLink } from "@/lib/price-lookup";
import { createAdminClient } from "@/lib/supabase/admin";
import type { Json } from "@/types/database";

/** /precio answers: its own switch and the public page's (it sends there). */
export async function priceLookupOn(): Promise<boolean> {
  const cfg = await webConfig();
  return cfg.priceLookup.enabled && cfg.priceCheck.enabled;
}

/** One more lookup for this visitor, under the cap per IP and the day's cap. A broken throttle closes: lookups cost reads. */
export async function mayLookUp(): Promise<boolean> {
  const { priceLookup } = await webConfig();
  try {
    return (await claimThrottle("price_lookup_ip", await clientIpKey(), priceLookup.perIpHour, HOUR))
      && (await claimThrottle("price_lookup_all", "all", priceLookup.perDay, DAY));
  } catch (error) {
    console.error("price_lookup throttle:", error instanceof Error ? error.message : error);
    return false;
  }
}

/** An anonymous event of /precio. Never breaks the page. */
export async function logLookupEvent(name: string, props: Record<string, Json>): Promise<void> {
  const { error } = await createAdminClient().from("events").insert({ user_id: null, name, props });
  if (error) console.error(`${name}:`, error.message);
}

/**
 * The car someone asked about, for demand (what buyers look at, for agencies):
 * one `price_lookup_car` event per answer, by link or typed by hand. Anonymous.
 */
export async function logLookupCar(car: {
  how: "link" | "manual";
  make: string | null;
  model: string | null;
  year: number | null;
  km: number | null;
  price: number | null;
  currency: string | null;
  price_usd: number | null;
  enough: boolean;
  listing_id?: number;
  source?: string;
}): Promise<void> {
  await logLookupEvent("price_lookup_car", car);
}

/** The catalog's spelling of a make and model typed in any case; else as typed. */
export async function canonicalCar(make: string, model: string): Promise<{ make: string; model: string }> {
  const like = (s: string) => s.replace(/[\\%_]/g, "\\$&");
  const { data } = await createAdminClient()
    .from("vehicle_catalog")
    .select("make, model")
    .is("trim", null)
    .ilike("make", like(make))
    .ilike("model", like(model))
    .limit(1);
  return data?.[0] ?? { make, model };
}

/** The listing of a pasted link in the base, of an enabled source. */
export async function findListing(link: Extract<PastedLink, { kind: "mercadolibre" | "source" }>): Promise<number | null> {
  const tries = link.kind === "mercadolibre"
    ? [{ source: "mercadolibre", externalId: link.externalId as string | null, urlKey: "" }]
    : link.sources.map((source) => ({ source, externalId: link.externalId, urlKey: link.urlKey }));
  for (const t of tries) {
    const { data, error } = await createAdminClient().rpc("price_lookup_find", {
      p_source: t.source, p_external_id: t.externalId, p_url_key: t.urlKey,
    });
    if (error) throw new Error(`price_lookup_find: ${error.message}`);
    if (data != null) return Number(data);
  }
  return null;
}

/**
 * The page of a listing found or just read: /precio/<code>, noting the demand
 * when it has too few comparables to say anything. Null without a link secret.
 */
export async function listingHref(id: number): Promise<string | null> {
  const code = priceCheckCode(id);
  if (!code) return null;
  const cfg = await webConfig();
  const { data } = await createAdminClient().rpc("price_check_listing", { p_listing_id: id, p_compare: true });
  const read = data as Omit<PriceCheckData, "throttled"> | null;
  if (!read) return null;
  const { listing, comparables } = read;
  const enough = (comparables?.n ?? 0) >= cfg.minComparables;
  await logLookupCar({
    how: "link", listing_id: id, source: listing.source,
    make: listing.make, model: listing.model, year: listing.year, km: listing.mileage_km,
    price: listing.price, currency: listing.currency, price_usd: listing.price_usd, enough,
  });
  if (listing.status === "active" && !enough) {
    await logLookupEvent("price_check_no_reference", {
      how: "link", listing_id: id, make: listing.make, model: listing.model, year: listing.year,
    });
  }
  return priceCheckPath(code);
}
