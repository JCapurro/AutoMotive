import "server-only";

import type { SupabaseClient } from "@supabase/supabase-js";

import { COMPARE, type CompareCar, type CompareFact, type CompareKey } from "@/lib/compare";
import { webConfig } from "@/lib/config";
import { FUEL, TRANSMISSION } from "@/lib/copy";
import { costLinesFor } from "@/lib/cost-estimate-data";
import { ageLine, figureLine, firstImage, km, money, vehicle } from "@/lib/format";
import { colorLine, colorMethodOf } from "@/lib/listing-color";
import { isCashPrice, publishedIsPartial } from "@/lib/price";
import { priceGap, priceGapLine } from "@/lib/price-gap";
import { fetchPriceTracks, type PriceTrack, summaryLine } from "@/lib/price-track";
import { sortFlags } from "@/lib/red-flags";
import { sellerLabel } from "@/lib/seller";
import type { Listing, PriceRef, RedFlag } from "@/lib/types";
import type { Database } from "@/types/database";

type Supabase = SupabaseClient<Database>;

const COLUMNS =
  "id, title, make, model, trim, year, price, currency, price_usd, price_partial, price_source, description_facts, mileage_km, transmission, fuel, color, attributes, seller_type, dealer_inferred, seller_listing_count, location_text, published_at, first_seen_at, images, status, enriched_at";
type Row = Pick<
  Listing,
  | "id" | "title" | "make" | "model" | "trim" | "year" | "price" | "currency" | "price_usd" | "price_partial" | "price_source"
  | "description_facts" | "mileage_km" | "transmission" | "fuel" | "color" | "attributes" | "seller_type"
  | "dealer_inferred" | "seller_listing_count" | "location_text" | "published_at" | "first_seen_at" | "images" | "status" | "enriched_at"
>;

/** What the account's best match for the listing already holds: its comparables and its flags. */
type Match = { price_ref: PriceRef | null; red_flags: RedFlag[] };

const none = (text: string = COMPARE.missing): CompareFact => ({ text, missing: true });
const said = (text: string | null | undefined): CompareFact => (text?.trim() ? { text: text.trim() } : none());

function price(l: Row, gone: boolean): CompareFact {
  if (l.price == null) return none();
  const notes = [
    l.currency === "ARS" && l.price_usd ? `≈ ${money(l.price_usd, "USD")}` : null,
    isCashPrice(l.description_facts) ? "de contado" : null,
    l.price_partial ? "parece un anticipo o una cuota" : null,
    gone ? "el último que vimos" : null,
  ].filter(Boolean);
  // An installment is no price to subtract another from.
  return { text: money(l.price, l.currency), note: notes.join(" · ") || undefined, n: l.price_partial ? null : l.price_usd };
}

function gap(l: Row, ref: PriceRef | null, minN: number): CompareFact {
  const g = priceGap(l, ref, minN);
  if (!g) return none(COMPARE.noData);
  const line = priceGapLine(g);
  return line.gap ? { text: line.gap, note: line.rest.match(/\(([^)]+)\)/)?.[1] } : { text: "En línea" };
}

function cost(line: string | undefined): CompareFact {
  if (!line) return none(COMPARE.noData);
  const { label, figure, note } = figureLine(line);
  if (!figure) return none(COMPARE.noData);
  // «Costo total estimado, sin patente»: what the total leaves out stays next to it.
  const left = label.replace(/^costo total estimado[\s,]*/i, "");
  return { text: figure, note: [left, note].filter(Boolean).join(" ") || undefined };
}

/** The published price's drops (listing_price_tracks); a price read from the description is another number. */
function drops(l: Row, track: PriceTrack | undefined): CompareFact {
  if (!track || l.price_source === "description" || publishedIsPartial(l)) return none(COMPARE.noData);
  const line = summaryLine(track);
  return { text: line ?? (track.drops > 0 ? "Bajó y volvió a subir" : "Sin bajas desde que lo vemos") };
}

