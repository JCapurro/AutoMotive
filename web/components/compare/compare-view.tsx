"use client";

import { AlertTriangle, Car, Info } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Checkbox } from "@/components/ui/checkbox";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { COMPARE, COMPARE_MIN, type CompareCar, type CompareFact, compareHref, compareRows } from "@/lib/compare";
import { cn } from "@/lib/utils";

/**
 * TPA-13: the cars in columns. On a phone two at a time, chosen above the
 * table, so the page never scrolls sideways; from `md` all of them.
 */
export function CompareView({ cars }: { cars: CompareCar[] }) {
  const [onlyChanges, setOnlyChanges] = useState(false);
  const [pair, setPair] = useState<[number, number]>([cars[0].id, cars[1].id]);
  const many = cars.length > COMPARE_MIN;
  // A car taken out («Quitar») may leave the pair with one that is gone from the list.
  const shown = pair.every((id) => cars.some((c) => c.id === id)) ? pair : ([cars[0].id, cars[1].id] as [number, number]);
  const pick = (column: 0 | 1, id: number) =>
    setPair(shown[column === 0 ? 1 : 0] === id ? [shown[1], shown[0]] : column === 0 ? [id, shown[1]] : [shown[0], id]);

  return (
    <div className="space-y-4">
      <label className="inline-flex h-10 cursor-pointer items-center gap-2.5 text-sm font-medium">
        <Checkbox checked={onlyChanges} onCheckedChange={(on) => setOnlyChanges(on === true)} />
        {COMPARE.onlyChanges}
      </label>
      {many ? (
        <div className="space-y-3 md:hidden" data-testid="compare-pair">
          <div className="grid grid-cols-2 gap-3">
            {([0, 1] as const).map((column) => (
              <NativeSelect
                key={column}
                aria-label={COMPARE.column[column]}
                className="w-full"
                value={shown[column]}
                onChange={(e) => pick(column, Number(e.target.value))}
              >
                {cars.map((c) => (
                  <NativeSelectOption key={c.id} value={c.id}>{c.name}</NativeSelectOption>
                ))}
              </NativeSelect>
            ))}
          </div>
          <CompareTable cars={shown.map((id) => cars.find((c) => c.id === id)!)} all={cars} onlyChanges={onlyChanges} />
        </div>
      ) : null}
      <div className={many ? "max-md:hidden" : undefined} data-testid="compare-all">
        <CompareTable cars={cars} all={cars} onlyChanges={onlyChanges} />
      </div>
    </div>
  );
}

const GRID = "grid grid-cols-2 gap-x-4 md:grid-cols-[10.5rem_repeat(var(--cars),minmax(0,1fr))] md:gap-x-6";

/** Divs with table roles: on a phone a row's label takes its own line, which a <table> can't do and stay one. */
function CompareTable({ cars, all, onlyChanges }: { cars: CompareCar[]; all: CompareCar[]; onlyChanges: boolean }) {
  const rows = compareRows(cars).filter((r) => !onlyChanges || !r.same);
  return (
    <div role="table" aria-label={COMPARE.title} style={{ "--cars": cars.length } as React.CSSProperties}>
      <div aria-hidden className={GRID}>
        <span className="max-md:hidden" />
        {cars.map((c) => (
          <div key={c.id} className="relative aspect-[4/3] overflow-hidden rounded bg-muted">
            {c.image ? (
              // eslint-disable-next-line @next/next/no-img-element -- listing photos live on each source's CDN
              <img src={c.image} alt="" loading="lazy" referrerPolicy="no-referrer" className="size-full object-cover" />
            ) : (
              <Car className="absolute inset-0 m-auto size-8 text-faint" />
            )}
          </div>
        ))}
      </div>
      {/* The names stay under the app's header (60px) while the rows scroll. */}
      <div role="row" className={cn(GRID, "sticky top-[60px] z-10 items-end border-b-2 border-foreground bg-background py-2.5")}>
        <span role="columnheader" className="max-md:sr-only"><span className="sr-only">Dato</span></span>
        {cars.map((c) => (
          <div key={c.id} role="columnheader" className="min-w-0 self-start">
            <Link href={`/app/listings/${c.id}`} className="block text-[15px] leading-snug font-bold break-words hover:underline">
              {c.name}
            </Link>
            {c.gone ? <p className="text-[13px] font-medium text-destructive">{COMPARE.gone}</p> : null}
          </div>
        ))}
      </div>
      {rows.map((row) => (
        <div key={row.key} role="row" data-row={row.key} data-same={row.same} className={cn(GRID, "border-b py-3")}>
          <div role="rowheader" className="col-span-2 min-w-0 text-[13px] text-muted-foreground max-md:mb-1 max-md:flex max-md:flex-wrap max-md:gap-x-2 md:col-span-1">
            <span className="font-semibold text-foreground md:block">{row.label}</span>
            {row.spread ? <span data-testid="compare-spread" className="md:block">{row.spread}</span> : null}
            {row.same && !row.cells[0].missing ? <span className="md:block">{COMPARE.same}</span> : null}
          </div>
          {row.cells.map((cell, i) => (
            <div key={cars[i].id} role="cell" className="min-w-0 text-[15px] break-words">
              <Fact fact={cell} strong={!row.same} />
            </div>
          ))}
        </div>
      ))}
      {rows.length ? null : <p className="py-6 text-[15px] text-muted-foreground">{COMPARE.noChanges}</p>}
      <div className={cn(GRID, "pt-3 text-sm")}>
        <span className="max-md:hidden" />
        {cars.map((c) => (
          <div key={c.id} className="flex min-w-0 flex-wrap gap-x-4">
            <Link href={`/app/listings/${c.id}`} aria-label={`${COMPARE.open}: ${c.name}`} className="inline-flex h-10 items-center font-semibold underline underline-offset-4">
              {COMPARE.open}
            </Link>
            {all.length > COMPARE_MIN ? (
              <Link
                href={compareHref(all.filter((x) => x.id !== c.id).map((x) => x.id))}
                replace
                scroll={false}
                aria-label={`${COMPARE.remove} ${c.name}`}
                className="inline-flex h-10 items-center text-muted-foreground underline underline-offset-4"
              >
                {COMPARE.remove}
              </Link>
            ) : null}
          </div>
        ))}
      </div>
    </div>
  );
}

function Fact({ fact, strong }: { fact: CompareFact; strong: boolean }) {
  if (fact.missing) return <span className="text-muted-foreground">{fact.text}</span>;
  if (fact.flags) {
    return (
      <ul className="space-y-1.5 text-sm">
        {fact.flags.map((f) => (
          <li key={f.text} className="grid grid-cols-[16px_minmax(0,1fr)] gap-1.5">
            {f.warning ? <AlertTriangle className="mt-0.5 size-3.5 text-warn" aria-label="Importante" /> : <Info className="mt-0.5 size-3.5 text-faint" aria-hidden />}
            <span className={f.warning ? "font-semibold text-warn" : undefined}>{f.text}</span>
          </li>
        ))}
      </ul>
    );
  }
  return (
    <>
      <span className={strong ? "font-semibold" : undefined}>{fact.text}</span>
      {fact.note ? <span className="block text-[13px] text-muted-foreground">{fact.note}</span> : null}
    </>
  );
}
