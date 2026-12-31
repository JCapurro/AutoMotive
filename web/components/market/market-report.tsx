import Link from "next/link";

import { MarketWeekly } from "@/components/market/market-weekly";
import { number } from "@/lib/format";
import {
  ALL_ZONES, bandPrice, bandText, dateText, daysText, MARKET, MARKET_VISIBLE_BANDS, type MarketBand, marketHref, marketNotes, type MarketReport,
  peopleText, shortBandsText, splitBands, versusCountry, weeklyAverage, weekText,
} from "@/lib/market-radar";
import { cn } from "@/lib/utils";

function Tile({ label, value, hint, testId }: { label: string; value: string | null; hint: string; testId: string }) {
  return (
    <div data-testid={testId} className="min-w-0 border-t-2 border-foreground pt-2">
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd>
        <span className={value === null ? "block py-1 text-[15px] leading-snug font-medium" : "block text-2xl font-semibold tabular-nums"}>
          {value ?? MARKET.noData}
        </span>
        <span className="block text-xs text-muted-foreground">{hint}</span>
      </dd>
    </div>
  );
}

/** The three facts of a price: stacked on a phone, side by side from there up. */
const PRICE_GRID = "sm:grid sm:grid-cols-[8.5rem_10rem_minmax(0,1fr)] sm:items-baseline sm:gap-x-3";

