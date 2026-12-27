/**
 * «¿Está bien de precio?» (docs/PLAN_ESTA_BIEN_DE_PRECIO.md, fase 1): the
 * public page /precio/<code> of a listing already in the base, and the
 * listing page's «Mandar por WhatsApp». Pure: the page and its tests share it.
 *
 * Rules (§7): always «precios publicados»; describe, never judge (no «caro»,
 * «barato», «vale», «tasación» or «precio real»); no seller data; the listing
 * is current or «Ya no está disponible»; under minN comparables there is no
 * comparison, and the page says so; a down payment or an installment is said
 * and not compared; a source that is off has no page.
 */
import { money } from "@/lib/format";
import { publishedIsPartial } from "@/lib/price";
import { type PriceGap, priceGap, priceGapLine } from "@/lib/price-gap";
import type { PriceRef } from "@/lib/types";
import type { PricePoint } from "@/components/app/price-history";

export type PriceCheckConfig = {
  /** The page answers; off: 404. */
  enabled: boolean;
  /** «Mandar por WhatsApp» in the listing page (only with enabled). */
  share: boolean;
  /**
   * Sanity rule (02/12): a gap of more than this %, above or below, is not
   * shown in public: comparables() can be dominated by one cloned listing
   * (Facebook) and say «+155 %». 0 turns the rule off. Default 40.
   */
  maxGapPct: number;
  /** Reads with the comparison per IP and minute (claim_auth_throttle); past it the page shows no comparison. 0: no cap. Default 20. */
  readsPerIpMinute: number;
};

export const DEFAULT_READS_PER_IP_MINUTE = 20;

export const DEFAULT_MAX_GAP_PCT = 40;

/** app_config.price_check; off without the row or when it couldn't be read. */
export function priceCheckConfig(raw: unknown): PriceCheckConfig {
  const v = raw && typeof raw === "object" ? (raw as Record<string, unknown>) : {};
  const enabled = v.enabled === true;
  const max = Number(v.max_gap_pct ?? DEFAULT_MAX_GAP_PCT);
  const reads = Number(v.reads_per_ip_minute ?? DEFAULT_READS_PER_IP_MINUTE);
  return {
    enabled,
    share: enabled && v.share === true,
    maxGapPct: Number.isFinite(max) && max >= 0 ? max : DEFAULT_MAX_GAP_PCT,
    readsPerIpMinute: Number.isInteger(reads) && reads >= 0 ? reads : DEFAULT_READS_PER_IP_MINUTE,
  };
}

/**
 * The comparison the public page may state, or null. Same as priceGap
 * (the app's, untouched), plus the sanity rule: a reference that puts the
 * price more than maxGapPct % away from the comparables' median is not
 * trusted, and the page says it can't compare yet.
 */
export function publicPriceGap(
  listing: { price_usd: number | null; price_partial?: boolean | null; description_facts: unknown },
  refs: PriceRef | null,
  minN: number,
  maxGapPct: number,
): { gap: PriceGap | null; unreliable: boolean } {
  const gap = priceGap({ price_usd: listing.price_usd, price_partial: publishedIsPartial(listing) }, refs, minN);
  if (gap && maxGapPct > 0 && Math.abs(gap.diff) > maxGapPct) return { gap: null, unreliable: true };
  return { gap, unreliable: false };
}

export const PRICE_CHECK_PATH = "/precio";

export function priceCheckPath(code: string): string {
  return `${PRICE_CHECK_PATH}/${code}`;
}

/** The page's texts. Juan approves them on the PR's screenshots. */
export const PRICE_CHECK_COPY = {
  eyebrow: "¿Está bien de precio?",
  gone: "Ya no está disponible.",
  goneLine: "Este aviso ya no está publicado. El precio es el último que vimos.",
  compareTitle: "Contra autos parecidos",
  basis: "Lo comparamos con {n} {model}{same}{years}{mileage}, con precios publicados en los últimos {days} días.",
  few: "Todavía hay pocos autos parecidos publicados para comparar el precio ({n}; hacen falta {min}).",
  none: "Todavía no hay autos parecidos publicados para comparar el precio.",
  partial: "El precio publicado parece un anticipo o una cuota, así que no lo comparamos con otros autos.",
  unreliable: "Todavía no podemos comparar este precio con autos parecidos.",
  busy: "Probá de nuevo en un minuto para ver cómo está de precio.",
  noPrice: "Este aviso no publica el precio, así que no lo comparamos con otros autos.",
  noUsd: "Todavía no pudimos pasar el precio publicado a dólares para compararlo.",
  historyTitle: "Cambios de precio",
  ctaTitle: "Avisame si aparece uno mejor",
  ctaText: "Te mandamos por mail los autos parecidos que se publiquen.",
  outbound: "Ver el aviso en {source}",
  method: "Ese Auto compara precios publicados en Mercado Libre y otros sitios.",
  ogLine: "Precios publicados de autos parecidos, en eseauto.com.ar",
  shareButton: "Mandar por WhatsApp",
  shareText: "{name}, {price}. Mirá cómo está de precio: {url}",
} as const;

