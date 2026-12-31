/**
 * The market report, /app/mercado (TPA-10, docs/BACKLOG_TUPROXIMOAUTO_2026-12.md).
 * Pure: a tolerant parser of public.market_radar_models() and public.market_radar(),
 * the numbers the page derives from them and its texts. The database already hides
 * what has too small a sample: here null is «sin datos suficientes», never a zero.
 */
import { guidePrice, guidePriceRange } from "@/lib/guide-prices";
import { dayMonth, number } from "@/lib/format";

export const MARKET_PATH = "/app/mercado";
export const ALL_ZONES = "todas";
/** Year bands shown before «Ver los años anteriores». */
export const MARKET_VISIBLE_BANDS = 7;
/** Models listed on arrival, before choosing one. */
export const MARKET_TOP_MODELS = 12;
/** The weekly averages look at this many weeks. */
const AVERAGE_WEEKS = 4;

export type MarketZone = { id: string; label: string };
/** `people`: null when fewer than the minimum look for it. */
export type MarketModel = { make: string; model: string; active: number; people: number | null };
export type MarketModels = { weekStart: string; zone: string; zones: MarketZone[]; models: MarketModel[] };
export type MarketWeek = { weekStart: string; active: number; new: number; gone: number };
export type MarketBand = {
  yearFrom: number; yearTo: number; active: number;
  price: { median: number; p25: number; p75: number } | null;
  /** The band's median in the whole country; null there, or without enough prices. */
  countryMedian: number | null;
  /** Median days until a listing stopped being published, and how many ended. */
  days: { median: number; n: number } | null;
};
export type MarketReport = {
  make: string; model: string; zone: string; weekStart: string;
  people: number | null; peopleAsOf: string | null; peopleDays: number; minPeople: number;
  /** Oldest first; the last one is still being confirmed (its `gone` can grow). */
  weeks: MarketWeek[];
  /** Newest first. */
  bands: MarketBand[];
};

type Raw = Record<string, unknown>;
const object = (v: unknown): Raw | null => (v !== null && typeof v === "object" && !Array.isArray(v) ? (v as Raw) : null);
const count = (v: unknown): number | null => (typeof v === "number" && Number.isInteger(v) && v >= 0 ? v : null);
const positive = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) && v > 0 ? v : null);
const text = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v : null);
const day = (v: unknown): string | null => (typeof v === "string" && /^\d{4}-\d{2}-\d{2}$/.test(v) ? v : null);
const list = <T>(v: unknown, parse: (item: unknown) => T | null): T[] =>
  (Array.isArray(v) ? v.map(parse).filter((x): x is T => x !== null) : []);

/** null without a computed week (the job never ran) or for anything malformed. */
export function parseMarketModels(value: unknown): MarketModels | null {
  const v = object(value);
  const weekStart = day(v?.week_start);
  if (!v || !weekStart) return null;
  return {
    weekStart,
    zone: text(v.zone) ?? ALL_ZONES,
    zones: list(v.zones, (z) => {
      const id = text(object(z)?.id), label = text(object(z)?.label);
      return id && label ? { id, label } : null;
    }),
    models: list(v.models, (m) => {
      const o = object(m), make = text(o?.make), model = text(o?.model), active = count(o?.active);
      return make && model && active !== null ? { make, model, active, people: positive(o?.people) } : null;
    }),
  };
}

function parseBand(value: unknown): MarketBand | null {
  const v = object(value);
  const yearFrom = count(v?.year_from), yearTo = count(v?.year_to), active = count(v?.active);
  if (!v || !yearFrom || !yearTo || active === null) return null;
  const median = positive(v.median), p25 = positive(v.p25), p75 = positive(v.p75);
  const days = object(v.days), daysMedian = typeof days?.median === "number" && days.median >= 0 ? days.median : null;
  return {
    yearFrom, yearTo, active,
    price: median && p25 && p75 && p25 <= median && median <= p75 ? { median, p25, p75 } : null,
    countryMedian: positive(v.country_median),
    days: daysMedian !== null ? { median: daysMedian, n: count(days?.n) ?? 0 } : null,
  };
}

