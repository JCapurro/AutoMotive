import "server-only";

import { cache } from "react";

import { currentUser } from "@/lib/auth";
import { webConfig } from "@/lib/config";
import { type DealerCard, parseDealerCard } from "@/lib/dealer-contact";
import { type DealerCondition, dealerCondition, evenSample, idBatches, MARKET_ROWS_CAP, type PoolText } from "@/lib/dealer-condition";
import { parseMarket } from "@/lib/dealer-insights";
import { parsePriceContext, type PriceContext, priceReasons, type PriceWhy } from "@/lib/dealer-price-reasons";
import { channelOn } from "@/lib/dealer-program";
import { createClient } from "@/lib/supabase/server";
import type { Json } from "@/types/database";

/**
 * The agencies' reads (spec §6.3). Every one goes with the signed-in user's
 * client: RLS and the RPCs' membership checks decide what comes back. No
 * service role here.
 */

export type DealerSource = { id: number; source: string; profile_url: string | null; seller_name_hint: string | null; status: string };
export type ProfileLink = { kind: "mercadolibre" | "facebook" | "instagram" | "web"; url: string };
export type MyDealer = {
  id: number;
  name: string;
  contact_email: string | null;
  phone: string | null;
  whatsapp: string | null;
  address_text: string | null;
  locality_label: string;
  lat: number;
  lon: number;
  profile_links: ProfileLink[];
  status: string;
  approved: boolean;
  sources: DealerSource[];
  counts: { available: number; reserved: number; sold: number; unconfirmed: number; review: number; leads_new: number };
};

function asDealer(raw: Json | null): MyDealer | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const r = raw as Record<string, unknown>;
  if (typeof r.id !== "number") return null;
  const counts = (r.counts ?? {}) as Record<string, unknown>;
  const n = (v: unknown) => (typeof v === "number" ? v : 0);
  return {
    ...(r as unknown as MyDealer),
    profile_links: Array.isArray(r.profile_links) ? (r.profile_links as ProfileLink[]) : [],
    sources: Array.isArray(r.sources) ? (r.sources as DealerSource[]) : [],
    counts: {
      available: n(counts.available), reserved: n(counts.reserved), sold: n(counts.sold),
      unconfirmed: n(counts.unconfirmed), review: n(counts.review), leads_new: n(counts.leads_new),
    },
  };
}

/** The signed-in user's agency, or null (no agency, or the read failed). Once per request. */
export const myDealer = cache(async (): Promise<MyDealer | null> => {
  // my_dealer() is revoked from anon: without a session the call would only log a 42501.
  if (!(await currentUser())) return null;
  const supabase = await createClient();
  const { data, error } = await supabase.rpc("my_dealer");
  if (error) {
    console.error("my_dealer:", error.code);
    return null;
  }
  return asDealer(data);
});

export type StockInsight = {
  item_id: number;
  listing_id: number | null;
  origin: string;
  status: string;
  sync_state: string;
  make: string | null;
  model: string | null;
  trim: string | null;
  year: number | null;
  mileage_km: number | null;
  price: number | null;
  currency: string | null;
  price_usd: number | null;
  confirmed_at: string | null;
  confirm_due_at: string | null;
  hidden_reason: string | null;
  market: Json;
  days_in_stock: number | null;
  model_days_to_sell: Json;
  demand: Json;
};

/** dealer_stock_insights(): one row per car of my stock (not archived). */
export async function stockInsights(): Promise<StockInsight[]> {
  const supabase = await createClient();
  const { data, error } = await supabase.rpc("dealer_stock_insights");
  if (error) {
    console.error("dealer_stock_insights:", error.code);
    return [];
  }
  return (data ?? []) as StockInsight[];
}

/**
 * dealer_price_context(): per car on sale, the narrower cuts of its market pool
 * (lib/dealer-price-reasons.ts). Empty on any error: the panel then shows the
 * price against the market without a «por qué».
 */
