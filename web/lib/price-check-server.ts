import "server-only";

import { cache } from "react";

import { parsePriceCheckCode } from "@/lib/alert-session";
import { webConfig } from "@/lib/config";
import { claimThrottle, clientIpKey } from "@/lib/email-only";
import { createAdminClient } from "@/lib/supabase/admin";
import type { PriceRef } from "@/lib/types";

/** What public.price_check_listing returns: the allowed fields only (no description, photos or seller). */
export type PriceCheckListing = {
  id: number;
  title: string;
  make: string | null;
  model: string | null;
  trim: string | null;
  year: number | null;
  mileage_km: number | null;
  transmission: string | null;
  price: number | null;
  currency: string | null;
  price_usd: number | null;
  price_partial: boolean;
  description_facts: { price_check?: unknown } | null;
  location_text: string | null;
  source: string;
  source_name: string;
  url: string;
  status: "active" | "gone";
  published_at: string | null;
  first_seen_at: string | null;
};

export type PriceCheckSnapshot = { observed_at: string; price: number | null; currency: string | null; price_usd: number | null };

export type PriceCheckData = {
  listing: PriceCheckListing;
  comparables: PriceRef | null;
  snapshots: PriceCheckSnapshot[];
  /** Past price_check.reads_per_ip_minute: read without comparables(), and the page says to come back in a minute. */
  throttled: boolean;
};

/**
 * Whether this visitor may have the comparison recomputed: a claim per IP and
 * minute (app_config.price_check.reads_per_ip_minute; 0 is no cap). A broken
 * throttle never hides the page: it lets the read through.
 */
async function mayCompare(limit: number): Promise<boolean> {
  if (limit <= 0) return true;
  try {
    return await claimThrottle("price_check_ip", await clientIpKey(), limit, 60);
  } catch (error) {
    console.error("price_check throttle:", error instanceof Error ? error.message : error);
    return true;
  }
}

/**
 * The page of /precio/<code> (and its preview image): null, so a 404, when the
 * switch is off, the code isn't signed by us, or the listing has no public
 * page (unknown, a source that is off, an agency's 'directo' car). Read with
 * the service role: listings, snapshots and comparables() stay closed to anon.
 * The page, its metadata and its preview each count once per request against
 * the cap per IP (react's cache shares the page's two).
 */
export const priceCheckData = cache(async (code: string): Promise<PriceCheckData | null> => {
  const id = parsePriceCheckCode(code);
  if (id == null) return null;
  const cfg = await webConfig();
  if (!cfg.priceCheck.enabled) return null;
  const compare = await mayCompare(cfg.priceCheck.readsPerIpMinute);
  const { data, error } = await createAdminClient().rpc("price_check_listing", { p_listing_id: id, p_compare: compare });
  if (error) {
    console.error("price_check_listing:", error.message);
    return null;
  }
  const read = data as Omit<PriceCheckData, "throttled"> | null;
  return read ? { ...read, throttled: !compare } : null;
});
