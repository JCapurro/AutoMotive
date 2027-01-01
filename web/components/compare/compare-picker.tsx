"use client";

import { Columns2 } from "lucide-react";
import Link from "next/link";
import { createContext, useContext, useState } from "react";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { COMPARE, COMPARE_MAX, COMPARE_MIN, compareHref, fillCompare } from "@/lib/compare";
import { cn } from "@/lib/utils";

const Picked = createContext<{ ids: number[]; toggle: (id: number) => void } | null>(null);

/** TPA-13: holds which saved cars are ticked, and the bar that opens them side by side. */
export function ComparePicker({ initial, children }: { initial: number[]; children: React.ReactNode }) {
  const [ids, setIds] = useState(initial);
  const toggle = (id: number) =>
    setIds((now) => (now.includes(id) ? now.filter((x) => x !== id) : now.length < COMPARE_MAX ? [...now, id] : now));
  return (
    <Picked value={{ ids, toggle }}>
      {children}
      {/* Sticky, not fixed: it stays in view with the list and never covers the end of the page. */}
      {ids.length ? (
        <div
          data-testid="compare-bar"
          className="sticky bottom-0 z-20 -mx-4 flex flex-wrap items-center gap-x-3 gap-y-2 border-t bg-background/95 px-4 py-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))] backdrop-blur-sm sm:mx-0 sm:gap-x-4 sm:px-0"
        >
          <p role="status" className="min-w-0 flex-1 text-sm">
            <span className="font-semibold">{fillCompare(COMPARE.counted, { n: ids.length })}</span>
            {ids.length < COMPARE_MIN ? <span className="block text-[13px] text-muted-foreground">{COMPARE.one}</span> : null}
            {ids.length === COMPARE_MAX ? <span className="block text-[13px] text-muted-foreground">{fillCompare(COMPARE.full)}</span> : null}
          </p>
          <button type="button" onClick={() => setIds([])} className="inline-flex h-10 items-center text-sm underline underline-offset-4">
            {COMPARE.clear}
          </button>
          {ids.length >= COMPARE_MIN ? (
            <Button asChild className="h-10 px-3 sm:px-4">
              <Link href={compareHref(ids)}>
                <Columns2 aria-hidden /> {fillCompare(COMPARE.go, { n: ids.length })}
              </Link>
            </Button>
          ) : null}
        </div>
      ) : null}
    </Picked>
  );
}

/** «Comparar» on a saved card; above the card's stretched link, like the status select next to it. */
export function CompareCheck({ id, name }: { id: number; name: string }) {
  const picked = useContext(Picked);
  if (!picked) return null;
  const on = picked.ids.includes(id);
  const full = !on && picked.ids.length >= COMPARE_MAX;
  return (
    <label className={cn("relative z-10 inline-flex h-7 items-center gap-2 text-[13px] font-medium", full ? "cursor-not-allowed text-muted-foreground" : "cursor-pointer")}>
      <Checkbox checked={on} disabled={full} onCheckedChange={() => picked.toggle(id)} aria-label={`${COMPARE.check} ${name}`} />
      {COMPARE.check}
    </label>
  );
}