export async function priceContexts(): Promise<Map<number, PriceContext>> {
  const supabase = await createClient();
  const { data, error } = await supabase.rpc("dealer_price_context");
  if (error) {
    console.error("dealer_price_context:", error.code);
    return new Map();
  }
  const out = new Map<number, PriceContext>();
  for (const row of data ?? []) {
    const ctx = parsePriceContext(row.context);
    if (ctx) out.set(row.item_id, ctx);
  }
  return out;
}

/** market_n / ref_n: the totals before the even samples; ref_sample: in the reference's sample (all absent before migration 20270122120000). */
type MarketRow = { listing_id: number; price_usd: number | string; in_ref: boolean | null; market_n?: number | null; ref_n?: number | null; ref_sample?: boolean | null };
const photoCount = (images: unknown): number | null => (Array.isArray(images) ? images.length : null);
/** Texts read per call (ids in the URL); the agency's own ad may make one 151. */
const TEXT_CHUNK = 150;
/** Reference listings read at most: the median of more says the same. */
const MAX_POOL_TEXTS = 300;

/**
 * «Lo que declaran los avisos» of one car (lib/dealer-condition.ts), behind app_config.price_why.agency.
 * The reference listings of dealer_market_listings() (pass `rows` when the page already has them) with
 * their title, description and AI read, and the agency's own ad. null with the switch off or on any error.
 */
export async function marketCondition(itemId: number, priceUsd: number | null, rows?: MarketRow[] | null): Promise<DealerCondition | null> {
  const cfg = await webConfig();
  if (cfg.priceWhy?.agency !== true) return null;
  const supabase = await createClient();
  // The item and the market are read at the same time; then every batch of texts at once.
  const [marketRead, { data: item }] = await Promise.all([
    rows ? Promise.resolve({ data: rows, error: null }) : supabase.rpc("dealer_market_listings", { p_item_id: itemId }),
    supabase.from("dealer_stock_items").select("listing_id, origin, title, description, images").eq("id", itemId).maybeSingle(),
  ]);
  if (marketRead.error) {
    console.error("dealer_market_listings:", marketRead.error.code);
    return null;
  }
  const market: MarketRow[] = marketRead.data ?? [];
  if (!item) return null;
  // The old function at its cap gave the cheapest ones only, not the market: no look-alikes' texts to read.
  // The new one samples evenly over the price ranking and says how many there are (ref_n).
  const capped = market.length >= MARKET_ROWS_CAP && market[0]?.market_n == null;
  const refTotal = market[0]?.ref_n ?? null;
  // The rows come by price: an even sample, never the cheapest ones (that would pull every median down).
  const all = market.filter((r) => r.in_ref !== false && r.ref_sample !== false);
  const ref = capped ? [] : evenSample(all, MAX_POOL_TEXTS);
  const lookAlikes = Math.max(refTotal ?? 0, all.length);   // every reference listing, not only the sampled ones
  const ids = [...ref.map((r) => r.listing_id), ...(item.listing_id ? [item.listing_id] : [])];
  const texts = new Map<number, { title: string | null; description: string | null; description_facts: unknown; images: unknown }>();
  const reads = await Promise.all(idBatches(ids, ids.length - ref.length, TEXT_CHUNK).map((batch) =>
    supabase.from("listings").select("id, title, description, description_facts, images").in("id", batch)));
  for (const { data, error } of reads) {
    if (error) {
      console.error("market condition texts:", error.code);
      return null;
    }
    for (const l of data ?? []) texts.set(l.id, l);
  }
  const pool: PoolText[] = ref.flatMap((r) => {
    const t = texts.get(r.listing_id);
    const priceUsd = Number(r.price_usd);
    return t && priceUsd > 0 ? [{ priceUsd, title: t.title, description: t.description, description_facts: t.description_facts, photos: photoCount(t.images) }] : [];
  });
  // The agency's ad: its synced listing when there is one (what buyers see), else what it loaded.
  const listing = item.listing_id ? texts.get(item.listing_id) : undefined;
  return dealerCondition(pool, {
    title: listing?.title ?? item.title,
    description: item.description || listing?.description || null,
    description_facts: item.description ? null : listing?.description_facts ?? null,   // the AI read is of the listing's text
    photos: Math.max(photoCount(item.images) ?? 0, photoCount(listing?.images) ?? 0) || null,
    // A synced listing read from its card may have a description we never read; what the agency loaded is known.
    descriptionKnown: item.origin !== "sync" || Boolean(item.description || listing?.description),
    priceUsd,
  }, lookAlikes > ref.length ? lookAlikes : pool.length, capped);
}