function Bands({ bands, head }: { bands: MarketBand[]; head: boolean }) {
  const versusColumn = bands.some((b) => b.countryMedian !== null);
  return (
    <table className="w-full table-fixed border-collapse text-[15px] tabular-nums">
      <colgroup>
        <col className="w-[19%] sm:w-[14%]" />
        <col />
        <col className="w-[14%] sm:w-[12%]" />
        <col className="w-[20%] sm:w-[18%]" />
      </colgroup>
      <thead className={head ? undefined : "sr-only"}>
        <tr className="border-b border-foreground text-left text-xs leading-tight text-muted-foreground">
          <th scope="col" className="pr-2 pb-1.5 font-semibold">Años</th>
          <th scope="col" className="pr-2 pb-1.5 font-semibold">
            <span className="sm:hidden">Piden: mediana y rango</span>
            <span className={cn("hidden", PRICE_GRID)}><span>Piden (mediana)</span><span>La mitad pide entre</span><span>{versusColumn ? "Contra el país" : ""}</span></span>
          </th>
          <th scope="col" className="pr-2 pb-1.5 text-right font-semibold">Avisos</th>
          <th scope="col" className="pb-1.5 text-right font-semibold">Quedan publicados</th>
        </tr>
      </thead>
      <tbody className="divide-y">
        {bands.map((b) => {
          const price = bandPrice(b), versus = versusCountry(b), days = daysText(b);
          return (
            <tr key={b.yearFrom} data-testid="market-band" className="align-top">
              <th scope="row" className="py-2.5 pr-2 text-left font-semibold">{bandText(b)}</th>
              <td className="py-2.5 pr-2">
                {price ? (
                  <span className={cn("block", PRICE_GRID)}>
                    <span className="block font-semibold">{price.median}</span>
                    <span className="block text-[13px] leading-snug text-muted-foreground sm:text-[15px]">
                      <span className="sr-only">La mitad pide entre </span>{price.range}
                    </span>
                    {versus ? <span className="block text-[13px] leading-snug text-muted-foreground sm:text-[15px]">{versus}<span className="sm:sr-only"> que en el país</span></span> : null}
                  </span>
                ) : <span className="block text-[13px] leading-snug text-muted-foreground">{MARKET.noData}</span>}
              </td>
              <td className="py-2.5 pr-2 text-right">{number(b.active)}</td>
              <td className="py-2.5 text-right">
                {days ?? <span className="block text-[13px] leading-snug text-muted-foreground">{MARKET.noData}</span>}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

/** A model in a zone (public.market_radar): only aggregates, and «sin datos suficientes» where the sample is short. */
export function MarketReportView({ report, zone }: { report: MarketReport; zone: string }) {
  const latest = report.weeks[report.weeks.length - 1];
  const fresh = weeklyAverage(report.weeks, "new"), gone = weeklyAverage(report.weeks, "gone");
  const { shown: bands, short } = splitBands(report.bands);
  const shown = bands.slice(0, MARKET_VISIBLE_BANDS), older = bands.slice(MARKET_VISIBLE_BANDS);
  return (
    <div className="space-y-9" data-testid="market-report">
      <section className="space-y-4" aria-labelledby="market-model">
        <div>
          <h2 id="market-model" className="type-heading text-2xl leading-tight">{report.make} {report.model}</h2>
          <p className="text-sm text-muted-foreground">{zone} · semana del {weekText(report.weekStart)}</p>
        </div>
        <dl className="grid grid-cols-2 gap-x-5 gap-y-5 lg:grid-cols-4">
          <Tile testId="market-active" label={MARKET.active} value={latest ? number(latest.active) : null} hint="avisos al cierre de la semana" />
          <Tile testId="market-people" label={MARKET.people} value={report.people === null ? null : peopleText(report.people)}
            hint={report.people !== null && report.peopleAsOf ? `en Ese Auto, al ${dateText(report.peopleAsOf)}` : `Mostramos el número desde ${report.minPeople} personas`} />
          <Tile testId="market-new" label={MARKET.new} value={fresh === null ? null : number(fresh)} hint="promedio de las últimas 4 semanas" />
          <Tile testId="market-gone" label={MARKET.gone} value={gone === null ? null : number(gone)} hint="promedio de 4 semanas, sin la última" />
        </dl>
      </section>

      <section className="space-y-3" aria-labelledby="market-prices">
        <div>
          <h2 id="market-prices" className="text-lg font-semibold">{MARKET.prices}</h2>
          {bands.length ? <p className="max-w-3xl text-sm text-muted-foreground">{MARKET.pricesText}</p> : null}
        </div>
        {bands.length ? (
          <>
            <Bands bands={shown} head />
            {older.length ? (
              <details data-testid="market-older">
                <summary className="inline-flex min-h-11 cursor-pointer items-center text-sm underline underline-offset-4">Ver los años anteriores</summary>
                <Bands bands={older} head={false} />
              </details>
            ) : null}
            {short.length ? <p data-testid="market-short" className="text-[13px] text-muted-foreground">{shortBandsText(short)}</p> : null}
          </>
        ) : (
          <div data-testid="market-no-prices" className="space-y-1 rounded-lg bg-muted p-6 text-[15px] text-muted-foreground">
            <p>{report.bands.length ? MARKET.shortBands : MARKET.emptyBands}</p>
            {report.zone !== ALL_ZONES ? (
              <Link href={marketHref({ make: report.make, model: report.model })} className="inline-flex min-h-11 items-center font-medium text-foreground underline underline-offset-4">
                {MARKET.seeCountry}
              </Link>
            ) : null}
          </div>
        )}
      </section>

      {/* Nothing published in the zone in all these weeks: no empty charts. */}
      {report.weeks.some((w) => w.active || w.new || w.gone) ? (
        <section className="space-y-4" aria-labelledby="market-weekly">
          <h2 id="market-weekly" className="text-lg font-semibold">{MARKET.weekly}</h2>
          <MarketWeekly weeks={report.weeks} />
        </section>
      ) : null}

      <section className="space-y-2 border-t pt-4" aria-labelledby="market-notes">
        <h2 id="market-notes" className="text-sm font-semibold">Cómo leer estos datos</h2>
        <ul className="max-w-3xl list-disc space-y-1.5 pl-5 text-[13px] leading-snug text-muted-foreground">
          {marketNotes(report).map((note) => <li key={note}>{note}</li>)}
        </ul>
      </section>
    </div>
  );
}
