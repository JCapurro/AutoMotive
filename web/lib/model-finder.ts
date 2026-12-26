/**
 * Asistente «¿No sabés qué auto?» (/elegir), versión 1
 * (docs/superpowers/specs/2026-12-05-asistente-elegir-modelo-design.md).
 *
 * Five answers in, three to five models out, with fixed rules (no AI): the
 * market comes from public.model_finder_market (market_stats, confirm_sources
 * only, the catalog and model_traits). Pure: the page and the tests share it.
 */

export const MODEL_FINDER_PATH = "/elegir";

/** The page's words: short and in positive. */
export const MODEL_FINDER_COPY = {
  title: "¿No sabés qué modelo? Te ayudo",
  intro: "Cinco preguntas y te mostramos los modelos que te alcanzan, con lo que piden hoy y cuántos hay a la venta.",
  metaDescription: "Cinco preguntas: presupuesto, uso, cuántos viajan, caja y lo que más te importa. Te mostramos los modelos que te alcanzan y te avisamos cuando aparece uno a buen precio.",
  /** The links from the home and the search form. */
  entry: "¿No sabés qué modelo? Te ayudo",
  /** The home's card under the search (Juan, 07/12). */
  entryTitle: "¿No sabés qué modelo?",
  entryHint: "Cinco preguntas y te mostramos cuáles te alcanzan.",
};

export type ModelFinderConfig = {
  /** /elegir answers and the entrances show; off: 404 and no links. */
  enabled: boolean;
  /** Listings of a year band needed to recommend it. */
  minSupply: number;
};

/** app_config.model_finder; off without the row or when it couldn't be read. events_per_minute is the database's. */
export function modelFinderConfig(raw: unknown): ModelFinderConfig {
  const v = raw && typeof raw === "object" ? (raw as Record<string, unknown>) : {};
  const n = Number(v.min_supply ?? 5);
  return { enabled: v.enabled === true, minSupply: Number.isInteger(n) && n >= 1 ? n : 5 };
}

/**
 * «Buscar este» leaves this cookie for a day (make and model): the search it
 * leads to, created on another page, is logged as model_finder_search_created.
 */
export const FINDER_COOKIE = "ea_model_finder";
export const FINDER_COOKIE_MAX_AGE = 24 * 60 * 60;

export function finderCookieValue(make: string, model: string): string {
  return encodeURIComponent(`${make}|${model}`.slice(0, 120));
}

export function parseFinderCookie(value: string | undefined): { make: string; model: string } | null {
  if (!value) return null;
  let text: string;
  try {
    text = decodeURIComponent(value);
  } catch {
    return null;
  }
  const [make, model, ...rest] = text.split("|");
  return make && model && rest.length === 0 ? { make: make.slice(0, 60), model: model.slice(0, 60) } : null;
}

export type Use = "ciudad" | "ruta" | "ambas" | "trabajo";
export type People = "1-2" | "3-4" | "5+";
export type Gearbox = "manual" | "automatica" | "igual";
export type Priority = "valor" | "venta" | "mantenimiento" | "consumo" | "espacio";

export type Budget = { id: string; minUsd: number; maxUsd: number | null };

/** The budget question's buttons, in dollars (the page also shows them in pesos). */
export const BUDGETS: Budget[] = [
  { id: "hasta-8", minUsd: 0, maxUsd: 8_000 },
  { id: "8-12", minUsd: 8_000, maxUsd: 12_000 },
  { id: "12-16", minUsd: 12_000, maxUsd: 16_000 },
  { id: "16-22", minUsd: 16_000, maxUsd: 22_000 },
  { id: "22-30", minUsd: 22_000, maxUsd: 30_000 },
  { id: "30-mas", minUsd: 30_000, maxUsd: null },
];

const AR = new Intl.NumberFormat("es-AR");

/** Millions of pesos, to the half: 11,5. */
function millions(usd: number, rate: number): string {
  return new Intl.NumberFormat("es-AR", { maximumFractionDigits: 1 }).format(Math.round((usd * rate) / 500_000) / 2);
}