/** null for a model without stats or anything malformed. */
export function parseMarketReport(value: unknown): MarketReport | null {
  const v = object(value);
  const make = text(v?.make), model = text(v?.model), weekStart = day(v?.week_start);
  if (!v || !make || !model || !weekStart) return null;
  return {
    make, model, weekStart,
    zone: text(v.zone) ?? ALL_ZONES,
    people: positive(v.people),
    peopleAsOf: day(v.people_as_of),
    peopleDays: positive(v.people_days) ?? 90,
    minPeople: positive(object(v.min_n)?.people) ?? 3,
    weeks: list(v.weeks, (w) => {
      const o = object(w), start = day(o?.week_start), active = count(o?.active), fresh = count(o?.new), gone = count(o?.gone);
      return start && active !== null && fresh !== null && gone !== null ? { weekStart: start, active, new: fresh, gone } : null;
    }).sort((a, b) => a.weekStart.localeCompare(b.weekStart)),
    bands: list(v.bands, parseBand).sort((a, b) => b.yearFrom - a.yearFrom),
  };
}

export type MarketQuery = { make: string | null; model: string | null; zone: string };

/** ?marca=…&modelo=…&zona=…: a model needs its make. The database resolves an unknown zone to the whole country. */
export function marketQuery(params: Record<string, string | string[] | undefined>): MarketQuery {
  const one = (key: string) => {
    const value = params[key];
    return typeof value === "string" && value.trim() ? value.trim().slice(0, 80) : null;
  };
  const make = one("marca");
  return { make, model: make ? one("modelo") : null, zone: one("zona") ?? ALL_ZONES };
}

export function marketHref(q: Partial<MarketQuery>): string {
  const params = new URLSearchParams();
  if (q.make) params.set("marca", q.make);
  if (q.make && q.model) params.set("modelo", q.model);
  if (q.zone && q.zone !== ALL_ZONES) params.set("zona", q.zone);
  const query = params.toString();
  return query ? `${MARKET_PATH}?${query}` : MARKET_PATH;
}

export function zoneLabel(zones: MarketZone[], id: string): string {
  return zones.find((z) => z.id === id)?.label ?? MARKET.country;
}

/** What people look for most in the zone, or one make's models by supply. */
export function marketList(models: MarketModel[], make: string | null): MarketModel[] {
  if (make) {
    const key = make.toLowerCase();
    return models.filter((m) => m.make.toLowerCase() === key).sort((a, b) => b.active - a.active || a.model.localeCompare(b.model, "es"));
  }
  return models.filter((m) => m.people !== null)
    .sort((a, b) => (b.people ?? 0) - (a.people ?? 0) || b.active - a.active)
    .slice(0, MARKET_TOP_MODELS);
}

/** The average of the last 4 weeks, rounded; for `gone`, of the 4 already confirmed (never the last one). null without weeks. */
export function weeklyAverage(weeks: MarketWeek[], field: "new" | "gone"): number | null {
  const settled = field === "gone" ? weeks.slice(0, -1) : weeks;
  const last = settled.slice(-AVERAGE_WEEKS);
  return last.length ? Math.round(last.reduce((sum, w) => sum + w[field], 0) / last.length) : null;
}

const asDate = (iso: string) => new Date(`${iso}T12:00:00-03:00`);
const longDay = new Intl.DateTimeFormat("es-AR", { day: "numeric", month: "long", timeZone: "America/Argentina/Buenos_Aires" });

/** The Sunday of the week that starts on `weekStart`. */
function weekEnd(weekStart: string): Date {
  return new Date(asDate(weekStart).getTime() + 6 * 86_400_000);
}

/** «21 al 27 de diciembre», «28 de diciembre al 3 de enero». */
export function weekText(weekStart: string): string {
  const from = longDay.format(asDate(weekStart)), to = longDay.format(weekEnd(weekStart));
  const [day1, ...month1] = from.split(" "), month2 = to.split(" ").slice(1);
  return month1.join(" ") === month2.join(" ") ? `${day1} al ${to}` : `${from} al ${to}`;
}

/** «21/12»: the Monday of the week, for the charts' axis. */
export function weekTick(weekStart: string): string {
  return dayMonth(asDate(weekStart));
}

export function dateText(iso: string): string {
  return longDay.format(asDate(iso));
}

/** «2016-17» */
export function bandText(b: Pick<MarketBand, "yearFrom" | "yearTo">): string {
  return b.yearFrom === b.yearTo ? String(b.yearFrom) : `${b.yearFrom}-${String(b.yearTo).slice(-2)}`;
}

