import { AlertTriangle } from "lucide-react";
import Link from "next/link";

import { km, money, number, pct, vehicle } from "@/lib/format";
import { priceGap, priceGapLine } from "@/lib/price-gap";
import type { Listing, PriceRef } from "@/lib/types";
import { cn } from "@/lib/utils";

export type Similar = { id: number; name: string; mileage: string | null; source: string; usd: number };
export type ComparablesWindow = { yearTol: number; kmTolPct: number; maxAgeDays: number };
type VerdictListing = Pick<Listing, "price_usd" | "price_partial" | "price" | "currency" | "year" | "mileage_km" | "make" | "model" | "trim" | "title">;

export const LOW_PRICE = "Un precio tan bajo puede tener una explicación.";

const SAME: Record<string, string> = {
  trim_transmission: " de la misma versión y caja",
  transmission: " con la misma caja",
  model: "",
};

/**
 * «¿Está bien de precio?»: the published price against the comparables'
 * median (lib/price-gap.ts). Needs no session: the listing page passes its
 * match's price_ref, the similar cars and the low-price warning; the public
 * page (/precio, `publicPage`) passes comparables() and says the gap with
 * PRICE_GAP's words, never «caro» or «barato» (docs/PLAN_ESTA_BIEN_DE_PRECIO.md §7).
 */
export function PriceVerdict({
  listing,
  sourceName,
  refs,
  minN,
  window,
  similar = [],
  cautious = false,
  publicPage = false,
}: {
  listing: VerdictListing;
  sourceName: string;
  refs: PriceRef | null;
  minN: number;
  window: ComparablesWindow;
  similar?: Similar[];
  cautious?: boolean;
  publicPage?: boolean;
}) {
  const g = priceGap(listing, refs, minN);
  if (!g || !refs) {
    const usd = listing.price_usd;
    return (
      <div data-testid="price-analysis">
        <p className="mt-3 rounded-lg bg-muted p-4 text-[15px]">
          {listing.price_partial
            ? "El precio publicado parece un anticipo o una cuota, así que no lo comparamos con otros autos."
            : listing.price == null
              ? "Este aviso no publica el precio, así que no lo comparamos con otros autos."
              : !usd
              ? "Todavía no pudimos pasar el precio publicado a dólares para compararlo."
              : !refs?.n
                ? "Todavía no encontramos autos parecidos para comparar el precio."
                : `Todavía no podemos decirlo: hay ${number(refs.n)} autos parecidos y necesitamos al menos ${minN} para comparar el precio publicado.`}
        </p>
      </div>
    );
  }

  const { usd, median, diff, gap, inLine } = g;
  const years = listing.year ? `, de ${listing.year - window.yearTol} a ${listing.year + window.yearTol}` : "";
  const mileage = listing.mileage_km ? " y con kilometraje parecido" : "";
  const model = [listing.make, listing.model].filter(Boolean).join(" ");
  const line = priceGapLine(g);

  return (
    <div data-testid="price-analysis">
      {publicPage ? (
        <p data-testid="price-gap-line" className="mt-2.5 max-w-[34ch] text-xl leading-snug">
          {line.gap ? <span className={diff > 0 ? "mark" : "font-semibold"}>{line.gap}</span> : null}
          {line.rest}
        </p>
      ) : (
        <>
          <p className="mt-2.5 max-w-[34ch] text-xl leading-snug">
            {inLine ? (
              <>Está en línea con lo que suelen pedir por autos parecidos.</>
            ) : diff > 0 ? (
              <>
                <span className="mark">Sí, está unos {money(gap, "USD")} más barato</span> que lo que suelen pedir por autos parecidos.
              </>
            ) : (
              <>Está unos {money(gap, "USD")} más caro que lo que suelen pedir por autos parecidos.</>
            )}
          </p>
          <p className="mt-1 text-sm text-muted-foreground">
            {inLine
              ? "En línea con el mercado observado."
              : `${pct(Math.abs(diff))} ${diff > 0 ? "debajo" : "arriba"} del mercado observado.`}
          </p>
        </>
      )}

      <dl className="mt-4.5 grid gap-2.5 sm:grid-cols-2">
        <div className={cn("rounded-lg px-4 pt-3.5 pb-4", diff > 0 && !inLine ? "bg-mark-soft ring-2 ring-mark ring-inset" : "bg-muted")}>
          <dt className="text-sm">Pide este auto</dt>
          <dd>
            <b className="type-figure mt-1 block text-[28px] leading-none md:text-[32px]">{money(usd, "USD")}</b>
            {listing.currency !== "USD" ? (
              <span className="mt-1.5 block text-[13px]">Publicado en {money(listing.price, listing.currency)}</span>
            ) : null}
          </dd>
        </div>
        <div className="rounded-lg bg-muted px-4 pt-3.5 pb-4">
          <dt className="text-sm text-muted-foreground">Suelen pedir por autos parecidos</dt>
          <dd>
            <b className="type-figure mt-1 block text-[28px] leading-none md:text-[32px]">{money(median, "USD")}</b>
            {refs.p25 != null && refs.p75 != null ? (
              <span className="mt-1.5 block text-[13px] text-muted-foreground">
                La mitad pide entre {money(refs.p25, "USD")} y {money(refs.p75, "USD")}
              </span>
            ) : null}
          </dd>
        </div>
      </dl>

      <p data-testid="price-basis" className="mt-3 max-w-[62ch] text-sm text-muted-foreground">
        Lo comparamos con {number(refs.n)} {model}
        {SAME[refs.level_used] ?? ""}
        {years}
        {mileage}, publicados en los últimos {window.maxAgeDays} días.
      </p>

      {cautious && diff > 0 ? (
        <p className="mt-4 grid grid-cols-[20px_1fr] gap-2.5 rounded-lg bg-warn-soft px-3.5 py-3 text-[15px]">
          <AlertTriangle className="mt-0.5 size-4 text-warn" aria-hidden />
          <span>
            <b className="font-bold">{LOW_PRICE}</b> Antes de ir a verlo, preguntale al vendedor
            por qué lo vende a ese precio.
          </span>
        </p>
      ) : null}

      {similar.length ? (
        <>
          <h3 className="mt-6 text-[15px] font-bold">Algunos autos parecidos</h3>
          <ol className="mt-1">
            <li className="mark-row -mx-2.5 grid grid-cols-[minmax(0,1fr)_auto] items-center gap-4 px-2.5 py-2.5">
              <span className="min-w-0 leading-tight font-semibold">
                Este auto
                <span className="mt-0.5 block text-[13px] font-normal">
                  {[vehicle(listing), km(listing.mileage_km), sourceName].filter(Boolean).join(", ")}
                </span>
              </span>
              <span className="type-figure text-right text-[17px]">{money(usd, "USD")}</span>
            </li>
            {similar.map((s) => (
              <li key={s.id} className="-mx-2.5 border-t px-2.5">
                <Link href={`/app/listings/${s.id}`} className="group grid grid-cols-[minmax(0,1fr)_auto] items-center gap-4 py-2.5">
                  <span className="min-w-0 leading-tight font-semibold group-hover:underline">
                    {s.name}
                    <span className="mt-0.5 block text-[13px] font-normal text-muted-foreground">
                      {[s.mileage, s.source].filter(Boolean).join(", ")}
                    </span>
                  </span>
                  <span className="type-figure text-right text-[17px]">{money(s.usd, "USD")}</span>
                </Link>
              </li>
            ))}
          </ol>
        </>
      ) : null}
    </div>
  );
}
