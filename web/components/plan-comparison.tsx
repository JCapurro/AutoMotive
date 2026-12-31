import { Fragment } from "react";
import { Check, ChevronDown, Minus } from "lucide-react";

import type { PlanCell, PlanGroup } from "@/lib/plan-lines";
import { cn } from "@/lib/utils";

const COLUMNS = [
  { tier: "free", name: "Prueba" },
  { tier: "pass", name: "Particular" },
  { tier: "pro", name: "Pro" },
] as const;

const TITLE = "Qué incluye cada plan";

/**
 * Every feature by plan, under the cards (lib/plan-lines.ts planComparison).
 * `folded` (the landing): the same table inside a closed <details>, so it is
 * in the page without making it longer.
 */
export function PlanComparison({ groups, folded = false }: { groups: PlanGroup[]; folded?: boolean }) {
  if (folded) {
    return (
      <details className="group mt-8 border-y">
        <summary className="flex min-h-14 cursor-pointer list-none items-center justify-between gap-4 rounded-sm py-3 outline-none focus-visible:ring-3 focus-visible:ring-ring/50 [&::-webkit-details-marker]:hidden">
          <h3 className="text-lg leading-snug font-bold text-balance">{TITLE}</h3>
          <ChevronDown aria-hidden className="size-5 shrink-0 transition-transform group-open:rotate-180 motion-reduce:transition-none" strokeWidth={2.4} />
        </summary>
        <div className="pb-5"><ComparisonTable groups={groups} /></div>
      </details>
    );
  }
  return (
    <section id="comparar" aria-labelledby="plan-comparison" className="mt-12 scroll-mt-6">
      <h3 id="plan-comparison" className="type-heading text-[1.4rem] leading-tight text-balance md:text-2xl">{TITLE}</h3>
      <div className="mt-4 border-t-2 border-foreground"><ComparisonTable groups={groups} /></div>
    </section>
  );
}

/** Fixed columns: on a 320 px phone the four fit without scrolling sideways. */
function ComparisonTable({ groups }: { groups: PlanGroup[] }) {
  return (
    <table className="w-full table-fixed border-collapse text-ui">
      <caption className="sr-only">Funciones de Prueba gratis, Particular y Pro</caption>
      <colgroup>
        <col />
        {COLUMNS.map((c) => <col key={c.tier} className="w-[4.4rem] sm:w-32 lg:w-44" />)}
      </colgroup>
      <thead>
        <tr className="border-b">
          <th scope="col" className="py-3 pr-3 text-left font-medium"><span className="sr-only">Función</span></th>
          {COLUMNS.map((c) => (
            <th key={c.tier} scope="col" className={cn("px-0.5 py-3 text-center text-meta font-bold sm:text-ui", c.tier === "pass" && "bg-muted/60")}>{c.name}</th>
          ))}
        </tr>
      </thead>
      <tbody>
        {groups.map((group) => (
          <Fragment key={group.title}>
            <tr>
              <th scope="colgroup" colSpan={4} className="pt-6 pb-2 text-left text-base font-bold">{group.title}</th>
            </tr>
            {group.rows.map((row) => (
              <tr key={row.label} className="border-t">
                <th scope="row" className="py-3 pr-3 text-left font-normal text-pretty">
                  {row.label}
                  {row.hint ? <span className="mt-0.5 block text-meta text-muted-foreground">{row.hint}</span> : null}
                </th>
                {COLUMNS.map((c) => (
                  <td key={c.tier} className={cn("px-0.5 py-3 text-center", c.tier === "pass" && "bg-muted/60")}><Cell value={row.cells[c.tier]} /></td>
                ))}
              </tr>
            ))}
          </Fragment>
        ))}
      </tbody>
    </table>
  );
}

function Cell({ value }: { value: PlanCell }) {
  if (typeof value === "string") return <span className="font-semibold">{value}</span>;
  return value
    ? <><Check aria-hidden className="mx-auto size-4" strokeWidth={2.6} /><span className="sr-only">Incluido</span></>
    : <><Minus aria-hidden className="mx-auto size-4 text-muted-foreground/60" /><span className="sr-only">No incluido</span></>;
}
