import { Check } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { ProBadge } from "@/components/app/pro-locked";
import { MarketFilters } from "@/components/market/market-filters";
import { MarketReportView } from "@/components/market/market-report";
import { MarketViewedReport } from "@/components/market/market-viewed-report";
import { Button } from "@/components/ui/button";
import { requireUser } from "@/lib/auth";
import { webConfig } from "@/lib/config";
import { number } from "@/lib/format";
import { MARKET, marketHref, marketList, type MarketModel, marketQuery, peopleText, zoneLabel } from "@/lib/market-radar";
import { marketModels, marketReport } from "@/lib/market-radar-server";
import { createClient } from "@/lib/supabase/server";

export const metadata: Metadata = { title: MARKET.title };

function Header({ children, badge = false }: { children: React.ReactNode; badge?: boolean }) {
  return (
    <header className="space-y-1">
      <h1 className="type-heading text-[1.9rem] leading-tight">
        {MARKET.title}{badge ? <ProBadge className="ml-2 inline-block align-middle" /> : null}
      </h1>
      <p className="max-w-2xl text-[15px] text-muted-foreground">{children}</p>
    </header>
  );
}

/** What another plan sees while Pro has the report: what it says, never a sample with made-up numbers. */
function Locked() {
  return (
    <div className="max-w-2xl space-y-5" data-testid="market-locked">
      <Header badge>{MARKET.lockedText}</Header>
      <ul className="space-y-2">
        {MARKET.lockedItems.map((item) => (
          <li key={item} className="flex items-start gap-2 text-[15px]">
            <Check className="mt-0.5 size-4 shrink-0 text-ok" aria-hidden />
            {item}
          </li>
        ))}
      </ul>
      <Button asChild><Link href="/app/pro">Ver planes</Link></Button>
    </div>
  );
}

function Notice({ children, testId }: { children: React.ReactNode; testId: string }) {
  return <p role="status" data-testid={testId} className="rounded-lg bg-muted p-6 text-[15px] text-muted-foreground">{children}</p>;
}

function ModelList({ models, zone }: { models: MarketModel[]; zone: string }) {
  return (
    <ol className="max-w-3xl divide-y border-t-2 border-foreground" data-testid="market-list">
      {models.map((m) => (
        <li key={`${m.make}-${m.model}`}>
          <Link href={marketHref({ make: m.make, model: m.model, zone })} className="group flex min-h-12 items-center justify-between gap-4 py-2.5">
            <span className="min-w-0 font-semibold group-hover:underline">{m.make} {m.model}</span>
            <span className="shrink-0 text-right text-sm text-muted-foreground tabular-nums">
              {m.people !== null ? <span className="block text-foreground">{peopleText(m.people)}</span> : null}
              <span className="block">{number(m.active)} {m.active === 1 ? "publicado" : "publicados"}</span>
            </span>
          </Link>
        </li>
      ))}
    </ol>
  );
}

/**
 * The market report (TPA-10, docs/BACKLOG_TUPROXIMOAUTO_2026-12.md), for the
 * plan with plan_limits.<plan>.market_radar; an admin always has it. While no
 * plan has the key it is a 404 for everybody else.
 */
export default async function MarketPage({ searchParams }: PageProps<"/app/mercado">) {
  await requireUser();
  const [{ data: allowed, error }, cfg, params] = await Promise.all([
    (await createClient()).rpc("my_plan_feature", { p_feature: "market_radar" }), webConfig(), searchParams,
  ]);
  if (allowed !== true) {
    if (!cfg.planLimits.pro.marketRadar) notFound();
    if (!error) return <Locked />;
    return <div className="space-y-6"><Header>{MARKET.intro}</Header><Notice testId="market-error">{MARKET.error}</Notice></div>;
  }

  const asked = marketQuery(params);
  const [models, report] = await Promise.all([
    marketModels(asked.zone),
    asked.make && asked.model ? marketReport(asked.make, asked.model, asked.zone) : null,
  ]);
  if (!models.data) {
    return (
      <div className="space-y-6">
        <Header>{MARKET.intro}</Header>
        <Notice testId="market-error">{models.failed ? MARKET.error : MARKET.notReady}</Notice>
      </div>
    );
  }

  // The address may bring any case, and a model with too few listings for the list.
  const same = (a: string | null, b: string | null) => a !== null && b !== null && a.toLowerCase() === b.toLowerCase();
  const make = report?.data?.make ?? models.data.models.find((m) => same(m.make, asked.make))?.make ?? null;
  const model = make && asked.model ? report?.data?.model ?? null : null;
  const zone = models.data.zone;
  const options = models.data.models.map((m) => ({ make: m.make, model: m.model }));
  if (make && model && !options.some((o) => o.make === make && o.model === model)) options.unshift({ make, model });
  const label = zoneLabel(models.data.zones, zone);
  const list = marketList(models.data.models, make);

  return (
    <div className="space-y-7">
      <MarketViewedReport make={make} model={model} zone={zone} />
      <Header>{MARKET.intro}</Header>
      <MarketFilters zones={models.data.zones} models={options} query={{ make, model, zone }} />
      {report?.data ? <MarketReportView report={report.data} zone={label} /> : (
        <>
          {report ? <Notice testId="market-no-model">{report.failed ? MARKET.error : MARKET.noModel}</Notice> : null}
          <section className="space-y-3" aria-labelledby="market-list-title">
            <div>
              <h2 id="market-list-title" className="text-lg font-semibold">{make ?? MARKET.topTitle}</h2>
              <p className="text-sm text-muted-foreground">
                {label} · {make ? "modelos con más avisos publicados" : "personas que lo buscan en Ese Auto y avisos publicados"}
              </p>
            </div>
            {list.length ? <ModelList models={list} zone={zone} />
              : <Notice testId="market-empty">{make ? MARKET.emptyMake : MARKET.emptyTop}</Notice>}
          </section>
        </>
      )}
    </div>
  );
}
