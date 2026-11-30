// Server code (the service role's client and app_config), imported lazily so the pages that list cards stay
// importable by their tests without mocking them.
import type { SupabaseClient } from "@supabase/supabase-js";
import { cache } from "react";

import { priceGap } from "@/lib/price-gap";
import { priceWhy, type PriceWhyEffects } from "@/lib/price-why";
import type { createClient } from "@/lib/supabase/server";
import type { PriceRef } from "@/lib/types";

type Supabase = Awaited<ReturnType<typeof createClient>>;
type WhyCard = { listing_id: number | null; price_ref?: unknown; price_usd?: number | null };

/**
 * The effects of the last ok fair-value run (fair_value_runs.stats.effects, worker/intelligence/price_signals.py),
 * read with the service role like app_config. Null without a run that stored them or when the read fails:
 * the block then tells no effect.
 */
export const priceWhyEffects = cache(async (): Promise<PriceWhyEffects | null> => {
  const { createAdminClient } = await import("@/lib/supabase/admin");
  // fair_value_runs is the worker's table (service role only) and is not in types/database.ts.
  const { data, error } = await (createAdminClient() as unknown as SupabaseClient)
    .from("fair_value_runs")
    .select("effects:stats->effects")
    .eq("status", "ok")
    .not("stats->effects", "is", null)
    .order("started_at", { ascending: false })
    .limit(1)
    .maybeSingle();
  if (error || !data) return null;
  const effects = (data as { effects?: unknown }).effects;
  return effects != null && typeof effects === "object" ? effects as PriceWhyEffects : null;
});

/**
 * The cards' line («10 % abajo · el vendedor declara detalles»), only with app_config.price_why.card:
 * one listings query for the page (title, description and its reading). Empty when off or on error.
 */
export async function priceWhyLinesFor(supabase: Supabase, cards: WhyCard[]): Promise<Map<number, string>> {
  const lines = new Map<number, string>();
  const { webConfig } = await import("@/lib/config");
  const cfg = await webConfig();
  if (cfg.priceWhy?.card !== true) return lines;
  const ids = [...new Set(cards.map((c) => c.listing_id).filter((id): id is number => id != null))];
  if (!ids.length) return lines;
  const [{ data: rows, error }, effects] = await Promise.all([
    supabase.from("listings").select("id, make, model, title, description, description_facts, price_usd, price_partial").in("id", ids),
    priceWhyEffects(),
  ]);
  if (error || !rows) return lines;
  const byId = new Map(rows.map((r) => [r.id, r]));
  for (const card of cards) {
    const listing = card.listing_id != null ? byId.get(card.listing_id) : undefined;
    if (!listing || lines.has(listing.id)) continue;
    const why = priceWhy({ listing, gap: priceGap(listing, (card.price_ref ?? null) as PriceRef | null, cfg.minComparables), effects });
    if (why) lines.set(listing.id, why.line);
  }
  return lines;
}

