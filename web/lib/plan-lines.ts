/**
 * What the plan cards and the comparison table say, from app_config.plan_limits
 * (docs/PLANES_2026-10.md, 30/12/2026): each plan is the previous one plus what
 * it adds. «Todo lo de Particular, más:» is only written while it is true: with
 * a limit or a switch the previous plan has and this one doesn't, the card
 * lists everything it includes instead. Pure: the cards, the table and the
 * tests share it.
 */
import type { DealerProgram } from "@/lib/dealer-program";
import { alertsText, inWords, MAX_EXTRA_LOCATIONS, PLAN_NAMES, type PlanCaps, type PlanLimitsConfig, type PlanTier, resultsText, searchesText, thresholdFeature } from "@/lib/pro";

export const PLAN_LINES = {
  price: "Precio comparado con autos parecidos",
  signals: "Señales para revisar y preguntas para el vendedor",
  history: "Histórico de precio y favoritos",
  totalCost: "Costo total estimado, con transferencia y patente",
  modelLess: "Búsqueda por carrocería, sin elegir modelo",
  compare: "Comparador: hasta 4 favoritos lado a lado",
  margin: "Margen estimado de reventa, y avisos desde el margen que elijas",
  seller: "Filtro estricto: solo particulares",
  contactEmail: "Mensaje listo para el vendedor en el mail de cada oportunidad",
  market: "Reporte de mercado por modelo y zona: precios, oferta y cuánta gente lo busca",
} as const;

/** What a card lists: a first line («Todo lo de Particular, más:») and what follows it. */
export type PlanBlock = { lead: string; items: string[] };

const TIERS = ["free", "pass", "pro"] as const;
const PREVIOUS: Record<Exclude<PlanTier, "free">, PlanTier> = { pass: "free", pro: "pass" };
const PREVIOUS_NAME: Record<PlanTier, string> = { free: "la prueba", pass: PLAN_NAMES.pass, pro: PLAN_NAMES.pro };

/** The features a plan has or hasn't, in the order the cards list them, with their line. */
const FLAGS: [keyof PlanCaps, string][] = [
  ["totalCost", PLAN_LINES.totalCost],
  ["modelLessSearch", PLAN_LINES.modelLess],
  ["compareSaved", PLAN_LINES.compare],
  ["dealerMargin", PLAN_LINES.margin],
  ["sellerFilter", PLAN_LINES.seller],
  ["contactEmail", PLAN_LINES.contactEmail],
  ["marketRadar", PLAN_LINES.market],
];

/** null is «no cap». */
const covers = (cap: number | null | undefined, other: number | null | undefined) => cap == null || (other != null && cap >= other);

/** Whether `caps` gives everything `base` gives: what «Todo lo de…» claims. */
export function includesPlan(caps: PlanCaps, base: PlanCaps): boolean {
  return caps.maxProfiles >= base.maxProfiles
    && covers(caps.immediateAlertsPerDay, base.immediateAlertsPerDay)
    && covers(caps.maxVisibleResults, base.maxVisibleResults)
    && covers(caps.maxTotalResults, base.maxTotalResults)
    && covers(caps.maxLocations, base.maxLocations)
    && (caps.thresholdAlerts || !base.thresholdAlerts)
    && FLAGS.every(([flag]) => Boolean(caps[flag]) || !base[flag]);
}

/** «Varias zonas en cada búsqueda, o todo el país»; with a cap, the cap. */
export function zonesText(caps: PlanCaps): string {
  if (caps.maxLocations == null) return "Varias zonas en cada búsqueda, o todo el país";
  return caps.maxLocations === 1 ? "Una zona por búsqueda, o todo el país" : `Hasta ${inWords(caps.maxLocations)} zonas en cada búsqueda, o todo el país`;
}

/** Said once over the cards, so it is read whichever card is on screen. null while some plan has a cap. */
export function zonesForAllText(limits: PlanLimitsConfig): string | null {
  return TIERS.every((t) => limits[t].maxLocations == null) ? "En todos los planes podés buscar en varias zonas a la vez, o en todo el país." : null;
}

function alertLine(caps: PlanCaps): string {
  return caps.thresholdAlerts ? thresholdFeature(caps) : alertsText(caps);
}

/**
 * A plan's card. `results`: the trial's own words for its publications
 * (they depend on app_config.trial_reserve), else plan_limits'.
 */
export function planBlock(limits: PlanLimitsConfig, tier: PlanTier, results?: string): PlanBlock {
  const caps = limits[tier];
  const base = tier === "free" ? null : limits[PREVIOUS[tier]];
  if (base && tier !== "free" && includesPlan(caps, base)) {
    return {
      lead: `Todo lo de ${PREVIOUS_NAME[PREVIOUS[tier]]}, más:`,
      items: [
        searchesText(caps),
        ...(resultsText(caps) !== resultsText(base) ? [resultsText(caps)] : []),
        // The digest is already in the plan before.
        ...(alertLine(caps) !== alertLine(base) ? [alertLine(caps).replace(" y resumen diario", "")] : []),
        ...(caps.maxLocations !== base.maxLocations ? [zonesText(caps)] : []),
        ...FLAGS.filter(([flag]) => caps[flag] && !base[flag]).map(([, line]) => line),
      ],
    };
  }
  return {
    lead: tier === "free" ? "Para empezar:" : "Incluye:",
    items: [
      searchesText(caps, tier !== "free"),
      results ?? resultsText(caps),
      alertLine(caps),
      zonesText(caps),
      PLAN_LINES.price,
      PLAN_LINES.signals,
      ...FLAGS.filter(([flag]) => caps[flag]).map(([, line]) => line),
      PLAN_LINES.history,
    ],
  };
}

