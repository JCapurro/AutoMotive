import { Pause, Plus } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

import { AutoRefresh } from "@/components/app/auto-refresh";
import { ExpiredMissed, type MissedSinceExpiry } from "@/components/app/expired-missed";
import { LISTING_ROWS, ListingCard } from "@/components/app/listing-card";
import { ProBanner } from "@/components/app/pro-cta";
import { SearchLoadingButton } from "@/components/app/search-preparation";
import { Button } from "@/components/ui/button";
import { PhoneAsk } from "@/components/app/phone-ask";
import { requireUser } from "@/lib/auth";
import { webConfig } from "@/lib/config";
import type { ProCtaState } from "@/lib/pro";
import { describeVehicle, filterParts } from "@/lib/search";
import { costLinesFor } from "@/lib/cost-estimate-data";
import { priceWhyLinesFor } from "@/lib/price-why-server";
import { marginAccess, marginLinesFor, marginTeasersFor } from "@/lib/margin-data";
import { createClient } from "@/lib/supabase/server";
import type { Filters } from "@/lib/types";
import { cn } from "@/lib/utils";

export const metadata: Metadata = { title: "Inicio" };

// §28: "Mis búsquedas" cards and "Oportunidades recientes" by score, then detection date.
export default async function Dashboard() {
  const user = await requireUser();
  const supabase = await createClient();
  const [{ data: searches }, { data: opportunities }, { data: cta }, { data: missedRaw }, cfg] = await Promise.all([
    supabase.rpc("dashboard_summary"),
    supabase.rpc("recent_opportunities", { p_limit: 8 }),
    supabase.rpc("pro_cta_state"),
    // Access ended: what its paused searches found since (20261211120000_pass_7.sql).
    supabase.rpc("missed_since_expiry"),
    webConfig(),
  ]);
  const missed = missedRaw as MissedSinceExpiry | null;
  const showMissed = missed != null && missed.found > 0 && cfg.commercialPilot;
  // §52: "Ver planes" after real activity or a plan limit.
  const pro = (cta ?? null) as ProCtaState | null;
  const [{ data: radii }, costLines, [marginLines, marginTeasers], whyLines] = await Promise.all([
    supabase.from("search_profiles").select("id, radius_km"),
    // PAR-01: the total cost line of each opportunity, with its own search's zones.
    costLinesFor(supabase, user.id, opportunities ?? []),
    // PRO-02: the estimated dealer margin, only for Pro; the other plans, where it would be (Juan, 02/11).
    marginAccess(supabase).then((access) =>
      Promise.all([marginLinesFor(supabase, access, opportunities ?? []), marginTeasersFor(user.id, access, opportunities ?? [])]),
    ),
    // «¿Por qué a este precio?» (app_config.price_why.card).
    priceWhyLinesFor(supabase, opportunities ?? []),
  ]);
  const radius = new Map((radii ?? []).map((r) => [r.id, r.radius_km]));
  const hasPending = searches?.some((s) => s.enabled && s.pending) ?? false;

  if (!searches?.length) {
    return (
      <div className="mx-auto max-w-lg space-y-6 py-10 text-center">
        <h1 className="type-heading text-3xl">Creá tu primera búsqueda</h1>
        <p className="text-muted-foreground">
          Decinos qué auto estás buscando. Ese Auto monitorea las publicaciones y te avisa cuando aparece uno que
          coincide.
        </p>
        <Button asChild className="h-11 px-4.5 text-[15px]">
          <Link href="/app/searches/new">
            <Plus aria-hidden /> Crear mi búsqueda
          </Link>
        </Button>
      </div>
    );
  }

  return (
    <div className="space-y-12">
      {showMissed ? <ExpiredMissed missed={missed} offer={cfg.proOffer} automatic={cfg.automaticPayments} /> : null}
      <PhoneAsk place="home" />
      <section>
        <div className="flex items-end justify-between gap-3">
          <h1 className="type-heading text-[30px] leading-tight">Mis búsquedas</h1>
          <Button asChild variant="outline" className="h-9 md:hidden">
            <Link href="/app/searches/new">
              <Plus aria-hidden /> Nueva
            </Link>
          </Button>
        </div>
        {hasPending ? <AutoRefresh /> : null}
        <div className="mt-5 border-t-2 border-foreground">
          <div aria-hidden className="hidden grid-cols-[minmax(0,1fr)_130px_130px_150px] border-b py-2.5 text-[13px] text-muted-foreground md:grid">
            <span>Búsqueda</span>
            <span className="text-right">Nuevos esta semana</span>
            <span className="text-right">Oportunidades</span>
            <span />
          </div>
          {searches.map((s) => {
            const filters = s.filters as Filters;
            return (
              <div
                key={s.profile_id}
                data-testid="search-card"
                className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-2.5 border-b py-4 md:grid-cols-[minmax(0,1fr)_130px_130px_150px]"
              >
                <div className="min-w-0">
                  <Link
                    href={`/app/searches/${s.profile_id}`}
                    className={cn("text-lg font-bold underline-offset-4 hover:underline", !s.enabled && "text-muted-foreground")}
                  >
                    {s.name}
                  </Link>
                  {!s.enabled ? (
                    <span className="ml-2 inline-flex h-5.5 items-center gap-1 rounded-full bg-muted px-2 align-[3px] text-xs font-semibold text-muted-foreground">
                      <Pause className="size-3" aria-hidden /> Pausada
                    </span>
                  ) : null}
                  <ul aria-label="Filtros" className="mt-1.5 flex flex-wrap gap-1.5">
                    {[describeVehicle(filters), ...filterParts(filters, radius.get(s.profile_id))].filter(Boolean).map((part) => (
                      <li key={part} className="rounded bg-muted px-2 py-0.5 text-[13px] text-muted-foreground [font-stretch:92%]">
                        {part}
                      </li>
                    ))}
                  </ul>
                </div>
                {!s.pending ? (
                  <p
                    className={cn(
                      "col-span-full flex gap-5 md:col-span-2 md:col-start-2 md:row-start-1 md:grid md:grid-cols-2 md:gap-0",
                      !s.enabled && "text-muted-foreground",
                    )}
                  >
                    <span className="md:text-right">
                      <b className="type-figure text-xl">{s.new_this_week}</b>
                      <span className="ml-1 text-[13px] text-muted-foreground md:sr-only"> nuevos esta semana</span>
                    </span>
                    <span className="md:text-right">
                      <b className={cn("type-figure text-xl", s.opportunities_this_week ? "mark" : undefined)}>
                        {s.opportunities_this_week}
                      </b>
                      <span className="ml-1 text-[13px] text-muted-foreground md:sr-only">
                        {" "}
                        {s.opportunities_this_week === 1 ? "oportunidad" : "oportunidades"}
                      </span>
                    </span>
                  </p>
                ) : null}
                <div className={cn(
                  "md:col-start-4 md:self-center md:justify-self-end",
                  s.pending && s.enabled
                    ? "col-span-full row-start-2 justify-self-start sm:col-span-1 sm:col-start-2 sm:row-start-1 sm:self-start"
                    : "col-start-2 row-start-1 self-start",
                )}>
                  {s.pending && s.enabled ? (
                    <div role="status"><SearchLoadingButton /></div>
                  ) : (
                    <Button asChild variant="outline" className="h-9">
                      <Link href={`/app/searches/${s.profile_id}`}>Ver resultados</Link>
                    </Button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {!showMissed && pro?.show && pro.reason ? <ProBanner placement="dashboard" reason={pro.reason} /> : null}

      {!hasPending || opportunities?.length ? <section>
        <h2 className="type-heading text-[22px] leading-tight">Oportunidades recientes</h2>
        <p className="mt-1 text-sm text-muted-foreground">Las de los últimos 14 días, ordenadas por Opportunity Score.</p>
        {opportunities?.length ? (
          <div className={cn(LISTING_ROWS, "mt-4")}>
            {opportunities.map((card) => (
              <ListingCard key={card.listing_id} card={card} showProfile costLine={card.listing_id != null ? costLines.get(card.listing_id) : null} priceWhyLine={card.listing_id != null ? whyLines.get(card.listing_id) : null} marginLine={card.listing_id != null ? marginLines.get(card.listing_id) : null} marginTeaser={card.listing_id != null && marginTeasers.has(card.listing_id)} />
            ))}
          </div>
        ) : (
          <p className="mt-4 rounded-lg bg-muted p-6 text-center text-sm text-muted-foreground">
            Todavía no hay oportunidades ni buenas coincidencias de los últimos 14 días. Te avisamos cuando aparezcan.
          </p>
        )}
      </section> : null}
    </div>
  );
}