/** A budget button: in dollars, or in pesos at today's rate. */
export function budgetLabel(b: Budget, currency: "USD" | "ARS", rate: number | null): string {
  if (currency === "ARS" && rate && rate > 0) {
    if (b.minUsd === 0 && b.maxUsd != null) return `Hasta $ ${millions(b.maxUsd, rate)} millones`;
    if (b.maxUsd == null) return `Más de $ ${millions(b.minUsd, rate)} millones`;
    return `$ ${millions(b.minUsd, rate)} a ${millions(b.maxUsd, rate)} millones`;
  }
  if (b.minUsd === 0 && b.maxUsd != null) return `Hasta USD ${AR.format(b.maxUsd)}`;
  if (b.maxUsd == null) return `Más de USD ${AR.format(b.minUsd)}`;
  return `USD ${AR.format(b.minUsd)} a ${AR.format(b.maxUsd)}`;
}

export const USES: { id: Use; label: string }[] = [
  { id: "ciudad", label: "Ciudad" },
  { id: "ruta", label: "Ruta" },
  { id: "ambas", label: "Las dos" },
  { id: "trabajo", label: "Trabajo o carga" },
];

export const PEOPLE: { id: People; label: string }[] = [
  { id: "1-2", label: "1 o 2" },
  { id: "3-4", label: "3 o 4" },
  { id: "5+", label: "5 o más" },
];

export const GEARBOXES: { id: Gearbox; label: string }[] = [
  { id: "manual", label: "Manual" },
  { id: "automatica", label: "Automática" },
  { id: "igual", label: "Me da igual" },
];

export const PRIORITIES: { id: Priority; label: string }[] = [
  { id: "valor", label: "Que no pierda valor" },
  { id: "venta", label: "Que se venda rápido" },
  { id: "mantenimiento", label: "Mantenimiento barato" },
  { id: "consumo", label: "Que gaste poco" },
  { id: "espacio", label: "Espacio y comodidad" },
];

export const MAX_PRIORITIES = 2;

export type Answers = {
  budget: string;
  use: Use;
  people: People;
  gearbox: Gearbox;
  priorities: Priority[];
};

export type MarketBand = { year_from: number; zone: string; active: number; median_usd: number; days: number | null };
export type MarketModel = {
  make: string;
  model: string;
  body_types: string[];
  transmissions: string[];
  fuels: string[];
  timing_belt: boolean | null;
  seats: number | null;
  segment: string | null;
  length_mm: number | null;
  fuel_l_100km: number | null;
  bands: MarketBand[];
};

export type Pick = {
  make: string;
  model: string;
  /** The newest 2-year band the budget reaches: yearFrom and yearFrom + 1. */
  yearFrom: number;
  yearTo: number;
  /** That band's median asking price, in dollars. */
  priceUsd: number;
  /** Listings of that band on sale, in the visitor's zone (nearby) or the whole country. */
  active: number;
  nearby: boolean;
  /** Median days until listings of that band stopped being published; null without data or below MIN_TRUSTED_DAYS. */
  days: number | null;
  /** One positive line: why this one. */
  reason: string;
  /** What «Buscar este» writes in the search form. */
  prompt: string;
};

export type Recommendation = { picks: Pick[]; budget: Budget };

/** The answers' shape, checked on the server (any field may come from anyone). */
export function parseAnswers(raw: unknown): Answers | null {
  if (!raw || typeof raw !== "object") return null;
  const v = raw as Record<string, unknown>;
  const budget = BUDGETS.find((b) => b.id === v.budget);
  const use = USES.find((u) => u.id === v.use);
  const people = PEOPLE.find((p) => p.id === v.people);
  const gearbox = GEARBOXES.find((g) => g.id === v.gearbox);
  if (!budget || !use || !people || !gearbox || !Array.isArray(v.priorities)) return null;
  const priorities = [...new Set(v.priorities)].filter((p): p is Priority => PRIORITIES.some((x) => x.id === p));
  if (priorities.length !== v.priorities.length || priorities.length > MAX_PRIORITIES) return null;
  return { budget: budget.id, use: use.id, people: people.id, gearbox: gearbox.id, priorities };
}