/** Pro's «Si tenés agencia:»: the agencies' panel, only while it is on. */
export function dealerLines(program: Pick<DealerProgram, "enabled" | "channelEnabled"> | null | undefined): string[] {
  if (!program?.enabled) return [];
  return [
    "Tu stock contra el mercado: precio, días en stock y cuánta gente lo busca",
    "Qué comprar: modelos que buscan en tu zona y no tenés",
    ...(program.channelEnabled ? ["Tus autos les llegan a los compradores que los buscan"] : []),
  ];
}

export type PlanCell = boolean | string;
export type PlanRow = { label: string; hint?: string; cells: Record<PlanTier, PlanCell> };
export type PlanGroup = { title: string; rows: PlanRow[] };

const all = { free: true, pass: true, pro: true };
const onlyPro = { free: false, pass: false, pro: true };

/** The table under the cards: every feature and which plan has it. A feature no plan has is left out. */
export function planComparison(limits: PlanLimitsConfig, program?: Pick<DealerProgram, "enabled" | "channelEnabled"> | null): PlanGroup[] {
  const cells = (cell: (caps: PlanCaps) => PlanCell) => ({ free: cell(limits.free), pass: cell(limits.pass), pro: cell(limits.pro) });
  const groups: PlanGroup[] = [
    {
      title: "Buscar",
      rows: [
        { label: "Búsquedas activas", cells: cells((c) => String(c.maxProfiles)) },
        { label: "Publicaciones", cells: cells((c) => (c.maxTotalResults != null ? `${c.maxTotalResults} en total` : c.maxVisibleResults == null ? "Todas" : `${c.maxVisibleResults} por búsqueda`)) },
        { label: "Zonas en cada búsqueda", hint: "O todo el país.", cells: cells((c) => `Hasta ${Math.min(c.maxLocations ?? Infinity, MAX_EXTRA_LOCATIONS + 1)}`) },
        { label: PLAN_LINES.modelLess, cells: cells((c) => c.modelLessSearch) },
        { label: "Filtro estricto de vendedor", hint: "Solo particulares o solo agencias. Si el aviso no dice quién vende, pasa con menos puntaje.", cells: cells((c) => c.sellerFilter) },
      ],
    },
    {
      title: "Avisos por mail",
      rows: [
        { label: "Avisos inmediatos por día", cells: cells((c) => (c.immediateAlertsPerDay == null ? "Sin tope" : c.immediateAlertsPerDay > 0 ? `Hasta ${c.immediateAlertsPerDay}` : false)) },
        { label: "Al instante, solo desde el descuento que elijas", hint: "Si lo activás, el resto va al resumen diario.", cells: cells((c) => c.thresholdAlerts) },
        { label: "Resumen diario", cells: all },
        { label: "Bajas de precio de tus favoritos", cells: all },
      ],
    },
    {
      title: "Decidir",
      rows: [
        { label: PLAN_LINES.price, cells: all },
        { label: PLAN_LINES.signals, cells: all },
        { label: PLAN_LINES.history, cells: all },
        { label: "Costo total estimado", hint: "Con transferencia y patente.", cells: cells((c) => c.totalCost) },
        { label: "Comparar favoritos lado a lado", hint: "De 2 a 4 autos.", cells: cells((c) => c.compareSaved) },
      ],
    },
    {
      title: "Revender",
      rows: [
        { label: "Margen estimado de reventa", hint: "Con avisos desde el margen que elijas.", cells: cells((c) => c.dealerMargin) },
        { label: PLAN_LINES.contactEmail, cells: cells((c) => c.contactEmail) },
        { label: "Reporte de mercado por modelo y zona", hint: "Precios publicados, oferta y cuánta gente lo busca.", cells: cells((c) => c.marketRadar) },
      ],
    },
    ...(program?.enabled ? [{
      title: "Si tenés agencia",
      rows: [
        { label: "Tu stock contra el mercado", hint: "Lo cargás con tu planilla o a mano.", cells: onlyPro },
        { label: "Cuánta gente busca cada auto tuyo", cells: onlyPro },
        { label: "Qué comprar según lo que buscan en tu zona", cells: onlyPro },
        ...(program.channelEnabled ? [{ label: "Tus autos les llegan a los compradores que los buscan", cells: onlyPro }] : []),
      ],
    }] : []),
  ];
  return groups
    .map((g) => ({ ...g, rows: g.rows.filter((r) => TIERS.some((t) => r.cells[t] !== false)) }))
    .filter((g) => g.rows.length);
}
