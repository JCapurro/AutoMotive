/**
 * «¿A cuánto publico mi auto?»: the price lookup for whoever is selling
 * (docs/BACKLOG_TUPROXIMOAUTO_2026-12.md). A car typed by hand, without a price,
 * against the same comparables as /precio (price_check_car). Behind /precio's
 * switches. Pure: the page, its action and the tests share it.
 *
 * Same rules as /precio (lib/price-check.ts §7): published prices, described
 * and never judged; it isn't an appraisal, and the page says so.
 */
import { number } from "@/lib/format";
import type { TypedCar } from "@/lib/price-lookup";
import type { PriceRef } from "@/lib/types";

export const SELLER_PRICE_PATH = "/a-cuanto-publico-mi-auto";

/**
 * p75 over p25 past which the comparables don't agree enough to state a
 * reference. On 30/12/2026 ten common models read between 1.1 and 1.3.
 */
export const MAX_SPREAD = 2;

export type SellerPrice =
  | { status: "few"; n: number }
  | { status: "spread"; n: number }
  | { status: "priced"; n: number; p25: number; median: number; p75: number };

/** To the nearest USD 100: the reference isn't finer than that. */
const round = (usd: number) => Math.round(usd / 100) * 100;

export function sellerPrice(refs: PriceRef | null, minN: number): SellerPrice {
  const n = refs?.n ?? 0;
  if (!refs || n < minN || refs.median == null || refs.p25 == null || refs.p75 == null || refs.p25 <= 0) return { status: "few", n };
  if (refs.p75 / refs.p25 > MAX_SPREAD) return { status: "spread", n };
  return { status: "priced", n, p25: round(refs.p25), median: round(refs.median), p75: round(refs.p75) };
}

/** «Comparamos 266 Toyota Corolla de 2015 a 2017, con kilometraje parecido, publicados en los últimos 30 días.» */
export function sellerBasis(car: TypedCar, n: number, window: { yearTol: number; maxAgeDays: number }): string {
  const years = window.yearTol > 0 ? `de ${car.year - window.yearTol} a ${car.year + window.yearTol}` : `de ${car.year}`;
  const km = car.km != null ? ", con kilometraje parecido" : ", de cualquier kilometraje";
  return `Comparamos ${number(n)} ${car.make} ${car.model} ${years}${km}, publicados en los últimos ${window.maxAgeDays} días.`;
}

/** The page's texts. Juan approves them on the PR's screenshots. */
export const SELLER_PRICE_COPY = {
  title: "¿A cuánto publico mi auto?",
  hint: "Mirá cuánto piden por autos como el tuyo.",
  intro: "Cargá tu auto y mirá cuánto piden hoy por otros parecidos. Gratis y sin registrarte.",
  metaDescription: "Cargá marca, modelo, año y kilómetros y mirá cuánto piden por autos usados parecidos al tuyo en Argentina. Gratis y sin registrarte.",
  formTitle: "Tu auto",
  button: "Ver cuánto piden",
  working: "Buscando autos parecidos…",
  resultTitle: "Cuánto piden por autos parecidos",
  low: "1 de cada 4 pide menos de",
  middle: "La mitad pide menos de",
  high: "1 de cada 4 pide más de",
  note: "Son precios publicados, no de venta cerrada. Es una referencia para decidir a cuánto publicar, no una valuación de tu auto.",
  spread: "Los precios publicados de ese auto son demasiado distintos entre sí para darte una referencia.",
  nextTitle: "¿Después buscás otro?",
  nextText: "Decinos cuál y te avisamos por mail cuando aparezca.",
  agency: "¿Tenés agencia? Subí tu planilla y mirá todo tu stock contra el mercado",
  toBuyer: "¿Estás por comprar uno? Mirá si está bien de precio",
  toSeller: "¿Vendés el tuyo? Mirá a cuánto publicarlo",
} as const;