/** The «por qué» of one insight row, or null (price in line, no reference, no context). */
export function whyOf(row: StockInsight, contexts: Map<number, PriceContext>): PriceWhy | null {
  return priceReasons({ priceUsd: row.price_usd, year: row.year, trim: row.trim }, parseMarket(row.market), contexts.get(row.item_id) ?? null);
}

export type DealerLead = {
  id: number;
  item_id: number | null;
  listing_id: number | null;
  buyer_name: string;
  buyer_phone: string;
  message: string | null;
  consent_at: string;
  origin: string;
  status: string;
  status_changed_at: string | null;
  created_at: string;
  /** AG-01: absent before migration 20270209120000. */
  interests?: string[];
  /** AG-02: absent before migration 20270210120000 (every lead is a contact then). */
  kind?: string;
  visit_date?: string | null;
  visit_slot?: string | null;
  visit_status?: string | null;
  proposed_date?: string | null;
  proposed_slot?: string | null;
  attended?: boolean | null;
  listings: { make: string | null; model: string | null; trim: string | null; year: number | null; title: string | null } | null;
};

/** My agency's inbox (RLS: members only), newest first. Never buyer_user_id. */
export async function dealerLeads(dealerId: number): Promise<DealerLead[]> {
  const supabase = await createClient();
  const read = (columns: string) => supabase
    .from("dealer_leads")
    .select(`id, item_id, listing_id, buyer_name, buyer_phone, message, consent_at, origin, status, status_changed_at, created_at${columns}, listings(make, model, trim, year, title)`)
    .eq("dealer_id", dealerId)
    .order("created_at", { ascending: false })
    .limit(300);
  let { data, error } = await read(", interests, kind, visit_date, visit_slot, visit_status, proposed_date, proposed_slot, attended");
  // 42703: a database before 20270210120000 (no visits) or before 20270209120000 (no interests): as before.
  if (error?.code === "42703") ({ data, error } = await read(", interests"));
  if (error?.code === "42703") ({ data, error } = await read(""));
  if (error) {
    console.error("dealer_leads:", error.code);
    return [];
  }
  return (data ?? []) as unknown as DealerLead[];
}

/** listing_dealer_card() for the listing page; null for a common listing or a failed read. */
export async function dealerCard(listingId: number): Promise<DealerCard | null> {
  const supabase = await createClient();
  const { data, error } = await supabase.rpc("listing_dealer_card", { p_listing_id: listingId });
  if (error) {
    console.error("listing_dealer_card:", error.code);
    return null;
  }
  return parseDealerCard(data);
}

/** The «Agencia» names of a list of listings (only those with the label). Empty without the channel: no call. */
export async function dealerBadges(ids: number[]): Promise<Map<number, string>> {
  const unique = [...new Set(ids)].slice(0, 200);
  if (!unique.length) return new Map();
  const program = (await webConfig()).dealerProgram;
  if (!program || !channelOn(program)) return new Map();
  const supabase = await createClient();
  const { data, error } = await supabase.rpc("dealer_badges", { p_listing_ids: unique });
  if (error) {
    console.error("dealer_badges:", error.code);
    return new Map();
  }
  return new Map((data ?? []).map((r) => [r.listing_id, r.dealer_name]));
}
