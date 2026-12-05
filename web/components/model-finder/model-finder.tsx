"use client";

import { Check, ChevronDown, ChevronLeft } from "lucide-react";
import { useEffect, useId, useRef, useState, useSyncExternalStore, useTransition } from "react";

import { type FinderAnswer, findModels } from "@/app/elegir/actions";
import { LandingSearch } from "@/components/landing-search";
import { logFinderEvent, rememberFinderPick } from "@/components/model-finder/finder-events";
import { Button } from "@/components/ui/button";
import {
  type Answers,
  BUDGETS,
  budgetLabel,
  GEARBOXES,
  type Gearbox,
  MAX_PRIORITIES,
  PEOPLE,
  type People,
  type Pick,
  PRIORITIES,
  type Priority,
  type Use,
  USES,
} from "@/lib/model-finder";
import { cn } from "@/lib/utils";

const STEPS = ["budget", "use", "people", "gearbox", "priorities"] as const;
type Step = (typeof STEPS)[number];

const QUESTIONS: Record<Step, { title: string; hint?: string }> = {
  budget: { title: "¿Cuánto querés gastar?" },
  use: { title: "¿Para qué lo vas a usar?" },
  people: { title: "¿Cuántos viajan casi siempre?" },
  gearbox: { title: "¿Caja?" },
  priorities: { title: "¿Qué es lo que más te importa?", hint: "Elegí hasta 2." },
};

const noop = () => () => {};
const AR = new Intl.NumberFormat("es-AR");
const REDUCED = "(prefers-reduced-motion: reduce)";
const watchReduced = (cb: () => void) => {
  const mq = window.matchMedia(REDUCED);
  mq.addEventListener("change", cb);
  return () => mq.removeEventListener("change", cb);
};
/** How long a tapped answer shows as chosen before the next question slides in. */
const PICKED_MS = 170;
/** The «Buscar este» panel opens in this time (CSS below says the same). */
const OPEN_MS = 260;

const HEADING = "type-heading text-[1.6rem] leading-tight outline-none md:text-3xl";

function years(p: Pick): string {
  return p.yearFrom === p.yearTo ? String(p.yearFrom) : `${p.yearFrom} o ${p.yearTo}`;
}

/** Brings the block's top into view only when it is off screen, smoothly unless motion is reduced. */
function bringIntoView(el: HTMLElement | null, reduced: boolean) {
  if (!el) return;
  const { top } = el.getBoundingClientRect();
  if (top >= 8 && top <= window.innerHeight * 0.35) return;
  el.scrollIntoView({ block: "start", behavior: reduced ? "auto" : "smooth" });
}

/**
 * A big answer: the whole row is the target. Same language as the landing's chips:
 * a grey panel, the highlighter yellow with a navy edge once chosen.
 */
function Choice({ selected, onClick, children, testId, dim }: {
  selected?: boolean;
  onClick: () => void;
  children: React.ReactNode;
  testId?: string;
  dim?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={selected}
      aria-disabled={dim || undefined}
      data-testid={testId}
      className={cn(
        "group flex min-h-14 w-full items-center justify-between gap-3 rounded-[10px] bg-muted px-4 py-3 text-left text-[17px] font-semibold outline-none select-none",
        "transition-[background-color,box-shadow,transform,color] duration-150 ease-out motion-reduce:transition-none",
        "hover:shadow-[inset_0_0_0_1.5px_var(--border)] focus-visible:ring-3 focus-visible:ring-ring/50",
        "active:scale-[0.985] active:bg-border motion-reduce:active:scale-100",
        "aria-pressed:bg-(--mark) aria-pressed:text-[#14213d] aria-pressed:shadow-[inset_0_0_0_1.5px_#14213d]",
        "disabled:opacity-60 aria-disabled:cursor-default aria-disabled:text-muted-foreground aria-disabled:active:scale-100 aria-disabled:active:bg-muted",
      )}
    >
      <span className="min-w-0">{children}</span>
      <span
        aria-hidden
        className={cn(
          "grid size-6 shrink-0 place-items-center rounded-full transition-[background-color,box-shadow,transform] duration-150 ease-out motion-reduce:transition-none",
          selected ? "scale-100 bg-[#14213d] text-(--mark)" : "scale-90 shadow-[inset_0_0_0_1.5px_var(--border)] group-hover:shadow-[inset_0_0_0_1.5px_var(--faint)]",
        )}
      >
        <Check className={cn("size-3.5 transition-opacity duration-150", selected ? "opacity-100" : "opacity-0")} strokeWidth={3} />
      </span>
    </button>
  );
}

