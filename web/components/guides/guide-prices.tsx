import { GuidePricesLink } from "@/components/guides/guide-prices-link";
import { GUIDE_PRICES_VISIBLE_YEARS, guideKm, guidePrice, guidePriceRange, guidePricesDate, type GuidePriceTable, type GuidePriceYear } from "@/lib/guide-prices";
import { GUIDE_PRICES_COPY } from "@/lib/guides";
import { number } from "@/lib/format";

const CELL = "py-2 pr-2 last:pr-0 align-baseline";

function Rows({ years }: { years: GuidePriceYear[] }) {
  return (
    <tbody className="divide-y divide-border">
      {years.map((y) => (
        <tr key={y.year} data-testid="guide-prices-row">
          <th scope="row" className={`${CELL} text-left font-semibold`}>{y.year}</th>
          <td className={`${CELL} font-semibold whitespace-nowrap`}>{guidePrice(y.median)}</td>
          <td className={`${CELL} whitespace-nowrap`}>{guidePriceRange(y.p25, y.p75)}</td>
          <td className={`${CELL} text-right whitespace-nowrap text-muted-foreground`}>{guideKm(y.medianKm)}</td>
        </tr>
      ))}
    </tbody>
  );
}

function Table({ years, head }: { years: GuidePriceYear[]; head: boolean }) {
  return (
    <table className="w-full table-fixed border-collapse text-[14px] tabular-nums sm:text-[15px]">
      <colgroup>
        <col className="w-[16%]" />
        <col className="w-[30%]" />
        <col className="w-[32%]" />
        <col className="w-[22%]" />
      </colgroup>
      <thead className={head ? undefined : "sr-only"}>
        <tr className="border-b border-foreground text-left text-[12px] leading-tight text-muted-foreground">
          <th scope="col" className="pb-1.5 pr-2 font-semibold">{GUIDE_PRICES_COPY.year}</th>
          <th scope="col" className="pb-1.5 pr-2 font-semibold">{GUIDE_PRICES_COPY.median}</th>
          <th scope="col" className="pb-1.5 pr-2 font-semibold">{GUIDE_PRICES_COPY.range}</th>
          <th scope="col" className="pb-1.5 text-right font-semibold">{GUIDE_PRICES_COPY.km}</th>
        </tr>
      </thead>
      <Rows years={years} />
    </table>
  );
}

/**
 * «¿Cuánto piden por un …?»: published prices per model year, from
 * public.guide_price_table(). Server-rendered, every row in the HTML (the
 * older years inside a <details>); the only client code is the link's click.
 */
export function GuidePrices({ table, name, slugMake, slugModel }: { table: GuidePriceTable; name: string; slugMake: string; slugModel: string }) {
  const shown = table.years.slice(0, GUIDE_PRICES_VISIBLE_YEARS);
  const older = table.years.slice(GUIDE_PRICES_VISIBLE_YEARS);
  return (
    <section aria-labelledby="guide-prices" data-testid="guide-prices" className="space-y-3 border-y-2 border-foreground py-4">
      <div>
        <h2 id="guide-prices" className="type-heading text-xl leading-tight text-balance">{GUIDE_PRICES_COPY.title.replace("{name}", name)}</h2>
        <p data-testid="guide-prices-meta" className="mt-1 text-sm text-muted-foreground">
          {GUIDE_PRICES_COPY.meta.split("{date}")[0].replace("{n}", number(table.n))}
          <time dateTime={table.asOf}>{guidePricesDate(table.asOf)}</time>
        </p>
      </div>
      <Table years={shown} head />
      {older.length ? (
        <details data-testid="guide-prices-older" className="group">
          <summary className="inline-flex min-h-11 cursor-pointer items-center text-sm underline underline-offset-4">{GUIDE_PRICES_COPY.older}</summary>
          <Table years={older} head={false} />
        </details>
      ) : null}
      <p className="text-[13px] leading-snug text-muted-foreground" data-testid="guide-prices-note">{GUIDE_PRICES_COPY.note}</p>
      <div className="text-[15px] leading-snug">
        <p><GuidePricesLink slugMake={slugMake} slugModel={slugModel} /></p>
        <p className="mt-0.5 text-muted-foreground">{GUIDE_PRICES_COPY.linkText}</p>
      </div>
    </section>
  );
}