function flags(l: Row, match: Match | undefined): CompareFact {
  if (!match) return none(COMPARE.noData);
  const list = sortFlags(match.red_flags);
  if (list.length) return { text: "", flags: list.map((f) => ({ text: f.text, warning: f.severity === "warning" })) };
  return l.enriched_at ? { text: "Nada puntual para verificar" } : none("Todavía no leímos la descripción");
}

export function compareCar(
  l: Row,
  extra: { match?: Match; costLine?: string; track?: PriceTrack; minN: number },
  now: Date = new Date(),
): CompareCar {
  const gone = l.status === "gone";
  const facts: Record<CompareKey, CompareFact> = {
    price: price(l, gone),
    // A listing that is gone has no offer to compare or to add costs to.
    gap: gone ? none(COMPARE.gone) : gap(l, extra.match?.price_ref ?? null, extra.minN),
    cost: gone ? none(COMPARE.gone) : cost(extra.costLine),
    drops: drops(l, extra.track),
    year: l.year ? { text: String(l.year), n: l.year } : none(),
    km: l.mileage_km != null ? { text: km(l.mileage_km)!, n: l.mileage_km } : none(),
    trim: said(l.trim),
    transmission: said(l.transmission ? (TRANSMISSION[l.transmission] ?? l.transmission) : null),
    fuel: said(l.fuel ? (FUEL[l.fuel] ?? l.fuel) : null),
    color: color(l),
    seller: said(sellerLabel(l)),
    location: said(l.location_text),
    age: gone ? { text: COMPARE.gone } : said(ageLine(l, now)),
    flags: flags(l, extra.match),
  };
  return { id: l.id, name: vehicle(l), model: l.make && l.model ? `${l.make} ${l.model}` : null, image: firstImage(l.images), gone, facts };
}

/** «Color: gris · según la foto» → «Gris»: where it was read isn't a difference between two cars. */
function color(l: Row): CompareFact {
  const line = colorLine(l.color, colorMethodOf(l.attributes));
  if (!line) return none();
  const name = line.replace(/^Color: /, "").split(" · ")[0];
  return { text: name.charAt(0).toUpperCase() + name.slice(1) };
}

/**
 * The cars of `ids` the account saved or follows, in that order: another id in
 * the address is left out. The same reads the saved list makes: the best match
 * per listing, its search's total cost (only with the plan's flag) and the drops.
 */
export async function compareCars(supabase: Supabase, userId: string, ids: number[], followed: readonly string[]): Promise<CompareCar[]> {
  if (!ids.length) return [];
  const { data: interactions } = await supabase
    .from("user_listing_interactions")
    .select("listing_id")
    .eq("user_id", userId)
    .in("listing_id", ids)
    .or(`saved.eq.true,status.in.(${followed.join(",")})`);
  const own = new Set((interactions ?? []).map((i) => i.listing_id));
  const mine = ids.filter((id) => own.has(id));
  if (!mine.length) return [];
  const [{ data: listings }, { data: matches }, tracks, cfg] = await Promise.all([
    supabase.from("listings").select(COLUMNS).in("id", mine),
    supabase
      .from("matches")
      .select("listing_id, search_profile_id, score, price_ref, red_flags")
      .in("listing_id", mine)
      .order("score", { ascending: false }),
    fetchPriceTracks((fn, args) => supabase.rpc(fn, args), mine),
    webConfig(),
  ]);
  const best = new Map<number, NonNullable<typeof matches>[number]>();
  for (const m of matches ?? []) if (!best.has(m.listing_id)) best.set(m.listing_id, m);
  const costs = await costLinesFor(
    supabase,
    userId,
    mine.map((id) => ({ listing_id: id, search_profile_id: best.get(id)?.search_profile_id ?? null })),
  );
  const byId = new Map((listings ?? []).map((l) => [l.id, l]));
  return mine.flatMap((id) => {
    const l = byId.get(id);
    if (!l) return [];
    const m = best.get(id);
    return [compareCar(l, {
      match: m ? { price_ref: m.price_ref as PriceRef | null, red_flags: (m.red_flags ?? []) as RedFlag[] } : undefined,
      costLine: costs.get(id),
      track: tracks.get(id),
      minN: cfg.minComparables,
    })];
  });
}
