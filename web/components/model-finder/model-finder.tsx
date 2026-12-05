"use client";

import { useEffect, useRef, useState, useSyncExternalStore, useTransition } from "react";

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

function years(p: Pick): string {
  return p.yearFrom === p.yearTo ? String(p.yearFrom) : `${p.yearFrom} o ${p.yearTo}`;
}

/** A big answer: the thumb reaches it, the whole row is the target. */
function Choice({ selected, onClick, children, testId }: { selected?: boolean; onClick: () => void; children: React.ReactNode; testId?: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={selected}
      data-testid={testId}
      className={cn(
        "flex min-h-14 w-full items-center justify-between rounded-xl border-2 px-4 py-3 text-left text-[17px] font-semibold transition-colors",
        selected ? "border-foreground bg-foreground text-background" : "border-border bg-background hover:border-foreground/60",
      )}
    >
      {children}
    </button>
  );
}

export function ModelFinder({ fxRate }: { fxRate: number | null }) {
  const [step, setStep] = useState(0);
  const [currency, setCurrency] = useState<"USD" | "ARS">("USD");
  const [budget, setBudget] = useState<string | null>(null);
  const [use, setUse] = useState<Use | null>(null);
  const [people, setPeople] = useState<People | null>(null);
  const [gearbox, setGearbox] = useState<Gearbox | null>(null);
  const [priorities, setPriorities] = useState<Priority[]>([]);
  const [result, setResult] = useState<FinderAnswer | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [pending, start] = useTransition();
  const hydrated = useSyncExternalStore(noop, () => true, () => false);
  const started = useRef(false);
  const top = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    logFinderEvent("model_finder_started");
  }, []);

  // Each new question or the results come into view; the first one stays under the title.
  const shown = useRef<{ step: number; result: FinderAnswer | null }>({ step: 0, result: null });
  useEffect(() => {
    if (shown.current.step === step && shown.current.result === result) return;
    shown.current = { step, result };
    top.current?.scrollIntoView({ block: "start", behavior: "smooth" });
  }, [step, result]);

  const answered = (name: Step, value: string | string[]) => logFinderEvent("model_finder_answered", { step: name, value });

  const next = () => setStep((s) => Math.min(s + 1, STEPS.length - 1));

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
    setStep(0);
  }

  function searchThis(p: Pick, rank: number) {
    const key = `${p.make} ${p.model}`;
    setOpen((current) => (current === key ? null : key));
    if (open === key) return;
    rememberFinderPick(p.make, p.model);
    logFinderEvent("model_finder_search_clicked", { make: p.make, model: p.model, rank, year_from: p.yearFrom });
  }

  if (result?.status === "ok") {
    return (
      <div ref={top} className="scroll-mt-24 space-y-5" data-testid="model-finder-results">
        {result.picks.length ? (
          <>
            <h2 className="type-heading text-[1.6rem] leading-tight md:text-3xl">
              {result.picks.length === 1 ? "Este te alcanza" : `Estos ${result.picks.length} te alcanzan`}
            </h2>
            <ol className="space-y-3">
              {result.picks.map((p, i) => {
                const key = `${p.make} ${p.model}`;
                return (
                  <li key={key} className="rounded-2xl border-2 border-foreground/15 p-4" data-testid="model-finder-pick">
                    <p className="text-[19px] leading-snug font-bold">{key}</p>
                    <p className="mt-0.5 text-[15px] text-muted-foreground tabular-nums">
                      {years(p)} · piden unos USD {AR.format(p.priceUsd)}
                    </p>
                    <p className="mt-2 text-[15px] leading-snug">{p.reason}.</p>
                    <Button
                      type="button"
                      className="mt-3 h-12 w-full text-[16px] sm:w-auto sm:px-5"
                      variant={open === key ? "outline" : "default"}
                      onClick={() => searchThis(p, i + 1)}
                      data-testid="model-finder-search"
                    >
                      {open === key ? "Cerrar" : "Buscar este"}
                    </Button>
                    {open === key ? (
                      <div className="mt-1">
                        <LandingSearch initialText={p.prompt} />
                      </div>
                    ) : null}
                  </li>
                );
              })}
            </ol>
            {/*
              Plan gratis (1 búsqueda) con 3 modelos: el lugar para ofrecer el Pase
              («Seguí los 3 a la vez»). Lo decide Juan (diseño, «Decisiones de Juan» 2):
              no se construye en la versión 1.
            */}
            <p className="text-sm text-muted-foreground">
              Precios que se piden en los avisos de las últimas semanas. Cada búsqueda te avisa cuando aparece uno a buen precio.
            </p>
          </>
        ) : (
          <>
            <h2 className="type-heading text-[1.6rem] leading-tight md:text-3xl">Probá con otro presupuesto</h2>
            <p className="text-[16px]">Con más margen en el precio o «Me da igual» en la caja aparecen más modelos.</p>
          </>
        )}
        <Button type="button" variant="outline" className="h-12 w-full sm:w-auto sm:px-5" onClick={startOver}>
          Cambiar respuestas
        </Button>
      </div>
    );
  }

  const name = STEPS[step];
  const question = QUESTIONS[name];
  const choose = <T extends string>(set: (v: T) => void, value: T) => () => {
    set(value);
    answered(name, value);
    next();
  };

  return (
    <div ref={top} className="scroll-mt-24 space-y-5" data-testid="model-finder">
      <div className="flex items-center justify-between gap-3 text-sm text-muted-foreground">
        <span>Pregunta {step + 1} de {STEPS.length}</span>
        {step > 0 ? (
          <button type="button" className="min-h-11 px-1 font-medium underline underline-offset-4" onClick={() => setStep(step - 1)}>
            Volver
          </button>
        ) : null}
      </div>
      <div aria-hidden className="h-1.5 overflow-hidden rounded-full bg-muted">
        <div className="h-full rounded-full bg-foreground transition-[width]" style={{ width: `${((step + 1) / STEPS.length) * 100}%` }} />
      </div>
      <fieldset className="space-y-3" disabled={!hydrated || pending}>
        <legend className="type-heading mb-1 text-[1.6rem] leading-tight md:text-3xl">{question.title}</legend>
        {question.hint ? <p className="text-[15px] text-muted-foreground">{question.hint}</p> : null}

        {name === "budget" ? (
          <>
            {fxRate ? (
              <div role="group" aria-label="Moneda" className="inline-flex rounded-full bg-muted p-1 text-sm font-semibold">
                {(["USD", "ARS"] as const).map((c) => (
                  <button key={c} type="button" aria-pressed={currency === c} onClick={() => setCurrency(c)}
                    className={cn("min-h-9 rounded-full px-4", currency === c ? "bg-background shadow-sm" : "text-muted-foreground")}>
                    {c === "USD" ? "Dólares" : "Pesos"}
                  </button>
                ))}
              </div>
            ) : null}
            {BUDGETS.map((b) => (
              <Choice key={b.id} selected={budget === b.id} onClick={choose(setBudget, b.id)} testId={`budget-${b.id}`}>
                {budgetLabel(b, currency, fxRate)}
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
                <Choice key={p.id} selected={on} onClick={() => {
                  if (full) return;
                  setPriorities(on ? priorities.filter((x) => x !== p.id) : [...priorities, p.id]);
                }}>
                  <span className={full ? "opacity-50" : undefined}>{p.label}</span>
                  {on ? <span aria-hidden>✓</span> : null}
                </Choice>
              );
            })}
            <div className="sticky bottom-0 -mx-4 bg-[linear-gradient(to_bottom,transparent,var(--background)_10px)] px-4 pt-3 pb-3 sm:static sm:mx-0 sm:bg-none sm:p-0">
              <Button type="button" className="h-13 w-full text-[16.5px] sm:h-12 sm:w-auto sm:px-6" onClick={() => submit(priorities)} disabled={pending} data-testid="model-finder-submit">
                {pending ? "Buscando modelos…" : "Ver modelos"}
              </Button>
            </div>
          </>
        ) : null}
      </fieldset>
      {result ? (
        <p role="alert" className="text-sm text-destructive">
          {result.status === "invalid" ? "Revisá las respuestas y probá de nuevo." : "No pudimos traer los modelos. Probá de nuevo en un rato."}
        </p>
      ) : null}
    </div>
  );
}