/** Words the page never says (§7); lib/price-check.test.ts checks every text against them. */
export const PRICE_CHECK_FORBIDDEN = ["caro", "barato", "vale", "tasación", "precio real"] as const;

/**
 * The search the CTA starts with: «Busco un Volkswagen Golf 2016 a 2018 hasta
 * USD 14.900». The years are the comparison's (year ± yearTol); «hasta» the
 * published price in dollars, unless it is a down payment or there is none.
 * Null without make and model.
 */
export function priceCheckPrompt(
  listing: { make?: string | null; model?: string | null; year?: number | null; price_usd?: number | null },
  opts: { yearTol: number; partial: boolean },
): string | null {
  if (!listing.make || !listing.model) return null;
  const y = listing.year;
  const years = y ? (opts.yearTol > 0 ? ` ${y - opts.yearTol} a ${y + opts.yearTol}` : ` ${y}`) : "";
  const price = !opts.partial && listing.price_usd ? ` hasta ${money(Math.round(listing.price_usd / 100) * 100, "USD")}` : "";
  return `Busco un ${listing.make} ${listing.model}${years}${price}`;
}

/** WhatsApp's line: «Volkswagen Golf 1.6 2017, USD 14.900. Mirá cómo está de precio: <url>». */
export function shareText(name: string, price: string | null, url: string): string {
  return PRICE_CHECK_COPY.shareText.replace("{name}", name).replace(", {price}", price ? `, ${price}` : "").replace("{url}", url);
}

export function whatsappHref(text: string): string {
  return `https://wa.me/?text=${encodeURIComponent(text)}`;
}

/**
 * The snapshots (oldest first) from the listing's last 'restate' on: the prices before it were stored on another
 * basis (Kavak's financed price until 26/12/2026: docs/KAVAK_PRECIO_CONTADO.md) and are not compared with the
 * ones after, as listing_price_tracks and price_check_listing read them.
 */
export function sinceRestate<T extends { change_kind?: string | null }>(snapshots: T[]): T[] {
  for (let i = snapshots.length - 1; i >= 0; i--) if (snapshots[i].change_kind === "restate") return snapshots.slice(i);
  return snapshots;
}

/** One point per price the listing had, oldest first, since its last 'restate'; consecutive repeats collapse (as the listing page's). */
export function pricePoints(
  all: { observed_at: string; price: number | null; currency: string | null; price_usd: number | null; change_kind?: string | null }[],
): PricePoint[] {
  const snapshots = sinceRestate(all);
  const points: PricePoint[] = [];
  for (const s of snapshots) {
    if (s.price == null) continue;
    const last = points[points.length - 1];
    const currency = s.currency ?? "USD";
    if (last && last.price === s.price && last.currency === currency) continue;
    points.push({ at: s.observed_at, price: s.price, currency });
  }
  // Mixed currencies can't be compared line by line: fall back to USD.
  if (new Set(points.map((p) => p.currency)).size > 1) {
    return snapshots
      .filter((s) => s.price_usd != null)
      .map((s) => ({ at: s.observed_at, price: s.price_usd as number, currency: "USD" }))
      .filter((p, i, all) => i === 0 || all[i - 1].price !== p.price);
  }
  return points;
}

/**
 * The page's answer in one sentence (its description and preview image):
 * «Ya no está disponible.», the gap in PRICE_GAP's words, or null when there
 * is nothing to compare (down payment, no dollars, under minN comparables).
 */
export function priceCheckSummary(
  listing: { status: string; price_usd: number | null; price_partial?: boolean | null; description_facts: unknown },
  refs: PriceRef | null,
  minN: number,
  maxGapPct: number,
): string | null {
  if (listing.status !== "active") return PRICE_CHECK_COPY.gone;
  const g = publicPriceGap(listing, refs, minN, maxGapPct).gap;
  if (!g) return null;
  const line = priceGapLine(g);
  return `${line.gap ?? ""}${line.rest}`.trim();
}
