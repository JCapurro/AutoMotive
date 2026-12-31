"use client";

import Link from "next/link";
import { type FormEvent, useEffect, useRef, useState, useSyncExternalStore } from "react";

import { checkSellerPrice, type SellerAnswer } from "@/app/a-cuanto-publico-mi-auto/actions";
import { logLookupPageEvent } from "@/app/precio/actions";
import { LandingSearch } from "@/components/landing-search";
import { CarFields, type Make } from "@/components/price-check/car-fields";
import { Button } from "@/components/ui/button";
import { money, number } from "@/lib/format";
import { analyticsEvent } from "@/lib/google-analytics";
import { PRICE_CHECK_COPY } from "@/lib/price-check";
import { CAR_FIELDS, type ManualField, PRICE_LOOKUP_COPY } from "@/lib/price-lookup";
import { SELLER_PRICE_COPY as COPY, sellerBasis } from "@/lib/seller-price";

const noop = () => () => {};

/** The seller's form and what cars like theirs are published at. `agencyHref`: what the agencies' plan gives (/planes), while their panel is on. */
export function SellerPrice({ makes, minN, window, agencyHref }: {
  makes: Make[]; minN: number; window: { yearTol: number; maxAgeDays: number }; agencyHref: string | null;
}) {
  // Before hydration a tap would submit the bare form and reload the page: the button waits.
  const hydrated = useSyncExternalStore(noop, () => true, () => false);
  const [fields, setFields] = useState<Record<ManualField, string>>({ make: "", model: "", year: "", km: "", price: "" });
  const [answer, setAnswer] = useState<SellerAnswer | null>(null);
  const [working, setWorking] = useState(false);
  const [offline, setOffline] = useState(false);
  const viewed = useRef(false);
  const result = useRef<HTMLElement>(null);

  useEffect(() => {
    if (viewed.current) return;
    viewed.current = true;
    analyticsEvent("seller_price_viewed", {});
    void logLookupPageEvent("seller_price_viewed").catch(() => undefined);
  }, []);

  useEffect(() => {
    if (answer?.status === "answered") result.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [answer]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (working) return;
    setWorking(true);
    setOffline(false);
    try {
      setAnswer(await checkSellerPrice(fields));
    } catch {
      setOffline(true);
    }
    setWorking(false);
  }

  return (
    <>
      <form onSubmit={submit} noValidate aria-label={COPY.formTitle} className="grid grid-cols-2 gap-x-3 gap-y-4">
        <CarFields
          fields={CAR_FIELDS}
          values={fields}
          onChange={(name, value) => {
            setFields((f) => ({ ...f, [name]: value }));
            setAnswer(null);
          }}
          invalid={answer?.status === "invalid" ? answer.field : null}
          makes={makes}
        />
        <Button type="submit" size="lg" className="col-span-2 h-12" disabled={!hydrated || working}>
          {working ? COPY.working : COPY.button}
        </Button>
      </form>

      {offline || answer?.status === "problem" ? (
        <p role="alert" className="rounded-lg bg-muted p-4 text-[15px]">
          {offline ? PRICE_LOOKUP_COPY.offline : answer?.status === "problem" && answer.problem === "limit" ? PRICE_LOOKUP_COPY.problems.limit : PRICE_CHECK_COPY.busy}
        </p>
      ) : null}

      {answer?.status === "answered" ? (
        <section ref={result} data-testid="seller-price-result" aria-labelledby="seller-price-title" className="scroll-mt-4">
          <h2 id="seller-price-title" className="type-heading text-lg">{COPY.resultTitle}</h2>
          {answer.price.status === "priced" ? (
            <>
              <dl className="mt-3 grid gap-2.5 sm:grid-cols-3">
                <Figure label={COPY.low} usd={answer.price.p25} />
                <Figure label={COPY.middle} usd={answer.price.median} main />
                <Figure label={COPY.high} usd={answer.price.p75} />
              </dl>
              <p className="mt-3 max-w-[62ch] text-sm text-muted-foreground">{sellerBasis(answer.car, answer.price.n, window)}</p>
              <p className="mt-2 max-w-[62ch] text-sm text-muted-foreground">{COPY.note}</p>
            </>
          ) : answer.price.status === "spread" ? (
            <p className="mt-3 rounded-lg bg-muted p-4 text-[15px]">{COPY.spread}</p>
          ) : (
            <div className="mt-3 rounded-lg bg-muted p-4 text-[15px]">
              <p className="font-semibold">{PRICE_LOOKUP_COPY.notEnough}</p>
              <p className="mt-1">{`Encontramos ${number(answer.price.n)} y hacen falta ${minN} para darte una referencia.`}</p>
            </div>
          )}

          <div id="crear-busqueda" className="mt-8 rounded-md border-2 border-foreground p-4 sm:p-6">
            <h2 className="type-display text-[1.6rem] leading-tight text-balance">{COPY.nextTitle}</h2>
            <p className="mt-2 text-[15px] text-muted-foreground">{COPY.nextText}</p>
            <LandingSearch
              onStart={() => {
                analyticsEvent("seller_price_cta_started", {});
                void logLookupPageEvent("seller_price_cta_started").catch(() => undefined);
              }}
            />
          </div>
        </section>
      ) : null}

      {agencyHref ? (
        <p className="border-t pt-5 text-[15px]">
          <Link href={agencyHref} className="inline-flex min-h-11 items-center font-semibold underline underline-offset-4">{COPY.agency}</Link>
        </p>
      ) : null}
    </>
  );
}

function Figure({ label, usd, main = false }: { label: string; usd: number; main?: boolean }) {
  return (
    <div className={main ? "rounded-lg bg-mark-soft px-4 pt-3.5 pb-4 ring-2 ring-mark ring-inset" : "rounded-lg bg-muted px-4 pt-3.5 pb-4"}>
      <dt className="text-sm">{label}</dt>
      <dd className="type-figure mt-1 text-[28px] leading-none md:text-[30px]">{money(usd, "USD")}</dd>
    </div>
  );
}