/** Body types each answer allows: use and passengers decide them (spec, «Cómo elige» 1). */
export function allowedBodies(use: Use, people: People): Set<string> {
  if (use === "trabajo") return new Set(["pickup", "utilitario"]);
  if (people === "5+") return new Set(["suv", "rural", "monovolumen"]);
  if (use === "ciudad" && people === "1-2") return new Set(["hatchback", "sedan"]);
  return new Set(["hatchback", "sedan", "suv", "rural", "monovolumen"]);
}

function fitsPeople(m: MarketModel, people: People): boolean {
  if (m.seats == null) return true;
  if (people === "5+") return m.seats >= 5;
  if (people === "3-4") return m.seats >= 4;
  return true;
}

function fitsGearbox(m: MarketModel, gearbox: Gearbox): boolean {
  if (gearbox === "igual" || m.transmissions.length === 0) return true;
  return m.transmissions.includes(gearbox === "manual" ? "manual" : "automatic");
}

/**
 * Bands to trust: one cheaper than the band before it (two years older, same
 * zone) is out. A new band full of down payments or «anticipos» looks like
 * that (Cronos 2026 at USD 10.089 after 2024 at 14.540), and a newer car
 * asked for less than an older one is not what the median should say.
 */
export function trustedBands(bands: MarketBand[]): MarketBand[] {
  const byZone = new Map<string, MarketBand[]>();
  for (const b of bands) byZone.set(b.zone, [...(byZone.get(b.zone) ?? []), b]);
  const kept: MarketBand[] = [];
  for (const series of byZone.values()) {
    const sorted = [...series].sort((a, b) => a.year_from - b.year_from);
    sorted.forEach((b, i) => {
      const older = sorted[i - 1];
      if (!older || b.median_usd >= older.median_usd * 0.98) kept.push(b);
    });
  }
  return kept;
}

/**
 * The newest band whose median fits the budget, with enough on sale. A model
 * whose newest fitting band is far below the budget's floor is another class
 * of car: left out (it would be the cheap pick of a bigger budget).
 */
export function pickBand(bands: MarketBand[], budget: Budget, minSupply: number): MarketBand | null {
  const fit = bands
    .filter((b) => (budget.maxUsd == null || b.median_usd <= budget.maxUsd) && b.active >= minSupply)
    .sort((a, b) => b.year_from - a.year_from)[0];
  if (!fit) return null;
  if (budget.minUsd > 0 && fit.median_usd < budget.minUsd * 0.75) return null;
  return fit;
}

/**
 * Value lost per year of age, from the country's bands (3 or more): the slope
 * of ln(median) over the band's year, as a share. Null with fewer bands.
 */
export function yearlyDrop(bands: MarketBand[]): number | null {
  const pts = bands.filter((b) => b.zone === "todas" && b.median_usd > 0);
  if (pts.length < 3) return null;
  const n = pts.length;
  const mx = pts.reduce((s, b) => s + b.year_from, 0) / n;
  const my = pts.reduce((s, b) => s + Math.log(b.median_usd), 0) / n;
  let num = 0;
  let den = 0;
  for (const b of pts) {
    num += (b.year_from - mx) * (Math.log(b.median_usd) - my);
    den += (b.year_from - mx) ** 2;
  }
  if (den === 0) return null;
  // Newer is dearer: a positive slope; the drop per year of age is 1 − e^(−slope).
  return 1 - Math.exp(-num / den);
}

/**
 * Below this, a band's median days says more about how it is measured than
 * about the car: few cases, only listings that already ended, and Mercado
 * Libre's private listings expiring at day 28–30 whether sold or not (on
 * 2026-12-26, 7 bands said 0 days and 15 under 10, all with fewer than 30
 * cases). Such a band counts as having no data: no line, no points.
 */
export const MIN_TRUSTED_DAYS = 10;

/** The band's days when they can be trusted, else null. */
export function trustedDays(days: number | null | undefined): number | null {
  return days != null && Number.isFinite(days) && days >= MIN_TRUSTED_DAYS ? days : null;
}

/**
 * The «venta» strength, without a number: the median days cannot promise how
 * long one car takes, and a listing that ended was not necessarily sold.
 * Pending Juan's approval on screen.
 */
