import { ArrowLeft } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { CompareLocked } from "@/components/compare/compare-locked";
import { CompareView } from "@/components/compare/compare-view";
import { CompareViewed } from "@/components/compare/compare-viewed";
import { Button } from "@/components/ui/button";
import { requireUser } from "@/lib/auth";
import { chooseHref, COMPARE, COMPARE_MIN, comparePlans, parseCompareIds } from "@/lib/compare";
import { compareCars } from "@/lib/compare-data";
import { webConfig } from "@/lib/config";
import { FOLLOWED } from "@/lib/listing-tracking";
import { createClient } from "@/lib/supabase/server";

export const metadata: Metadata = { title: COMPARE.title };

/**
 * TPA-13: 2 to 4 saved cars side by side, for the plans with
 * plan_limits.<plan>.compare_saved (an admin always). While no plan has the
 * key it is a 404 for everybody else. Only the account's own saved cars: any
 * other id in the address is left out.
 */
export default async function ComparePage({ searchParams }: PageProps<"/app/saved/comparar">) {
  const user = await requireUser();
  const supabase = await createClient();
  const [{ data: allowed, error }, cfg, params] = await Promise.all([
    supabase.rpc("my_plan_feature", { p_feature: "compare_saved" }), webConfig(), searchParams,
  ]);
  const ids = parseCompareIds(params.autos);
  const plans = comparePlans(cfg.planLimits);
  // A failed check is not another plan.
  if (allowed !== true && !error && !plans) notFound();
  const cars = allowed === true ? await compareCars(supabase, user.id, ids, FOLLOWED) : [];

  return (
    <div className="space-y-5">
      <Link href={chooseHref(cars.map((c) => c.id))} className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground hover:underline">
        <ArrowLeft className="size-4" aria-hidden /> {COMPARE.back}
      </Link>
      <header className="space-y-1">
        <h1 className="type-heading text-[30px] leading-tight">{COMPARE.title}</h1>
        {cars.length >= COMPARE_MIN ? <p className="text-sm text-muted-foreground">{COMPARE.intro}</p> : null}
      </header>
      {error ? (
        <p role="status" className="rounded-lg bg-muted p-6 text-[15px] text-muted-foreground">{COMPARE.failed}</p>
      ) : allowed !== true && plans ? <CompareLocked plans={plans} /> : cars.length < COMPARE_MIN ? (
        <div data-testid="compare-few" className="space-y-4 rounded-lg bg-muted p-6 text-[15px]">
          <p>{COMPARE.tooFew}</p>
          <Button asChild><Link href={chooseHref(cars.map((c) => c.id))}>{COMPARE.choose}</Link></Button>
        </div>
      ) : (
        <>
          <CompareViewed ids={cars.map((c) => c.id)} sameModel={cars[0].model !== null && cars.every((c) => c.model === cars[0].model)} />
          <CompareView cars={cars} />
        </>
      )}
    </div>
  );
}
