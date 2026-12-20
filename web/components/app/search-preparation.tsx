import { BellRing, Check, Loader2 } from "lucide-react";

import { AutoRefresh } from "@/components/app/auto-refresh";
import { Button } from "@/components/ui/button";
import { thousands } from "@/lib/format";

export function SearchLoadingButton() {
  return (
    <Button disabled className="h-9 gap-2 px-4 disabled:opacity-100">
      <Loader2 className="size-4 animate-spin motion-reduce:animate-none" aria-hidden />
      Cargando…
    </Button>
  );
}

/**
 * A search being prepared. It splits "now" (what is already published) from
 * "from now on" (the new listings we alert about), so nobody reads the first
 * pass as the whole value and nobody feels they must watch the page.
 * `email`: where its alerts go. `trialEnds`: the free trial's end, already formatted.
 */
export function SearchPreparation({ email = null, trialEnds = null, trialFull = null, immediate = true, matching = null }: {
  email?: string | null; trialEnds?: string | null;
  /** Published listings that already pass the search's filters (lib/search-preparation.ts); null: no number to say. */
  matching?: number | null;
  /** The plan includes immediate alerts (lib/pro.ts includesImmediateAlerts); without them, only the daily digest. */
  immediate?: boolean;
  /** The trial's quota, once used up: no new listing is announced (docs/PRUEBA_HONESTA.md). */
  trialFull?: number | null;
} = {}) {
  const to = email ? <>a <span className="[overflow-wrap:anywhere]">{email}</span></> : "por email";
  return (
    <section role="status" aria-label="Preparación de resultados" data-testid="search-preparation" className="rounded-lg border bg-muted/50 p-5 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-5">
        <div className="max-w-xl space-y-4">
          <h2 className="type-heading text-[22px] leading-tight" data-testid="search-active">Tu búsqueda ya está vigilando</h2>
          <ul className="space-y-3 text-sm leading-relaxed">
            <li className="flex gap-3">
              <Check className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
              <span>
                <strong className="font-semibold">Ahora:</strong>{" "}
                {matching != null ? (
                  <span data-testid="preparation-matching">
                    ya encontramos{" "}
                    <strong className="font-semibold">{matching === 1 ? "1 publicación que coincide" : `${thousands(matching)} publicaciones que coinciden`}</strong>{" "}
                    con lo que pediste. {matching === 1 ? "La estamos revisando" : "Las estamos revisando una por una"}: {matching === 1 ? "suele aparecer" : "las primeras suelen aparecer"} acá en{" "}
                    <strong className="font-semibold">uno o dos minutos</strong> y esta página se actualiza sola.
                  </span>
                ) : (
                  <>
                    revisamos lo publicado en los últimos 30 días. Lleva{" "}
                    <strong className="font-semibold">al menos 2 minutos</strong> y esta página se actualiza sola.
                  </>
                )}
              </span>
            </li>
            <li className="flex gap-3">
              <BellRing className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
              <span>
                <strong className="font-semibold">Desde ahora:</strong>{" "}
                {trialFull != null ? (
                  <>tu prueba ya usó sus {trialFull} resultados, así que no vamos a avisarte de los autos nuevos.</>
                ) : trialEnds && !immediate ? (
                  <>los autos nuevos que encajen te llegan {to} en un resumen diario. No hace falta que vuelvas a entrar.</>
                ) : trialEnds ? (
                  <>de los autos nuevos que encajen, los mejores te llegan {to} en el momento y otros, en un resumen diario. No hace falta que vuelvas a entrar.</>
                ) : (
                  <>cada auto nuevo que encaje te llega {to}. No hace falta que vuelvas a entrar.</>
                )}
              </span>
            </li>
          </ul>
          {trialEnds ? <p className="text-xs text-muted-foreground">Tu prueba gratis sigue hasta el {trialEnds} (hora argentina).</p> : null}
        </div>
        <SearchLoadingButton />
      </div>
      <AutoRefresh />
    </section>
  );
}
