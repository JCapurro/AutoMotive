import type { DescriptionListing } from "@/lib/description";
import { money } from "@/lib/format";
import { declaredSignals, foldWithIndex } from "@/lib/price-why";

/**
 * Agencias: the car's look-alikes by what their ads declare (spec 2026-11-27 «¿Por qué a este precio?»
 * §5.3 step 2 and §5.4, E4b). Of the reference listings, how many declare details or something
 * pending, and their median without them; then the agency's own ad: photos and what its description
 * says about the car. The same reading as the buyer's block (lib/price-why.ts declaredSignals(), the
 * rule shared with the worker). Pure. It tells what the ads say, never the state of any car.
 */

export type PoolText = DescriptionListing & { priceUsd: number; photos: number | null };
/** `descriptionKnown`: false when the ad may have a description we never read (a synced listing read from its card). */
export type OwnAd = DescriptionListing & { priceUsd: number | null; photos: number | null; descriptionKnown: boolean };
export type DealerCondition = { pool: string | null; own: string[] };

/** Look-alikes with a description needed before anything is said about them, and clean ones for a median. */
export const MIN_POOL_N = 5;
/** One photo is often the card's thumbnail only (the ad not read in full): not a count to compare. */
const MIN_PHOTOS = 2;
const MIN_DESCRIPTION_CHARS = 15;
/** Within this the agency's price is «en línea» with the median of the ones that declare nothing. */
export const IN_LINE_PCT = 3;
/**
 * The old dealer_market_listings() (before 20270122120000) cut at this many rows, the cheapest first:
 * at the cap without its totals (market_n) the rows are not the market. The new one samples evenly.
 */
export const MARKET_ROWS_CAP = 500;

const nf = new Intl.NumberFormat("es-AR");
const usd = (v: number) => money(Math.round(v), "USD");
// Words about the car's state: not a bare «detalles» or «estado» («más detalles por WhatsApp», «estado de los papeles»).
const STATE_WORDS = /\b(impecable|(?:excelente|buen(?:isimo)?|muy buen|perfecto) estado|estado general|como nuev[oa]|cuidad[oa]|sin detalles|detalles (?:de|en) (?:chapa|pintura))\b/;

function median(values: number[]): number | null {
  const v = values.filter((x) => Number.isFinite(x)).sort((a, b) => a - b);
  if (!v.length) return null;
  const mid = Math.floor(v.length / 2);
  return v.length % 2 ? v[mid] : (v[mid - 1] + v[mid]) / 2;
}

const described = (l: DescriptionListing) => (l.description ?? "").trim().length >= MIN_DESCRIPTION_CHARS;
const declares = (l: DescriptionListing) => declaredSignals(l).some((s) => s.signal === "damage" || s.signal === "pending");

/**
 * `total`: the look-alikes there are when `pool` is an even sample of them (lib/dealer-server.ts).
 * `capped`: the old market list hit MARKET_ROWS_CAP, so it holds only the cheapest ones: nothing is said
 * about the look-alikes (their median and what they declare would lean cheap), only about the agency's ad.
 */
export function dealerCondition(pool: PoolText[], own: OwnAd, total = pool.length, capped = false): DealerCondition {
  const usable = capped ? [] : pool;
  return { pool: poolLine(usable, own.priceUsd, total), own: ownLines(own, usable) };
}

/** `count` items spread evenly over `rows` (sorted by price, the sample keeps their spread); all of them when fewer. */
export function evenSample<T>(rows: T[], count: number): T[] {
  if (rows.length <= count) return rows;
  return Array.from({ length: count }, (_, i) => rows[Math.floor((i * rows.length) / count)]);
}

/**
 * The look-alikes' ids and the agency's own ad (`extra`) in as few reads as the look-alikes need at
 * `chunk` each: the own ad rides in one of them (300 + 1 is 2 reads of 151, never a third for one id).
 */
export function idBatches(ids: number[], extra: number, chunk: number): number[][] {
  const batches = Math.max(1, Math.ceil((ids.length - extra) / chunk));
  const size = Math.max(1, Math.ceil(ids.length / batches));
  return Array.from({ length: Math.ceil(ids.length / size) }, (_, b) => ids.slice(b * size, (b + 1) * size));
}

function poolLine(pool: PoolText[], priceUsd: number | null, total: number): string | null {
  const n = pool.length;
  const read = pool.filter(described);
  if (read.length < MIN_POOL_N) return null;
  // declares() reads the whole ad: once per listing.
  const declaring = new Set(pool.filter(declares));
  const declared = read.filter((l) => declaring.has(l));
  // Many ads are read from their card only: say how many have a description to read.
  const looked = total > n ? `De ${nf.format(n)} de los ${nf.format(total)} parecidos` : `De ${nf.format(n)} parecidos`;
  const of = read.length === n ? looked : `${looked}, ${nf.format(read.length)} tienen descripción`;
  if (!declared.length) return `${of}${read.length === n ? "," : " y"} ninguno declara detalles ni algo pendiente.`;
  const head = `${of}${read.length === n ? "," : " y"} ${nf.format(declared.length)} declara${declared.length === 1 ? "" : "n"} detalles o algo pendiente`;
  const clean = pool.filter((l) => !declaring.has(l));
  const cleanMedian = clean.length >= MIN_POOL_N ? median(clean.map((l) => l.priceUsd)) : null;
  if (cleanMedian == null) return `${head}.`;
  const all = median(pool.map((l) => l.priceUsd))!;
  let line = `${head}; sin ${declared.length === 1 ? "ese" : "esos"}, la mediana es ${usd(cleanMedian)} (con todos, ${usd(all)}).`;
  if (priceUsd != null && priceUsd > 0) {
    const p = (priceUsd / cleanMedian - 1) * 100;
    line += Math.abs(p) < IN_LINE_PCT ? " Tu precio está en línea con esa mediana."
      : ` Tu precio queda ${nf.format(Math.round(Math.abs(p)))} % ${p < 0 ? "abajo" : "arriba"} de esa mediana.`;
  }
  return line;
}

function ownLines(own: OwnAd, pool: PoolText[]): string[] {
  const out: string[] = [];
  if (own.photos != null && own.photos >= MIN_PHOTOS) {
    const counted = pool.map((l) => l.photos).filter((x): x is number => x != null && x >= MIN_PHOTOS);
    const theirs = counted.length >= MIN_POOL_N ? median(counted) : null;
    const mine = `Tu aviso tiene ${nf.format(own.photos)} fotos`;
    out.push(theirs != null ? `${mine}; los parecidos, ${nf.format(Math.round(theirs))} de mediana.` : `${mine}.`);
  }
  const found = declaredSignals(own).find((s) => s.signal === "damage" || s.signal === "pending");
  if (found?.quote) out.push(`Tu descripción declara «${found.quote}».`);
  else if (!described(own)) {
    if (own.descriptionKnown) out.push("Tu aviso no tiene descripción: los compradores no saben qué dice el vendedor del auto.");
  } else if (STATE_WORDS.test(foldWithIndex(own.description ?? "").text)) out.push("Tu descripción habla del estado del auto.");
  else out.push("Tu descripción no dice nada del estado del auto.");
  return out;
}

export const CONDITION_TITLE = "Lo que declaran los avisos";
export const CONDITION_NOTE = "Sale de lo que dice cada aviso, tal cual: no vimos los autos.";
