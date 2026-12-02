import "server-only";

import { cache } from "react";

import { parsePriceCheckCode } from "@/lib/alert-session";
import { webConfig } from "@/lib/config";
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
};

/**
 * The page of /precio/<code> (and its preview image): null, so a 404, when the
 * switch is off, the code isn't signed by us, or the listing has no public
 * page (unknown, a source that is off, an agency's 'directo' car). Read with
 * the service role: listings, snapshots and comparables() stay closed to anon.
 */
export const priceCheckData = cache(async (code: string): Promise<PriceCheckData | null> => {
  const id = parsePriceCheckCode(code);
  if (id == null) return null;
  const cfg = await webConfig();
  if (!cfg.priceCheck.enabled) return null;
  const { data, error } = await createAdminClient().rpc("price_check_listing", { p_listing_id: id });
  if (error) {
    console.error("price_check_listing:", error.message);
    return null;
  }
  return (data as PriceCheckData | null) ?? null;
});
