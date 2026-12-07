import { money } from "@/lib/format";
import { type FeedAlert, feedAgo } from "@/lib/landing-hero";

const number = new Intl.NumberFormat("es-AR");

/** The alert email's own title for its questions (worker/intelligence/copy.py QUESTIONS_TITLE). */
const QUESTIONS_TITLE = "Preguntas para hacerle al vendedor";

/**
 * The fixed example, while no car of the last 24 h qualifies: the old step 3
 * box, now labelled as an example. Its two questions are the alert's own
 * templates for a car of that age (intelligence/copy.py QUESTION: vtv, crashes).
 */
const EXAMPLE = {
  name: "Ford Focus 2.0 Trend 2014",
  usd: 6949,
  questions: ["¿Tiene VTV vigente?", "¿Tuvo choques o reparaciones importantes?"],
};

/**
 * «Cómo funciona», step 3: one alert as it arrives (public.landing_feed's
 * `alert`): a car flagged in the last 24 h, its price against the median of
 * the cars it was compared with, where and when it was seen, and two of the
 * questions its alert carries. Nothing of the seller and nothing Pro-only.
 */
export function LandingAlert({ alert, now = new Date() }: { alert: FeedAlert | null | undefined; now?: Date }) {
  if (!alert) {
    return (
      <figure aria-label="Ejemplo de una alerta" className="max-w-md rounded-md bg-muted px-3.5 py-3 text-ui leading-snug" data-testid="home-alert-example">
        <figcaption className="mb-1.5">
          <span className="rounded-sm bg-background px-1.5 py-0.5 text-meta font-bold tracking-wide uppercase">Ejemplo</span>
        </figcaption>
        <span className="block text-meta text-muted-foreground">Nueva oportunidad</span>
        <span className="mark text-lg">{EXAMPLE.name}, {money(EXAMPLE.usd, "USD")}</span>
        <Questions items={EXAMPLE.questions} />
      </figure>
    );
  }
  const meta = [`${number.format(alert.km)} km`, alert.where, alert.source, feedAgo(alert.seenAt, now).replace(/ /g, "\u00a0")].filter(Boolean).join(" · ");
  return (
    <figure aria-label="Una alerta de las últimas 24 h" className="max-w-md rounded-md bg-muted px-3.5 py-3 text-ui leading-snug" data-testid="home-alert">
      <figcaption className="text-meta text-muted-foreground">Nueva oportunidad · de las últimas 24 h</figcaption>
      <p className="mt-1 text-lg font-bold text-balance"><span className="mark">{alert.name}</span></p>
      <p className="mt-1.5 flex flex-wrap items-baseline gap-x-2">
        <span className="type-figure text-xl leading-tight font-bold">{money(alert.usd, "USD")}</span>
        <span className="text-meta text-muted-foreground">mediana {money(alert.median, "USD")}</span>
      </p>
      <p className="mt-1 text-pretty">
        Pide <b>{money(alert.median - alert.usd, "USD")} menos</b> que la mediana de {number.format(alert.n)} parecidos.
      </p>
      <p className="mt-1 text-meta text-muted-foreground">{meta}</p>
      <Questions items={alert.questions} />
    </figure>
  );
}

function Questions({ items }: { items: readonly string[] }) {
  return (
    <div className="mt-3 border-t border-border pt-2.5">
      <p className="text-meta font-bold">{QUESTIONS_TITLE}</p>
      <ul className="mt-1 list-disc space-y-0.5 pl-4.5 text-ui text-muted-foreground">
        {items.map((q) => <li key={q}>{q}</li>)}
      </ul>
    </div>
  );
}
