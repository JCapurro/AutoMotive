"use client";

import { useRouter } from "next/navigation";
import { type FormEvent, useEffect, useRef, useState, useSyncExternalStore } from "react";

import { checkManual, logLookupPageEvent, lookupLink, type LinkAnswer, type ManualAnswer, pollLookup } from "@/app/precio/actions";
import { LandingSearch } from "@/components/landing-search";
import { type ComparablesWindow, PriceVerdict } from "@/components/price-verdict";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { analyticsEvent } from "@/lib/google-analytics";
import { km, money, number, vehicle } from "@/lib/format";
import { PRICE_CHECK_COPY } from "@/lib/price-check";
import { LOOKUP_POLL_MS, LOOKUP_WAIT_MS, type LookupProblem, type ManualField, offersForm, PRICE_LOOKUP_COPY as COPY } from "@/lib/price-lookup";

type Make = { make: string; models: string[] };
type LinkState = { step: "idle" } | { step: "searching" } | { step: "reading" } | { step: "problem"; problem: LookupProblem | "offline" };

const FIELDS: ManualField[] = ["make", "model", "year", "km", "price"];
const noop = () => () => {};
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export function PriceLookup({ makes, minN, window: comparablesWindow }: { makes: Make[]; minN: number; window: ComparablesWindow }) {
  const router = useRouter();
  // Before hydration a tap would submit the bare form and reload the page: the buttons wait.
  const hydrated = useSyncExternalStore(noop, () => true, () => false);
  const [link, setLink] = useState("");
  const [linkState, setLinkState] = useState<LinkState>({ step: "idle" });
  const [fields, setFields] = useState({ make: "", model: "", year: "", km: "", price: "", currency: "USD" });
  const [answer, setAnswer] = useState<ManualAnswer | null>(null);
  const [comparing, setComparing] = useState(false);
  const [offline, setOffline] = useState(false);
  const viewed = useRef(false);
  const alive = useRef(true);
  const result = useRef<HTMLDivElement>(null);
  const form = useRef<HTMLElement>(null);

  useEffect(() => {
    alive.current = true;
    if (!viewed.current) {
      viewed.current = true;
      analyticsEvent("price_lookup_viewed", {});
      void logLookupPageEvent("price_lookup_viewed").catch(() => undefined);
    }
    return () => { alive.current = false; };
  }, []);

  useEffect(() => {
    if (answer?.status === "compared") result.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [answer]);

  const busy = linkState.step === "searching" || linkState.step === "reading";

  async function submitLink(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setLinkState({ step: "searching" });
    try {
      let next: LinkAnswer = await lookupLink(link);
      const until = Date.now() + LOOKUP_WAIT_MS;
      while (next.status === "pending" && Date.now() < until && alive.current) {
        setLinkState({ step: "reading" });
        await sleep(LOOKUP_POLL_MS);
        next = await pollLookup(next.requestId);
      }
      if (!alive.current) return;
      if (next.status === "found") {
        router.push(next.href);
        return;
      }
      setLinkState({ step: "problem", problem: next.status === "problem" ? next.problem : "paused" });
    } catch {
      setLinkState({ step: "problem", problem: "offline" });
    }
  }

  async function submitCar(event: FormEvent) {
    event.preventDefault();
    if (comparing) return;
    setComparing(true);
    setOffline(false);
    try {
      setAnswer(await checkManual(fields));
    } catch {
      setOffline(true);
    }
    setComparing(false);
  }

  const set = (name: keyof typeof fields) => (value: string) => {
    setFields((f) => ({ ...f, [name]: value }));
    setAnswer(null);
  };
  const invalid = answer?.status === "invalid" ? answer.field : null;
  const models = makes.find((m) => m.make.toLowerCase() === fields.make.trim().toLowerCase())?.models ?? [];

  return (
    <>
      <section aria-labelledby="price-lookup-link">
        <form onSubmit={submitLink} noValidate>
          <Label id="price-lookup-link" htmlFor="price-lookup-url" className="type-heading text-lg">{COPY.linkLabel}</Label>
          <div className="mt-3 flex flex-col gap-3 sm:flex-row">
            <Input
              id="price-lookup-url"
              type="url"
              inputMode="url"
              autoComplete="off"
              value={link}
              placeholder={COPY.linkPlaceholder}
              onChange={(e) => {
                setLink(e.target.value);
                if (linkState.step === "problem") setLinkState({ step: "idle" });
              }}
              className="h-12 text-base"
            />
            <Button type="submit" size="lg" className="h-12" disabled={!hydrated || busy}>{COPY.linkButton}</Button>
          </div>
        </form>
        <div aria-live="polite">
          {busy ? (
            <p data-testid="price-lookup-waiting" className="mt-3 rounded-lg bg-muted p-4 text-[15px]">
              {linkState.step === "reading" ? COPY.reading : COPY.searching}
            </p>
          ) : null}
          {linkState.step === "problem" ? (
            <div data-testid="price-lookup-problem" className="mt-3 rounded-lg bg-muted p-4 text-[15px]">
              <p>{linkState.problem === "offline" ? COPY.offline : COPY.problems[linkState.problem]}</p>
              {linkState.problem !== "offline" && offersForm(linkState.problem) ? (
                <button
                  type="button"
                  onClick={() => form.current?.scrollIntoView({ behavior: "smooth", block: "start" })}
                  className="mt-1 inline-flex min-h-11 items-center font-semibold underline underline-offset-4"
                >
                  {COPY.formTitle}
                </button>
              ) : null}
            </div>
          ) : null}
        </div>
      </section>

      <section ref={form} aria-labelledby="price-lookup-car" className="scroll-mt-4 border-t pt-6">
        <h2 id="price-lookup-car" className="type-heading text-lg">{COPY.formTitle}</h2>
        <form onSubmit={submitCar} noValidate className="mt-3 grid grid-cols-2 gap-x-3 gap-y-4">
          {FIELDS.map((name) => (
            <div key={name} className={name === "price" ? "col-span-2 sm:col-span-1" : ""}>
              <Label htmlFor={`price-lookup-${name}`}>{COPY[name]}</Label>
              <Input
                id={`price-lookup-${name}`}
                list={name === "make" || name === "model" ? `price-lookup-${name}s` : undefined}
                inputMode={name === "year" || name === "km" || name === "price" ? "numeric" : undefined}
                autoComplete="off"
                value={fields[name]}
                onChange={(e) => set(name)(e.target.value)}
                aria-invalid={invalid === name || undefined}
                aria-describedby={invalid === name ? "price-lookup-field-error" : undefined}
                className="mt-1.5 h-12 text-base"
              />
              {invalid === name ? (
                <p id="price-lookup-field-error" role="alert" className="mt-1 text-sm text-destructive">{COPY.fieldErrors[name]}</p>
              ) : null}
            </div>
          ))}
          <div className="col-span-2 sm:col-span-1">
            <Label htmlFor="price-lookup-currency">{COPY.currency}</Label>
            <select
              id="price-lookup-currency"
              value={fields.currency}
              onChange={(e) => set("currency")(e.target.value)}
              className="mt-1.5 h-12 w-full rounded-md border border-input bg-background px-3 text-base"
            >
              <option value="USD">{COPY.usd}</option>
              <option value="ARS">{COPY.ars}</option>
            </select>
          </div>
          <datalist id="price-lookup-makes">{makes.map((m) => <option key={m.make} value={m.make} />)}</datalist>
          <datalist id="price-lookup-models">{models.map((m) => <option key={m} value={m} />)}</datalist>
          <Button type="submit" size="lg" className="col-span-2 h-12" disabled={!hydrated || comparing}>
            {comparing ? COPY.comparing : COPY.formButton}
          </Button>
        </form>
        {offline || answer?.status === "problem" ? (
          <p role="alert" data-testid="price-lookup-form-problem" className="mt-3 rounded-lg bg-muted p-4 text-[15px]">
            {offline ? COPY.offline : answer?.status === "problem" && answer.problem === "limit" ? COPY.problems.limit : PRICE_CHECK_COPY.busy}
          </p>
        ) : null}
      </section>

      {answer?.status === "compared" ? (
        <div ref={result} data-testid="price-lookup-result" className="scroll-mt-4 space-y-8">
          <section aria-labelledby="price-lookup-compare">
            <p className="text-[15px] font-semibold">
              {[vehicle({ ...answer.car, title: "" }), km(answer.car.km), money(answer.car.price, answer.car.currency)].filter(Boolean).join(" · ")}
            </p>
            <h2 id="price-lookup-compare" className="type-heading mt-3 text-lg">{PRICE_CHECK_COPY.compareTitle}</h2>
            {answer.priceUsd == null ? (
              <p className="mt-3 rounded-lg bg-muted p-4 text-[15px]">{COPY.noRate}</p>
            ) : (answer.comparables?.n ?? 0) < minN ? (
              <div data-testid="price-lookup-few" className="mt-3 rounded-lg bg-muted p-4 text-[15px]">
                <p className="font-semibold">{COPY.notEnough}</p>
                <p className="mt-1">{COPY.notEnoughCount.replace("{n}", number(answer.comparables?.n ?? 0)).replace("{min}", String(minN))}</p>
              </div>
            ) : answer.unreliable ? (
              <p data-testid="price-check-unreliable" className="mt-3 rounded-lg bg-muted p-4 text-[15px]">{PRICE_CHECK_COPY.unreliable}</p>
            ) : (
              <>
                <PriceVerdict
                  listing={{
                    make: answer.car.make, model: answer.car.model, trim: null, title: "", year: answer.car.year,
                    mileage_km: answer.car.km, price: answer.car.price, currency: answer.car.currency,
                    price_usd: answer.priceUsd, price_partial: false,
                  }}
                  sourceName=""
                  refs={answer.comparables}
                  minN={minN}
                  window={comparablesWindow}
                  publicPage
                />
                {answer.car.km == null ? <p className="mt-2 text-sm text-muted-foreground">{COPY.noKm}</p> : null}
              </>
            )}
          </section>
          <section id="crear-busqueda" aria-labelledby="price-lookup-cta" className="rounded-md border-2 border-foreground p-4 sm:p-6">
            <h2 id="price-lookup-cta" className="type-display text-[1.6rem] leading-tight text-balance">{PRICE_CHECK_COPY.ctaTitle}</h2>
            <p className="mt-2 text-[15px] text-muted-foreground">{PRICE_CHECK_COPY.ctaText}</p>
            <LandingSearch
              key={answer.prompt}
              initialText={answer.prompt}
              onStart={() => {
                analyticsEvent("price_lookup_cta_started", {});
                void logLookupPageEvent("price_lookup_cta_started").catch(() => undefined);
              }}
            />
          </section>
        </div>
      ) : null}
    </>
  );
}