export const VENTA_LINE = "sus avisos duran menos publicados que la mayoría";

type Candidate = {
  m: MarketModel;
  band: MarketBand;
  nearby: boolean;
  days: number | null;
  drop: number | null;
  total: number;
  electric: boolean;
};

/** Min–max to 0..1 over the candidates; missing values sit in the middle. */
function scale(values: (number | null)[], higherIsBetter: boolean): number[] {
  const known = values.filter((v): v is number => v != null && Number.isFinite(v));
  const lo = Math.min(...known);
  const hi = Math.max(...known);
  return values.map((v) => {
    if (v == null || !Number.isFinite(v) || known.length === 0) return 0.5;
    if (hi === lo) return 1;
    const t = (v - lo) / (hi - lo);
    return higherIsBetter ? t : 1 - t;
  });
}

const capitalize = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const usd = (n: number) => `USD ${new Intl.NumberFormat("es-AR").format(n)}`;

/** «Busco un Fiat Cronos 2020 a 2023 hasta USD 16.000»: the search form reads it as always. */
export function searchPrompt(make: string, model: string, yearFrom: number, yearTo: number, maxUsd: number | null): string {
  const price = maxUsd == null ? "" : ` hasta ${usd(maxUsd)}`;
  return `Busco un ${make} ${model} ${yearFrom - 2} a ${yearTo}${price}`;
}

/**
 * The picks: filter (budget in the zone with the country as fallback, minimum
 * supply, gearbox, body by use and passengers), score by the priorities, keep
 * up to `limit` with at most two of a make.
 */
export function recommend(
  market: MarketModel[],
  answers: Answers,
  opts: { zone: string | null; minSupply?: number; limit?: number; currentYear?: number } = { zone: null },
): Recommendation {
  const budget = BUDGETS.find((b) => b.id === answers.budget) ?? BUDGETS[0];
  const minSupply = opts.minSupply ?? 5;
  const limit = opts.limit ?? 5;
  const currentYear = opts.currentYear ?? new Date().getFullYear();
  const bodies = allowedBodies(answers.use, answers.people);
  const zone = opts.zone && opts.zone !== "todas" ? opts.zone : null;

  const candidates: Candidate[] = [];
  for (const m of market) {
    if (!m.body_types.some((b) => bodies.has(b))) continue;
    if (!fitsPeople(m, answers.people) || !fitsGearbox(m, answers.gearbox)) continue;
    const bands = trustedBands(m.bands);
    const country = bands.filter((b) => b.zone === "todas");
    const local = zone ? bands.filter((b) => b.zone === zone) : [];
    const near = zone ? pickBand(local, budget, minSupply) : null;
    const band = near ?? pickBand(country, budget, minSupply);
    if (!band) continue;
    const sameYear = country.find((b) => b.year_from === band.year_from);
    candidates.push({
      m,
      band,
      nearby: near != null,
      days: trustedDays(sameYear?.days) ?? trustedDays(band.days),
      drop: yearlyDrop(bands),
      total: country.reduce((s, b) => s + b.active, 0),
      electric: m.fuels.length > 0 && m.fuels.every((f) => f === "electrico"),
    });
  }
  if (candidates.length === 0) return { picks: [], budget };

  const supply = scale(candidates.map((c) => Math.log(c.band.active)), true);
  const year = scale(candidates.map((c) => c.band.year_from), true);
  const valor = scale(candidates.map((c) => c.drop), false);
  const venta = scale(candidates.map((c) => c.days), false);
  const common = scale(candidates.map((c) => Math.log(Math.max(c.total, 1))), true);
  const fuelKnown = candidates.map((c) => c.m.fuel_l_100km).filter((v): v is number => v != null);
  const lowest = fuelKnown.length ? Math.min(...fuelKnown) : null;
  const consumo = scale(candidates.map((c) => (c.electric ? lowest : c.m.fuel_l_100km)), false);
  const length = scale(candidates.map((c) => c.m.length_mm), true);
  const seats = scale(candidates.map((c) => c.m.seats), true);

  const chain = (c: Candidate) => (c.m.timing_belt === false ? 1 : c.m.timing_belt === true ? 0 : 0.5);
  const parts: Record<Priority, (i: number) => number> = {
    valor: (i) => valor[i],
    venta: (i) => venta[i],
    mantenimiento: (i) => 0.5 * chain(candidates[i]) + 0.5 * common[i],
    consumo: (i) => consumo[i],
    espacio: (i) => 0.6 * length[i] + 0.4 * seats[i],
  };
  const chosen = answers.priorities;
  const weight = (p: Priority) => (chosen.length === 0 ? 0.4 : chosen.includes(p) ? 2 : 0);

  const scored = candidates.map((c, i) => {
    let score = supply[i] + 0.5 * year[i];
    for (const p of PRIORITIES) score += weight(p.id) * parts[p.id](i);
    return { c, i, score };
  });
  scored.sort((a, b) => b.score - a.score || `${a.c.m.make} ${a.c.m.model}`.localeCompare(`${b.c.m.make} ${b.c.m.model}`, "es"));

  const perMake = new Map<string, number>();
  const picks: Pick[] = [];
  for (const { c, i } of scored) {
    if (picks.length >= limit) break;
    const n = perMake.get(c.m.make) ?? 0;
    if (n >= 2) continue;
    perMake.set(c.m.make, n + 1);
    const yearTo = Math.min(c.band.year_from + 1, currentYear);
    picks.push({
      make: c.m.make,
      model: c.m.model,
      yearFrom: c.band.year_from,
      yearTo,
      priceUsd: c.band.median_usd,
      active: c.band.active,
      nearby: c.nearby,
      days: c.days,
      reason: reasonLine(c, i, { valor, venta, consumo, length, seats, chain: chain(c), common: common[i] }, chosen),
      prompt: searchPrompt(c.m.make, c.m.model, c.band.year_from, yearTo, budget.maxUsd),
    });
  }
  return { picks, budget };
}

