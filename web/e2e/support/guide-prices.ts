import { query } from "./db";
import { E2E_LISTING_PREFIX } from "./env";

/**
 * «Precios publicados» fixtures: three published guides and invented listings
 * (example.test URLs) shaped like the production aggregates of 2026-12-02.
 *   * Fiat Palio (1996–2017): 15 years qualify, so the older ones fold; 1.140 listings (a four-digit count).
 *   * Kia K3 (2025–): two years, the newest at 0 km.
 *   * Suzuki Grand Vitara (2008–2018): 12 listings, no year reaches 8: no block.
 */
export const GUIDE_PRICE_MODELS = [
  { make: "Fiat", model: "Palio", slugMake: "fiat", slugModel: "palio", yearFrom: 1996, yearTo: 2017 },
  { make: "Kia", model: "K3", slugMake: "kia", slugModel: "k3", yearFrom: 2025, yearTo: null },
  { make: "Suzuki", model: "Grand Vitara", slugMake: "suzuki", slugModel: "grand-vitara", yearFrom: 2008, yearTo: 2018 },
] as const;

/** year, listings, median, p25, p75, median km */
type YearShape = [number, number, number, number, number, number];

const PALIO: YearShape[] = Array.from({ length: 15 }, (_, i) => {
  const year = 2003 + i;
  const median = 3600 + 420 * i;
  return [year, 70 + (i % 5) * 3, median, Math.round(median * 0.93), Math.round(median * 1.08), 190000 - 9000 * i];
});
const K3: YearShape[] = [
  [2026, 21, 28500, 28000, 29000, 0],
  [2025, 17, 24800, 23867, 26000, 13000],
];
// 12 listings across 11 years: never 8 in one.
const GRAND_VITARA: YearShape[] = [2008, 2009, 2010, 2011, 2012, 2013, 2014, 2015, 2016, 2017, 2018]
  .map((year, i) => [year, i === 5 ? 2 : 1, 9000 + 600 * i, 8500 + 600 * i, 9500 + 600 * i, 150000 - 8000 * i]);

const SECTIONS = {
  known_issues: [{ text: "Embrague: revisar que no patine en cuarta." }],
  visit_checklist: [{ text: "Probar el auto en frío y mirar el humo del escape." }],
  versions_equipment: [{ text: "Versiones con y sin aire acondicionado." }],
  maintenance_costs: [{ text: "Distribución por correa: preguntar cuándo se cambió." }],
  generations: [{ label: "Única", text: "Una sola generación en el país." }],
};
const QUESTIONS = [
  { text: "¿Cuándo se cambió la correa de distribución?", why: "" },
  { text: "¿Tiene los papeles al día?", why: "" },
  { text: "¿El embrague es el original?", why: "" },
];

/** n prices whose quartiles land on p25, median and p75 (piecewise linear). */
function prices([, n, median, p25, p75]: YearShape): number[] {
  const at = (q: number) => q < 0.25 ? p25 - (median - p25) * (0.25 - q) * 4
    : q < 0.5 ? p25 + (median - p25) * (q - 0.25) * 4
    : q < 0.75 ? median + (p75 - median) * (q - 0.5) * 4
    : p75 + (p75 - median) * (q - 0.75) * 4;
  return Array.from({ length: n }, (_, i) => Math.round(at(n === 1 ? 0.5 : i / (n - 1))));
}

const PREFIX = `${E2E_LISTING_PREFIX}guide-prices-`;

export async function clearGuidePrices(): Promise<void> {
  await query(`delete from public.listings where external_id like $1`, [`${PREFIX}%`]);
  for (const m of GUIDE_PRICE_MODELS) {
    await query(`delete from public.model_guides where make = $1 and model = $2`, [m.make, m.model]);
    await query(`delete from public.events where name like 'guide\\_%' and props->>'make' = $1 and props->>'model' = $2`, [m.make, m.model]);
  }
}

export async function seedGuidePrices(): Promise<void> {
  await clearGuidePrices();
  for (const m of GUIDE_PRICE_MODELS) {
    await query(
      `insert into public.model_guides (make, model, year_from, year_to, slug_make, slug_model, body, questions, sources,
                                        status, reviewed_at, published_at)
       values ($1, $2, $3, $4, $5, $6, $7, $8,
               '[{"title": "Manual del usuario", "url": "https://example.test/manual", "kind": "manual", "verified": true}]',
               'published', now(), now())`,
      [m.make, m.model, m.yearFrom, m.yearTo, m.slugMake, m.slugModel, JSON.stringify(SECTIONS), JSON.stringify(QUESTIONS)],
    );
  }
  const shapes: [string, string, YearShape[]][] = [["Fiat", "Palio", PALIO], ["Kia", "K3", K3], ["Suzuki", "Grand Vitara", GRAND_VITARA]];
  for (const [make, model, years] of shapes) {
    for (const shape of years) {
      const [year, , , , , km] = shape;
      const list = prices(shape);
      await query(
        `insert into public.listings (source, external_id, url, title, make, model, year, price, currency, price_usd, mileage_km, status)
         select 'mercadolibre', $1::text || i, 'https://example.test/' || $1::text || i, $8::text, $2::text, $3::text, $4::int,
                p, 'USD', p, greatest($5::int + (i - ($6::int + 1) / 2) * 500, 0), 'active'
           from unnest($7::int[]) with ordinality as t (p, i)`,
        [`${PREFIX}${make}-${model}-${year}-`.toLowerCase().replace(/\s+/g, "-"), make, model, year, km, list.length, list, `${make} ${model} ${year}`],
      );
    }
  }
}

export async function setGuidePrices(enabled: boolean): Promise<void> {
  await query(`update public.app_config set value = jsonb_set(value, '{enabled}', $1::jsonb) where key = 'guide_prices'`, [JSON.stringify(enabled)]);
}
