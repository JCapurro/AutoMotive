"use client";

import { LANDING_PICK_EVENT } from "@/components/landing-builder";
import type { FeedRow } from "@/lib/landing-hero";

/** «Avisame de un Polo así»: hands the row's model, year and price to the form above (LandingBuilder listens). */
export function LandingFeedPick({ row, label }: { row: Pick<FeedRow, "model" | "year" | "usd">; label: string }) {
  return (
    <button
      type="button"
      // A link's look, a button's job (it fills the form, it goes nowhere). -my-3 with min-h-11: a 44 px
      // touch target laid out as one line of text, overlapping only the plain text around it.
      className="-my-3 inline-flex min-h-11 items-center rounded-sm text-left text-ui font-semibold underline decoration-[1.5px] underline-offset-4 outline-none hover:decoration-[2.5px] focus-visible:ring-3 focus-visible:ring-ring/50 active:opacity-70"
      onClick={() => window.dispatchEvent(new CustomEvent(LANDING_PICK_EVENT, { detail: { model: row.model, year: row.year, usd: row.usd } }))}
    >
      {label}
    </button>
  );
}
