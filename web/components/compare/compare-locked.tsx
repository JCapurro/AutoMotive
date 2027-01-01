import Link from "next/link";

import { COMPARE, fillCompare } from "@/lib/compare";

/** TPA-13: what comparing does and which plans have it, for an account without it. */
export function CompareLocked({ plans }: { plans: string }) {
  return (
    <p data-testid="compare-locked" className="rounded-lg bg-muted p-4 text-sm">
      {fillCompare(COMPARE.lockedText)} {fillCompare(COMPARE.lockedPlan, { plans })}{" "}
      <Link href="/app/pro" className="font-semibold whitespace-nowrap underline underline-offset-4">
        {COMPARE.lockedCta}
      </Link>
    </p>
  );
}
