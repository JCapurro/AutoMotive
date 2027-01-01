/**
 * TPA-13 (docs/BACKLOG_TUPROXIMOAUTO_2026-12.md): 2 to 4 saved cars side by
 * side, /app/saved/comparar. What each ad says and what the cards and the
 * listing page already show, in rows; it tells the differences and never
 * picks a winner (no score, no «mejor»). Pure: the server builds the facts
 * (lib/compare-data.ts), the page draws them and the tests share it.
 */
import { money, number } from "@/lib/format";
import { PLAN_NAMES, type PlanLimitsConfig } from "@/lib/pro";

export const COMPARE_MIN = 2;
export const COMPARE_MAX = 4;

export const COMPARE = {
  title: "Comparar",
  intro: "Lo que informa cada aviso, uno al lado del otro. En negrita, lo que cambia.",
  back: "Guardados",
  check: "Comparar",
  clear: "Borrar",
  one: "Elegí otro para comparar",
  counted: "{n} de {max} elegidos",
  full: "Hasta {max} autos a la vez. Sacá uno para elegir otro.",
  go: "Comparar {n} autos",
  onlyChanges: "Ver solo lo que cambia",
  same: "Igual",
  noChanges: "Los avisos informan lo mismo en todo lo que comparamos.",
  missing: "No lo informa",
  noData: "Sin datos suficientes",
  gone: "Ya no está disponible",
  remove: "Quitar",
  open: "Ver detalle",
  column: ["Primer auto", "Segundo auto"],
  tooFew: "Elegí al menos dos autos de tus guardados para verlos lado a lado.",
  choose: "Elegir autos",
  failed: "No pudimos cargar la comparación. Probá de nuevo en un rato.",
  lockedText: "Poné hasta {max} de tus guardados lado a lado: precio frente a autos parecidos, costo total, kilómetros, versión y señales para revisar.",
  lockedPlan: "Disponible con {plans}.",
  lockedCta: "Ver planes",
} as const;

/** What a row says of one car. `missing`: the ad doesn't say it, or there is not enough to compute it. */
export type CompareFact = {
  text: string;
  note?: string;
  missing?: boolean;
  /** «Conviene verificar»: one line per flag instead of `text`. */
  flags?: { text: string; warning: boolean }[];
  /** The number behind the text, for the difference between cars. */
  n?: number | null;
};

const ROWS = [
  ["price", "Precio publicado"],
  ["gap", "Frente a autos parecidos"],
  ["cost", "Costo total estimado"],
  ["drops", "Bajas de precio"],
  ["year", "Año"],
  ["km", "Kilómetros"],
  ["trim", "Versión"],
  ["transmission", "Caja"],
  ["fuel", "Combustible"],
  ["color", "Color"],
  ["seller", "Vendedor"],
  ["location", "Ubicación"],
  ["age", "Publicación"],
  ["flags", "Conviene verificar"],
] as const;
export type CompareKey = (typeof ROWS)[number][0];

export type CompareCar = {
  id: number;
  name: string;
  /** «Ford Fiesta», to know whether they are all the same one. */
  model: string | null;
  image: string | null;
  gone: boolean;
  facts: Record<CompareKey, CompareFact>;
};

export type CompareRow = {
  key: CompareKey;
  label: string;
  cells: CompareFact[];
  /** Every car says the same, or none says it: nothing to tell apart. */
  same: boolean;
  /** «USD 1.200 de diferencia»: between the highest and the lowest, when all have the number. */
  spread: string | null;
};

const SPREAD: Partial<Record<CompareKey, (diff: number) => string>> = {
  price: (d) => `${money(d, "USD")} de diferencia`,
  km: (d) => `${number(d)} km de diferencia`,
  year: (d) => `${d} ${d === 1 ? "año" : "años"} de diferencia`,
};

const plain = (fact: CompareFact) =>
  (fact.flags ? fact.flags.map((f) => f.text).join("\n") : `${fact.text}\n${fact.note ?? ""}`).trim().toLocaleLowerCase("es-AR");

function spread(key: CompareKey, cells: CompareFact[]): string | null {
  const say = SPREAD[key];
  const values = cells.map((c) => c.n).filter((n): n is number => n != null);
  if (!say || values.length < cells.length) return null;
  const diff = Math.round(Math.max(...values) - Math.min(...values));
  return diff > 0 ? say(diff) : null;
}

export function compareRows(cars: readonly CompareCar[]): CompareRow[] {
  return ROWS.map(([key, label]) => {
    const cells = cars.map((c) => c.facts[key]);
    const missing = cells.filter((c) => c.missing).length;
    const same = missing === cells.length || (missing === 0 && new Set(cells.map(plain)).size === 1);
    return { key, label, cells, same, spread: spread(key, cells) };
  });
}

/** `?autos=12,34`: the distinct listing ids, in order, COMPARE_MAX at most; anything else is left out. */
export function parseCompareIds(value: unknown): number[] {
  if (typeof value !== "string") return [];
  const ids = value.split(",").filter((v) => /^\d{1,15}$/.test(v)).map(Number).filter((n) => n > 0);
  return [...new Set(ids)].slice(0, COMPARE_MAX);
}

export const compareHref = (ids: readonly number[]) => `/app/saved/comparar?autos=${ids.join(",")}`;
/** Back to the saved list with these still ticked. */
export const chooseHref = (ids: readonly number[]) => (ids.length ? `/app/saved?autos=${ids.join(",")}` : "/app/saved");

export function fillCompare(text: string, values: Record<string, string | number> = {}): string {
  return text.replace(/\{(\w+)\}/g, (_, key: string) => String({ max: COMPARE_MAX, ...values }[key] ?? ""));
}

/** «Particular y Pro»: the paid plans with plan_limits.<plan>.compare_saved; null when none has it. */
export function comparePlans(limits: PlanLimitsConfig): string | null {
  const plans = (["pass", "pro"] as const).filter((tier) => limits[tier].compareSaved).map((tier) => PLAN_NAMES[tier]);
  return plans.length ? plans.join(" y ") : null;
}
