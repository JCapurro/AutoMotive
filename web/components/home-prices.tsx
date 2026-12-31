import Link from "next/link";

import { money, number } from "@/lib/format";
import { PRICE_CHECK_PATH } from "@/lib/price-check";
import { PRICE_LOOKUP_COPY } from "@/lib/price-lookup";
import { SELLER_PRICE_COPY, SELLER_PRICE_PATH } from "@/lib/seller-price";

/**
 * The home's «No todo precio bajo es una oportunidad»: listings whose price is
 * only a down payment or an installment are flagged and never compared
 * (worker's price_partial), and how much was read in the last 24 h.
 * `lastDay` (lib/home-coverage.ts) null: the figure is left out. `tools`:
 * /precio and the seller's page, while price_lookup is on.
 */
export function HomePrices({ lastDay, sites, tools }: { lastDay: number | null; sites: number; tools: boolean }) {
  return (
    <>
      <h2 className="type-heading text-[1.75rem] leading-tight text-balance md:text-4xl">No todo precio bajo es una oportunidad</h2>
      <div className="mt-8 grid items-start gap-9 md:grid-cols-2 md:gap-12">
        <div>
          <p className="max-w-[52ch] text-base text-pretty text-muted-foreground md:text-lg">
            Algunos avisos ponen el anticipo o la cuota como si fuera el precio del auto. Cuando lo detectamos, te lo marcamos y no lo comparamos con los demás: así no pasa por oportunidad.
          </p>
          {lastDay != null && sites > 0 ? (
            <p className="mt-6 border-t-2 border-foreground pt-4" data-testid="home-coverage">
              <span className="type-figure block text-4xl leading-none md:text-5xl">{number(lastDay)}</span>
              <span className="mt-2 block text-base text-pretty">publicaciones sumadas en las últimas 24 h, de {number(sites)} {sites === 1 ? "sitio" : "sitios"}.</span>
            </p>
          ) : null}
        </div>
        <figure aria-label="Ejemplo de un anticipo publicado como precio" className="rounded-[10px] bg-muted px-4 pt-5 pb-4.5 sm:px-6.5">
          <figcaption className="text-lg leading-snug font-bold text-balance">Ejemplo: Toyota Corolla 2018</figcaption>
          <dl className="mt-3">
            <Row label="Lo que piden por otros parecidos" value={money(15500, "USD")} />
            <Row label="Este aviso dice" value={money(5200, "USD")} />
          </dl>
          <p className="mt-3 border-t pt-3 text-ui leading-snug text-pretty">
            <b>Parece un anticipo o una cuota.</b> No lo contamos como oportunidad y te sugerimos preguntar el precio total.
          </p>
        </figure>
      </div>
      {tools ? (
        <ul className="mt-8 grid border-t text-base font-semibold md:grid-cols-2 md:gap-x-12">
          <li className="border-b"><Tool href={PRICE_CHECK_PATH} label={PRICE_LOOKUP_COPY.title} hint="Pegá el link de un aviso y lo comparamos." /></li>
          <li className="border-b"><Tool href={SELLER_PRICE_PATH} label={SELLER_PRICE_COPY.title} hint={SELLER_PRICE_COPY.hint} /></li>
        </ul>
      ) : null}
    </>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-t py-2.5">
      <dt className="text-base">{label}</dt>
      <dd className="type-figure text-xl leading-tight font-bold whitespace-nowrap">{value}</dd>
    </div>
  );
}

function Tool({ href, label, hint }: { href: string; label: string; hint: string }) {
  return (
    <Link href={href} className="block rounded-sm py-3.5 outline-none focus-visible:ring-3 focus-visible:ring-ring/50">
      <span className="block underline underline-offset-4">{label}</span>
      <span className="mt-0.5 block text-ui font-normal text-muted-foreground">{hint}</span>
    </Link>
  );
}