/** One bar per question; the filled part slides along as the answers come in. */
function Progress({ step, total }: { step: number; total: number }) {
  return (
    <div aria-hidden className="grid gap-1" style={{ gridTemplateColumns: `repeat(${total}, minmax(0, 1fr))` }}>
      {Array.from({ length: total }, (_, i) => (
        <div key={i} className="h-1.5 overflow-hidden rounded-full bg-muted">
          <div
            className="h-full origin-left rounded-full bg-foreground transition-transform duration-300 ease-out motion-reduce:transition-none"
            style={{ transform: `scaleX(${i <= step ? 1 : 0})`, transitionDelay: i === step ? "60ms" : "0ms" }}
          />
        </div>
      ))}
    </div>
  );
}

/** While the models are looked up: the cards' shape, with the platform's loading shimmer. */
function PicksSkeleton() {
  return (
    <ol className="space-y-3" aria-hidden>
      {[0, 1, 2].map((i) => (
        <li key={i} className="rounded-lg border bg-card p-4 motion-safe:animate-in motion-safe:fade-in-0 motion-safe:duration-300 motion-safe:fill-mode-both" style={{ animationDelay: `${i * 80}ms` }}>
          <div data-slot="skeleton" className="h-5 w-1/2 rounded" />
          <div data-slot="skeleton" className="mt-2 h-4 w-2/3 rounded" />
          <div data-slot="skeleton" className="mt-3 h-4 w-full rounded" />
          <div data-slot="skeleton" className="mt-1.5 h-4 w-4/5 rounded" />
          <div data-slot="skeleton" className="mt-4 h-12 w-full rounded-lg sm:w-36" />
        </li>
      ))}
    </ol>
  );
}

