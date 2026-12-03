/**
 * «Precios publicados» in the model guides (migration 20270130120000_guide_prices).
 * Pure: the switch, a tolerant parser of public.guide_price_table() and the
 * formatting of the table. The guide's own text keeps its no-amounts rule
 * (MONEY_WORDS in lib/guides.ts); this block is data, not guide text.
 */
import { money, number } from "@/lib/format";

export type GuidePriceYear = {
  year: number;
  n: number;
  median: number;
  p25: number;
  p75: number;
  medianKm: number | null;
};

export type GuidePriceTable = {
  /** YYYY-MM-DD, Argentine date of the read. */
  asOf: string;
  n: number;
  /** Newest year first, as the table shows them. */
  years: GuidePriceYear[];
};

/** Rows shown before «Ver los años anteriores». */
export const GUIDE_PRICES_VISIBLE_YEARS = 8;

/** app_config.guide_prices: on only when enabled is exactly true. */
export function guidePricesEnabled(value: unknown): boolean {
  return value !== null && typeof value === "object" && !Array.isArray(value) && (value as Record<string, unknown>).enabled === true;
}

const isNumber = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const isCount = (v: unknown): v is number => isNumber(v) && Number.isInteger(v) && v > 0;

function parseYear(value: unknown): GuidePriceYear | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const v = value as Record<string, unknown>;
  if (!isNumber(v.year) || !Number.isInteger(v.year) || v.year < 1900 || v.year > 2100) return null;
  if (!isCount(v.n)) return null;
  if (![v.median, v.p25, v.p75].every((x) => isNumber(x) && x > 0)) return null;
  const [median, p25, p75] = [v.median, v.p25, v.p75] as number[];
  if (!(p25 <= median && median <= p75)) return null;
  const km = v.median_km;
  if (km != null && !(isNumber(km) && km >= 0)) return null;
  return { year: v.year, n: v.n, median, p25, p75, medianKm: km == null ? null : (km as number) };
}

/** The RPC's json, or null for anything malformed (the guide then renders without the block). */
export function parseGuidePriceTable(value: unknown): GuidePriceTable | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const v = value as Record<string, unknown>;
  if (typeof v.as_of !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(v.as_of)) return null;
  if (!isCount(v.n) || !Array.isArray(v.years) || !v.years.length) return null;
  const years: GuidePriceYear[] = [];
  for (const item of v.years) {
    const year = parseYear(item);
    if (!year || years.some((y) => y.year === year.year)) return null;
    years.push(year);
  }
  return { asOf: v.as_of, n: v.n, years: years.sort((a, b) => b.year - a.year) };
}

/** Prices to the nearest USD 100: «USD 12.100». */
export function guidePrice(value: number): string {
  return money(Math.round(value / 100) * 100, "USD");
}

/** The p25-p75 range without the currency (the «Piden» column says it): «11.500 y 13.300». */
export function guidePriceRange(p25: number, p75: number): string {
  return `${number(Math.round(p25 / 100) * 100)} y ${number(Math.round(p75 / 100) * 100)}`;
}

/** Km to the nearest 1.000; «0 km» under 1.000; «—» without data. */
export function guideKm(value: number | null): string {
  if (value == null) return "—";
  if (value < 1000) return "0 km";
  return `${number(Math.round(value / 1000) * 1000)} km`;
}

/** «2 de diciembre», without the year (one line at 375 px), read as an Argentine date (not UTC midnight). */
export function guidePricesDate(asOf: string): string {
  return new Intl.DateTimeFormat("es-AR", { day: "numeric", month: "long", timeZone: "America/Argentina/Buenos_Aires" })
    .format(new Date(`${asOf}T12:00:00-03:00`));
}