/**
 * One line in positive: the strengths that answer the chosen priorities (only
 * when the model is good at them among the candidates), then how many are on
 * sale. «Pierde poco valor por año y hay 140 a la venta cerca tuyo».
 */
function reasonLine(
  c: Candidate,
  i: number,
  s: { valor: number[]; venta: number[]; consumo: number[]; length: number[]; seats: number[]; chain: number; common: number },
  chosen: Priority[],
): string {
  const strengths: string[] = [];
  const order: Priority[] = chosen.length ? chosen : ["valor", "mantenimiento", "consumo", "venta", "espacio"];
  for (const p of order) {
    if (strengths.length >= (chosen.length ? 2 : 1)) break;
    const line = strength(p, c, i, s);
    if (line) strengths.push(line);
  }
  const fmt = new Intl.NumberFormat("es-AR");
  const sale = `hay ${fmt.format(c.band.active)} a la venta ${c.nearby ? "cerca tuyo" : "en el país"}`;
  return strengths.length ? `${capitalize(strengths.join(", "))} y ${sale}` : capitalize(sale);
}

function strength(
  p: Priority,
  c: Candidate,
  i: number,
  s: { valor: number[]; venta: number[]; consumo: number[]; length: number[]; seats: number[]; chain: number; common: number },
): string | null {
  const good = 0.6;
  if (p === "valor") return c.drop != null && s.valor[i] >= good ? "pierde poco valor por año" : null;
  if (p === "venta") return c.days != null && s.venta[i] >= good ? VENTA_LINE : null;
  if (p === "mantenimiento") {
    if (s.chain === 1) return "distribución por cadena";
    return s.common >= good ? "repuestos y talleres en todos lados" : null;
  }
  if (p === "consumo") {
    if (c.electric) return "es eléctrico: no gasta nafta";
    const l = c.m.fuel_l_100km;
    return l != null && s.consumo[i] >= good ? `gasta unos ${String(l).replace(".", ",")} litros cada 100 km` : null;
  }
  if (c.m.seats != null && c.m.seats >= 7) return "lleva hasta 7";
  return 0.6 * s.length[i] + 0.4 * s.seats[i] >= good ? "es amplio por dentro" : null;
}