export function ModelFinder({ fxRate }: { fxRate: number | null }) {
  const [step, setStep] = useState(0);
  const [direction, setDirection] = useState<"forward" | "back">("forward");
  const [currency, setCurrency] = useState<"USD" | "ARS">("USD");
  const [budget, setBudget] = useState<string | null>(null);
  const [use, setUse] = useState<Use | null>(null);
  const [people, setPeople] = useState<People | null>(null);
  const [gearbox, setGearbox] = useState<Gearbox | null>(null);
  const [priorities, setPriorities] = useState<Priority[]>([]);
  const [result, setResult] = useState<FinderAnswer | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  // A panel stays mounted after its first opening, so it can also close with the animation.
  const [mounted, setMounted] = useState<string[]>([]);
  const [pending, start] = useTransition();
  const hydrated = useSyncExternalStore(noop, () => true, () => false);
  const reduced = useSyncExternalStore(watchReduced, () => window.matchMedia(REDUCED).matches, () => false);
  const started = useRef(false);
  const top = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const advancing = useRef<ReturnType<typeof setTimeout> | null>(null);
  const panels = useRef<Map<string, HTMLDivElement>>(new Map());
  const headingId = useId();
  const resultsId = useId();

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    logFinderEvent("model_finder_started");
  }, []);

  useEffect(() => () => {
    if (advancing.current) clearTimeout(advancing.current);
  }, []);

  // Each new question, the wait and the results: the title takes the focus and comes into view.
  // The first question stays as it is, under the page's title.
  const shown = useRef<{ step: number; result: FinderAnswer | null; pending: boolean }>({ step: 0, result: null, pending: false });
  useEffect(() => {
    const was = shown.current;
    if (was.step === step && was.result === result && was.pending === pending) return;
    shown.current = { step, result, pending };
    heading.current?.focus({ preventScroll: true });
    bringIntoView(top.current, reduced);
  }, [step, result, pending, reduced]);

  const answered = (name: Step, value: string | string[]) => logFinderEvent("model_finder_answered", { step: name, value });

  function go(to: number) {
    if (advancing.current) {
      clearTimeout(advancing.current);
      advancing.current = null;
    }
    setDirection(to < step ? "back" : "forward");
    setStep(Math.max(0, Math.min(to, STEPS.length - 1)));
  }

  // The tapped answer shows as chosen for a moment, then the next question comes in.
  function next() {
    if (advancing.current) return;
    advancing.current = setTimeout(() => {
      advancing.current = null;
      setDirection("forward");
      setStep((s) => Math.min(s + 1, STEPS.length - 1));
    }, reduced ? 0 : PICKED_MS);
  }

  function submit(chosen: Priority[]) {
    if (!budget || !use || !people || !gearbox) return;
    answered("priorities", chosen);
    const answers: Answers = { budget, use, people, gearbox, priorities: chosen };
    start(async () => {
      let answer: FinderAnswer;
      try {
        answer = await findModels(answers);
      } catch {
        answer = { status: "failed" };
      }
      setResult(answer);
      if (answer.status === "ok") {
        logFinderEvent("model_finder_results", {
          n: answer.picks.length, budget, use, people, gearbox, priorities: chosen,
          nearby: answer.picks.filter((p) => p.nearby).length,
        });
      }
    });
  }

  function startOver() {
    setResult(null);
    setOpen(null);
    setMounted([]);
    setDirection("back");
    setStep(0);
  }

  function searchThis(p: Pick, rank: number) {
    const key = `${p.make} ${p.model}`;
    setOpen((current) => (current === key ? null : key));
    if (open === key) return;
    setMounted((m) => (m.includes(key) ? m : [...m, key]));
    // Once open, the search box comes into view if it fell below the fold.
    setTimeout(() => {
      const panel = panels.current.get(key);
      if (!panel) return;
      const { bottom } = panel.getBoundingClientRect();
      if (bottom > window.innerHeight) panel.scrollIntoView({ block: "nearest", behavior: reduced ? "auto" : "smooth" });
    }, reduced ? 0 : OPEN_MS);
    rememberFinderPick(p.make, p.model);
    logFinderEvent("model_finder_search_clicked", { make: p.make, model: p.model, rank, year_from: p.yearFrom });
  }

  const enter = cn(
    "motion-safe:animate-in motion-safe:fade-in-0 motion-safe:duration-200 motion-safe:ease-out",
    direction === "forward" ? "motion-safe:slide-in-from-right-6" : "motion-safe:slide-in-from-left-6",
  );

  if (result?.status === "ok") {
    return (
      <div ref={top} className="scroll-mt-6 space-y-5" data-testid="model-finder-results">
        <div aria-live="polite" aria-labelledby={resultsId} className="space-y-5">
          {result.picks.length ? (
            <>
              <h2 id={resultsId} ref={heading} tabIndex={-1} className={cn(HEADING, "motion-safe:animate-in motion-safe:fade-in-0 motion-safe:duration-300")}>
                {result.picks.length === 1 ? "Este te alcanza" : `Estos ${result.picks.length} te alcanzan`}
              </h2>
              <ol className="space-y-3">
                {result.picks.map((p, i) => {
                  const key = `${p.make} ${p.model}`;
                  const isOpen = open === key;
                  const panelId = `${resultsId}-${i}`;
                  return (
                    <li
                      key={key}
                      data-testid="model-finder-pick"
                      className={cn(
                        "rounded-lg border bg-card p-4 transition-[border-color,box-shadow] duration-200 motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-bottom-3 motion-safe:duration-300 motion-safe:ease-out motion-safe:fill-mode-both",
                        isOpen && "border-foreground shadow-[0_0_0_1px_var(--foreground)]",
                      )}
                      style={{ animationDelay: `${80 + i * 70}ms` }}
                    >
                      <p className="text-[19px] leading-snug font-bold">{key}</p>
                      <p className="mt-0.5 text-[15px] text-muted-foreground">
                        {years(p)} · piden unos <span className="type-figure text-foreground">USD {AR.format(p.priceUsd)}</span>
                      </p>
                      <p className="mt-2 text-[15px] leading-snug">{p.reason}.</p>
                      <Button
                        type="button"
                        className="mt-3 h-12 w-full gap-2 text-[16px] active:scale-[0.985] motion-reduce:active:scale-100 sm:w-auto sm:px-5"
                        variant={isOpen ? "outline" : "default"}
                        aria-expanded={isOpen}
                        aria-controls={panelId}
                        onClick={() => searchThis(p, i + 1)}
                        data-testid="model-finder-search"
                      >
                        {isOpen ? "Cerrar" : "Buscar este"}
                        <ChevronDown aria-hidden className={cn("size-4 transition-transform duration-200 motion-reduce:transition-none", isOpen && "rotate-180")} />
                      </Button>
                      <div
                        id={panelId}
                        className={cn(
                          "grid transition-[grid-template-rows,opacity] duration-[260ms] ease-out motion-reduce:transition-none",
                          isOpen ? "grid-rows-[1fr] opacity-100" : "grid-rows-[0fr] opacity-0",
                        )}
                        inert={!isOpen}
                      >
                        <div
                          className="min-h-0 overflow-hidden"
                          ref={(el) => {
                            if (el) panels.current.set(key, el);
                            else panels.current.delete(key);
                          }}
                        >
                          {mounted.includes(key) ? (
                            <div className="mt-1">
                              <LandingSearch initialText={p.prompt} />
                            </div>
                          ) : null}
                        </div>
                      </div>
                    </li>
                  );
                })}
              </ol>
              {/*
                Plan gratis (1 búsqueda) con 3 modelos: el lugar para ofrecer el Pase
                («Seguí los 3 a la vez»). Lo decide Juan (diseño, «Decisiones de Juan» 2):
                no se construye en la versión 1.
              */}
              <p className="text-sm text-muted-foreground motion-safe:animate-in motion-safe:fade-in-0 motion-safe:duration-300 motion-safe:fill-mode-both" style={{ animationDelay: `${120 + result.picks.length * 70}ms` }}>
                Precios que se piden en los avisos de las últimas semanas. Cada búsqueda te avisa cuando aparece uno a buen precio.
              </p>
            </>
          ) : (
            <div className={cn("space-y-3", enter)}>
              <h2 id={resultsId} ref={heading} tabIndex={-1} className={HEADING}>Probá con otro presupuesto</h2>
              <p className="text-[16px]">Con más margen en el precio o «Me da igual» en la caja aparecen más modelos.</p>
            </div>
          )}
        </div>
        <Button type="button" variant="outline" className="h-12 w-full gap-1.5 text-[15.5px] sm:w-auto sm:px-5" onClick={startOver}>
          <ChevronLeft aria-hidden className="size-4" />
          Cambiar respuestas
        </Button>
      </div>
    );
  }

  const name = STEPS[step];
  const question = QUESTIONS[name];
  const choose = <T extends string>(set: (v: T) => void, value: T) => () => {
    if (advancing.current) return;
    set(value);
    answered(name, value);
    next();
  };

  return (
    // The tallest question sets the height, so the footer doesn't jump between questions.
    <div ref={top} className="min-h-[34rem] scroll-mt-6 space-y-4 sm:min-h-[32rem]" data-testid="model-finder">
      <div className="space-y-2.5">
        <div className="flex min-h-11 items-center justify-between gap-3 text-sm text-muted-foreground">
          <span className="font-medium tabular-nums">Pregunta {step + 1} de {STEPS.length}</span>
          {step > 0 && !pending ? (
            <button
              type="button"
              className="-mr-2 inline-flex min-h-11 items-center gap-0.5 rounded-md px-2 font-semibold text-foreground outline-none transition-colors hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 active:bg-border motion-safe:animate-in motion-safe:fade-in-0"
              onClick={() => go(step - 1)}
            >
              <ChevronLeft aria-hidden className="size-4" strokeWidth={2.4} />
              Volver
            </button>
          ) : null}
        </div>
        <Progress step={pending ? STEPS.length : step} total={STEPS.length} />
      </div>

      {pending ? (
        <div aria-live="polite" className="space-y-4 pt-1 motion-safe:animate-in motion-safe:fade-in-0 motion-safe:duration-200">
          <h2 ref={heading} tabIndex={-1} className={HEADING}>Buscando modelos…</h2>
          <PicksSkeleton />
        </div>
      ) : (
        <fieldset key={name} aria-labelledby={headingId} className={cn("space-y-2.5 pt-1", enter)} disabled={!hydrated}>
          <div className="mb-3">
            <h2 id={headingId} ref={heading} tabIndex={-1} className={HEADING}>{question.title}</h2>
            {question.hint ? <p className="mt-1 text-[15px] text-muted-foreground">{question.hint}</p> : null}
          </div>

          {name === "budget" ? (
            <>
              {fxRate ? (
                <div role="group" aria-label="Moneda" className="mb-1 inline-grid grid-cols-2 gap-0.5 rounded-lg bg-muted p-[3px]">
                  {(["USD", "ARS"] as const).map((c) => (
                    <button key={c} type="button" aria-pressed={currency === c} onClick={() => setCurrency(c)}
                      className={cn("min-h-9 rounded-md px-4 text-sm font-semibold transition-[color,background-color,box-shadow] duration-150 outline-none focus-visible:ring-2 focus-visible:ring-ring motion-reduce:transition-none",
                        currency === c ? "bg-background text-foreground shadow-[0_0_0_1px_var(--border)]" : "text-muted-foreground hover:text-foreground")}>
                      {c === "USD" ? "Dólares" : "Pesos"}
                    </button>
                  ))}
                </div>
              ) : null}
              {BUDGETS.map((b) => (
                <Choice key={b.id} selected={budget === b.id} onClick={choose(setBudget, b.id)} testId={`budget-${b.id}`}>
                  <span className="tabular-nums">{budgetLabel(b, currency, fxRate)}</span>
                </Choice>
              ))}
            </>
          ) : null}

          {name === "use" ? USES.map((u) => (
            <Choice key={u.id} selected={use === u.id} onClick={choose(setUse, u.id)}>{u.label}</Choice>
          )) : null}

          {name === "people" ? PEOPLE.map((p) => (
            <Choice key={p.id} selected={people === p.id} onClick={choose(setPeople, p.id)}>{p.label}</Choice>
          )) : null}

          {name === "gearbox" ? GEARBOXES.map((g) => (
            <Choice key={g.id} selected={gearbox === g.id} onClick={choose(setGearbox, g.id)}>{g.label}</Choice>
          )) : null}

          {name === "priorities" ? (
            <>
              {PRIORITIES.map((p) => {
                const on = priorities.includes(p.id);
                const full = !on && priorities.length >= MAX_PRIORITIES;
                return (
                  <Choice key={p.id} selected={on} dim={full} onClick={() => {
                    if (full) return;
                    setPriorities(on ? priorities.filter((x) => x !== p.id) : [...priorities, p.id]);
                  }}>
                    {p.label}
                  </Choice>
                );
              })}
              <div className="sticky bottom-0 z-10 -mx-4 bg-[linear-gradient(to_bottom,transparent,var(--background)_14px)] px-4 pt-4 pb-3 sm:static sm:mx-0 sm:bg-none sm:p-0 sm:pt-2">
                <Button
                  type="button"
                  className="h-13 w-full text-[16.5px] active:scale-[0.985] motion-reduce:active:scale-100 sm:h-12 sm:w-auto sm:px-6"
                  onClick={() => submit(priorities)}
                  disabled={pending}
                  data-testid="model-finder-submit"
                >
                  Ver modelos
                </Button>
              </div>
            </>
          ) : null}
        </fieldset>
      )}
      {result && !pending ? (
        <p role="alert" className="text-sm text-destructive motion-safe:animate-in motion-safe:fade-in-0">
          {result.status === "invalid" ? "Revisá las respuestas y probá de nuevo." : "No pudimos traer los modelos. Probá de nuevo en un rato."}
        </p>
      ) : null}
    </div>
  );
}
