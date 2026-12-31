"use client";

import { useRouter } from "next/navigation";
import { useId, useOptimistic, useTransition } from "react";

import { trackMarketRadar } from "@/app/app/mercado/actions";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { ALL_ZONES, MARKET, marketHref, type MarketQuery, type MarketZone } from "@/lib/market-radar";
import { cn } from "@/lib/utils";

/**
 * Make, model and zone: each change goes to its own address, so a report can
 * be shared, reloaded and gone back to. A new make starts without a model.
 */
export function MarketFilters({ zones, models, query }: {
  zones: MarketZone[];
  models: { make: string; model: string }[];
  query: MarketQuery;
}) {
  const router = useRouter();
  const [pending, start] = useTransition();
  // The choice shows at once, while its report loads.
  const [chosen, choose] = useOptimistic(query);
  const id = useId();
  const makes = [...new Set(models.map((m) => m.make))];
  const ofMake = models.filter((m) => m.make === chosen.make);

  function go(next: MarketQuery) {
    void trackMarketRadar("filtered", next);
    start(() => {
      choose(next);
      router.push(marketHref(next), { scroll: false });
    });
  }

  return (
    <div role="group" aria-label="Qué mirar" aria-busy={pending} data-testid="market-filters" className={cn("grid grid-cols-2 gap-3 sm:grid-cols-3", pending && "opacity-60")}>
      <div className="space-y-1.5">
        <Label htmlFor={`${id}-make`}>Marca</Label>
        <NativeSelect id={`${id}-make`} className="w-full" value={chosen.make ?? ""}
          onChange={(e) => go({ make: e.target.value || null, model: null, zone: chosen.zone })}>
          <NativeSelectOption value="">Todas</NativeSelectOption>
          {makes.map((make) => <NativeSelectOption key={make} value={make}>{make}</NativeSelectOption>)}
        </NativeSelect>
      </div>
      <div className="space-y-1.5">
        <Label htmlFor={`${id}-model`}>Modelo</Label>
        <NativeSelect id={`${id}-model`} className="w-full" value={chosen.model ?? ""} disabled={!chosen.make}
          onChange={(e) => go({ ...chosen, model: e.target.value || null })}>
          <NativeSelectOption value="">{chosen.make ? "Elegí un modelo" : "Elegí la marca"}</NativeSelectOption>
          {ofMake.map((m) => <NativeSelectOption key={m.model} value={m.model}>{m.model}</NativeSelectOption>)}
        </NativeSelect>
      </div>
      <div className="col-span-2 space-y-1.5 sm:col-span-1">
        <Label htmlFor={`${id}-zone`}>Zona</Label>
        <NativeSelect id={`${id}-zone`} className="w-full" value={chosen.zone} onChange={(e) => go({ ...chosen, zone: e.target.value })}>
          <NativeSelectOption value={ALL_ZONES}>{MARKET.country}</NativeSelectOption>
          {zones.map((z) => <NativeSelectOption key={z.id} value={z.id}>{z.label}</NativeSelectOption>)}
        </NativeSelect>
      </div>
    </div>
  );
}