/** The bands with something to say, and the ones whose sample is too short for a price and for the days. */
export function splitBands(bands: MarketBand[]): { shown: MarketBand[]; short: MarketBand[] } {
  const says = (b: MarketBand) => b.price !== null || b.days !== null;
  return { shown: bands.filter(says), short: bands.filter((b) => !says(b)) };
}

/** «Sin datos suficientes para 2024-25, 2022-23 y 2006-07.» */
export function shortBandsText(short: MarketBand[]): string {
  return `${MARKET.noData} para ${new Intl.ListFormat("es-AR").format(short.map(bandText))}.`;
}

/** The band's median and its middle half, to the nearest USD 100. */
export function bandPrice(b: MarketBand): { median: string; range: string } | null {
  return b.price ? { median: guidePrice(b.price.median), range: guidePriceRange(b.price.p25, b.price.p75) } : null;
}

/** «4 % menos» (the page adds «que en el país»); null without both medians. */
export function versusCountry(b: MarketBand): string | null {
  if (!b.price || !b.countryMedian) return null;
  const diff = Math.round((b.price.median / b.countryMedian - 1) * 100);
  if (diff === 0) return "Igual";
  return `${Math.abs(diff)} % ${diff < 0 ? "menos" : "más"}`;
}

export function daysText(b: MarketBand): string | null {
  if (!b.days) return null;
  const days = Math.max(1, Math.round(b.days.median));
  return `${number(days)} ${days === 1 ? "día" : "días"}`;
}

export function peopleText(n: number): string {
  return `${number(n)} personas`;
}

/** Every text of the page and its locked version, linted in market-radar.test.ts. */
export const MARKET = {
  title: "Mercado",
  intro: "Elegí un modelo y una zona, y mirá a cuánto se publica, cuánta oferta hay y cuánta gente lo busca en Ese Auto.",
  country: "Todo el país",
  noData: "Sin datos suficientes",
  active: "Publicados",
  new: "Nuevos por semana",
  gone: "Terminados por semana",
  people: "Lo buscan",
  prices: "A cuánto se publica, por año",
  pricesText: "La mediana es el precio del medio. El rango es entre cuánto pide la mitad de los avisos, sin contar los más baratos ni los más caros.",
  weekly: "Semana a semana",
  topTitle: "Lo que más buscan",
  lockedText: "El reporte de mercado viene con Pro. Elegís un modelo y una zona, y ves:",
  lockedItems: [
    "El precio publicado por año: la mediana y entre cuánto pide la mitad de los avisos",
    "Cuántos hay publicados, y cuántos se suman y terminan por semana",
    "Cuántos días quedan publicados los avisos",
    "Cuánta gente lo busca en Ese Auto",
  ],
  error: "No pudimos cargar el mercado. Probá de nuevo en un rato.",
  notReady: "Todavía estamos juntando los datos del mercado.",
  noModel: "Todavía no tenemos datos de este modelo. Elegí otro.",
  emptyTop: "Por ahora ningún modelo tiene suficientes personas buscándolo en esta zona. Elegí uno para ver sus precios y su oferta.",
  emptyMake: "Por ahora no tenemos suficientes avisos de esta marca. Elegí otra.",
  shortBands: "Sin datos suficientes: hay muy pocos avisos de cada año para mostrar un precio.",
  seeCountry: "Ver todo el país",
  emptyBands: "No hay avisos publicados de este modelo en esta zona.",
  provisional: "En «Terminados», la última semana puede subir: algunos portales tardan unos días en confirmar que un aviso terminó.",
} as const;

/** «Cómo leer estos datos», at the foot of a report. */
export function marketNotes(r: Pick<MarketReport, "peopleDays" | "minPeople" | "zone">): string[] {
  return [
    "Son precios publicados, en dólares al tipo de cambio del día. No son precios de venta, y no contamos anticipos ni cuotas.",
    "Que un aviso termine quiere decir que dejó de estar publicado, no que el auto se vendió. Lo contamos solo en los portales donde podemos confirmarlo, así que puede haber más.",
    "Sumamos portales con el tiempo: parte de lo que cambia de una semana a otra puede venir de ahí.",
    `«Lo buscan» cuenta personas con una búsqueda activa, o creada en los últimos ${r.peopleDays} días, ${r.zone === ALL_ZONES ? "en cualquier zona" : "que incluye esta zona o todo el país"}. Lo mostramos desde ${r.minPeople} personas, y nunca decimos quiénes son.`,
  ];
}
