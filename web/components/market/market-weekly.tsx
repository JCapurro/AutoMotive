"use client";

import { useState } from "react";

import { number } from "@/lib/format";
import { MARKET, type MarketWeek, weekText, weekTick } from "@/lib/market-radar";
import { cn } from "@/lib/utils";

type Field = "active" | "new" | "gone";
const CHARTS: { field: Field; title: string }[] = [
  { field: "active", title: "Publicados" },
  { field: "new", title: "Nuevos" },
  { field: "gone", title: "Terminados" },
];

/** What isn't settled yet is hatched, not only lighter. */
const HATCH = "repeating-linear-gradient(135deg, var(--chart-2) 0 2px, transparent 2px 5px)";

/**
 * One measure, a bar per week from zero. The line over the bars reads the week
 * under the pointer (or the arrows), the last one otherwise. Three charts and
 * not one: each has its own scale, and «terminados» counts fewer sources than
 * «nuevos», so side by side bars would compare what isn't comparable.
 */
function WeeklyBars({ weeks, field, title }: { weeks: MarketWeek[]; field: Field; title: string }) {
  const [at, setAt] = useState<number | null>(null);
  const last = weeks.length - 1;
  const shown = Math.min(at ?? last, last);
  const max = Math.max(1, ...weeks.map((w) => w[field]));
  const provisional = (i: number) => field === "gone" && i === last;
  const move = (step: number) => setAt(Math.min(last, Math.max(0, shown + step)));

  return (
    <figure data-testid={`market-weekly-${field}`} className="min-w-0 space-y-2">
      <figcaption>
        <span className="block text-sm font-semibold">{title}</span>
        <span className="flex flex-wrap items-baseline gap-x-2">
          <span className="text-xl font-semibold tabular-nums">{number(weeks[shown][field])}</span>
          <span className="text-xs text-muted-foreground">
            {weekText(weeks[shown].weekStart)}{provisional(shown) ? ", puede subir" : ""}
          </span>
        </span>
      </figcaption>
      <div
        role="img"
        tabIndex={0}
        aria-label={`${title} por semana: de ${number(weeks[0][field])} (${weekText(weeks[0].weekStart)}) a ${number(weeks[last][field])} (${weekText(weeks[last].weekStart)}). Todos los valores están en la tabla de abajo.`}
        className="rounded-sm outline-offset-4"
        onPointerLeave={() => setAt(null)}
        onBlur={() => setAt(null)}
        onKeyDown={(e) => {
          if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
          e.preventDefault();
          move(e.key === "ArrowLeft" ? -1 : 1);
        }}
      >
        <div className="flex h-24 items-end border-b border-foreground/30">
          {weeks.map((w, i) => (
            // The whole column answers, not only the bar.
            <div key={w.weekStart} className="flex h-full min-w-0 flex-1 items-end justify-center px-px"
              onPointerEnter={() => setAt(i)} onPointerDown={() => setAt(i)}>
              <div
                className={cn("w-full max-w-6 rounded-t-[4px]", !provisional(i) && (i === shown ? "bg-(--chart-1)" : "bg-(--chart-3)"))}
                style={{ height: `${(w[field] / max) * 100}%`, ...(provisional(i) ? { background: HATCH } : {}) }}
              />
            </div>
          ))}
        </div>
        <div className="flex justify-between pt-1 text-xs text-muted-foreground tabular-nums">
          <span>{weekTick(weeks[0].weekStart)}</span>
          {last > 0 ? <span>{weekTick(weeks[last].weekStart)}</span> : null}
        </div>
      </div>
    </figure>
  );
}

/** The last 8 weeks: published, new and ended listings, with every value in a table underneath. */
export function MarketWeekly({ weeks }: { weeks: MarketWeek[] }) {
  if (!weeks.length) return null;
  const cell = "py-1.5 text-right tabular-nums";
  return (
    <div className="space-y-4">
      <div className="grid gap-x-8 gap-y-6 sm:grid-cols-3">
        {CHARTS.map((c) => <WeeklyBars key={c.field} weeks={weeks} {...c} />)}
      </div>
      <p className="text-xs text-muted-foreground">{MARKET.provisional}</p>
      <details data-testid="market-weekly-table">
        <summary className="inline-flex min-h-11 cursor-pointer items-center text-sm underline underline-offset-4">Ver los números</summary>
        <table className="w-full max-w-xl border-collapse text-sm">
          <thead>
            <tr className="border-b border-foreground text-xs text-muted-foreground">
              <th scope="col" className="pb-1.5 text-left font-semibold">Semana del</th>
              {CHARTS.map((c) => <th key={c.field} scope="col" className="pb-1.5 text-right font-semibold">{c.title}</th>)}
            </tr>
          </thead>
          <tbody className="divide-y">
            {[...weeks].reverse().map((w) => (
              <tr key={w.weekStart}>
                <th scope="row" className="py-1.5 text-left font-normal">{weekTick(w.weekStart)}</th>
                {CHARTS.map((c) => <td key={c.field} className={cell}>{number(w[c.field])}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </div>
  );
}
