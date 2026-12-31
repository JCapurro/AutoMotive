import Link from "next/link";
import { Check } from "lucide-react";

import { PLAN_CARD, PlanFeatures } from "@/components/plan-card-parts";
import { PlanComparison } from "@/components/plan-comparison";
import { PassCard, PlanCarousel, type PassVariant } from "@/components/public-plans-client";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { PublicFounder, WebConfig } from "@/lib/config";
import { dealerLines, type PlanBlock, planBlock, planComparison, zonesForAllText } from "@/lib/plan-lines";
import { trialNoticeMode } from "@/lib/trial-reserve";
import { CUSTOM_PLAN, founderOfferTerms, inWords, type PassOffer, modelLessText, OFFER_DAYS, OFFER_TIER, paidAlertsUncapped, PASS_GUARANTEE, PLAN_COPY, PLAN_NAMES, planPrice, resultsText } from "@/lib/pro";
import { cn } from "@/lib/utils";

type PricingConfig = Pick<WebConfig, "proOffer" | "planLimits" | "automaticPayments" | "commercialPilot"> & Partial<Pick<WebConfig, "trialReserve" | "dealerProgram">>;
type PublicPlan = {
  id: string;
  name: string;
  price: string;
  /** Paid plans: the price's currency, shown small next to it. */
  currency?: string;
  /** A sticker next to the name (the founder price). */
  badge?: string;
  /** The regular price, struck through next to a founder price. */
  was?: string;
  period: string;
  pitch: string;
  block: PlanBlock;
  /** Pro's lines for agencies (dealer_program on). */
  dealer?: string[];
  terms: string;
  cta: string;
  href: string;
};

/**
 * Shared by the landing and the public Planes page: Prueba gratis, Particular
 * (7 or 30 days, one card) and Pro, with Custom below. Prices follow the
 * current offer and every limit comes from app_config.plan_limits, as the
 * backend applies it. `pass` picks the duration Particular opens on: 30 days
 * unless a link asks for another (/planes?plan=pass_7, the «Pase 7» ad).
 * `founder`: Pro's founder price for agencies, shown on the
 * Pro card at that price, its button going to /fundador/<code>.
 * Each card says what it adds to the one before (lib/plan-lines.ts), and the
 * table under them has every feature by plan. `compact` (the landing): the
 * cards, the table folded and what a search is, then a link to /planes for
 * Custom, the agencies' entry and the fine print.
 */
export function PublicPlans({ cfg, signedIn, pass = "pass_30", compact = false, founder = null }: { cfg: PricingConfig; signedIn: boolean; pass?: PassOffer; compact?: boolean; founder?: PublicFounder | null }) {
  // The trial needs only an email: signed out, it starts at the landing's form.
  const start = signedIn ? "/app/searches/new" : "/#crear-busqueda";
  const destination = (plan: string) => signedIn ? `/app/pro?plan=${plan}` : `/login?next=${encodeURIComponent(`/app/pro?plan=${plan}`)}`;
  const trial = cfg.planLimits.free;
  const passCaps = cfg.planLimits.pass;

  const trialPlan: PublicPlan = {
    id: "trial",
    name: "Prueba gratis",
    price: "Gratis",
    period: "por 3 días · sin tarjeta ni contraseña",
    pitch: "Probá cómo buscamos y comparamos autos antes de elegir un plan.",
    block: planBlock(cfg.planLimits, "free", resultsText(trial, cfg.trialReserve?.enabled ? cfg.trialReserve.backfillMax : null, trialNoticeMode(cfg.trialReserve))),
    terms: "Las 72 horas empiezan al activar tu búsqueda. Solo te pedimos tu email. Una prueba por email, sin cobro automático. Al terminar te podemos escribir con opciones para seguir; te das de baja con un clic.",
    cta: "Probar gratis",
    href: start,
  };
  const passes: PassVariant[] = (["pass_7", "pass_30"] as const).map((plan) => ({
    plan,
    days: OFFER_DAYS[plan],
    price: planPrice(cfg.proOffer[plan].amount),
    period: `${PLAN_COPY[plan].period} · pago único`,
    pitch: plan === "pass_30"
      ? `Seguí hasta ${inWords(passCaps.maxProfiles)} opciones a la vez y recibí avisos para encontrar tu próximo auto.`
      : "Para probar una semana con todo.",
    terms: plan === "pass_30" ? "Sin renovación automática. Si todavía no lo encontraste, extendés 30 días con un clic."
      : "Sin renovación automática. Si te sirve, seguís con 30 días cuando quieras.",
    cta: `Suscribirme ${OFFER_DAYS[plan]} días`,
    href: destination(plan),
  }));
  const proPlan: PublicPlan = {
    id: "pro_monthly",
    name: PLAN_COPY.pro_monthly.name,
    price: planPrice(founder ? founder.amount : cfg.proOffer.pro_monthly.amount),
    badge: founder ? "Precio founder" : undefined,
    was: founder ? planPrice(founder.regular ?? cfg.proOffer.pro_monthly.amount) : undefined,
    currency: "ARS",
    period: founder ? `${PLAN_COPY.pro_monthly.period} · precio promocional` : PLAN_COPY.pro_monthly.period,
    pitch: PLAN_COPY.pro_monthly.pitch,
    block: planBlock(cfg.planLimits, OFFER_TIER.pro_monthly),
    dealer: dealerLines(cfg.dealerProgram),
    terms: `${founder ? `${founderOfferTerms(founder)} Quedan ${founder.left} de ${founder.slots} lugares. ` : ""}${cfg.automaticPayments ? "Renovación mensual automática. Cancelás desde Ajustes y conservás el período pagado."
      : cfg.commercialPilot ? "Durante el piloto: períodos de 30 días con renovación manual. Si pagás con una suscripción de Mercado Pago, la cancelás ahí."
        : "Durante el piloto: períodos de 30 días con renovación manual."}`,
    cta: `Suscribirme ${PLAN_COPY.pro_monthly.name}`,
    href: founder ? founder.href : destination("pro_monthly"),
  };

  return (
    <>
      {zonesForAllText(cfg.planLimits) ? <p className="-mt-4 mb-6 text-base text-pretty">{zonesForAllText(cfg.planLimits)}</p> : null}
      <PlanCarousel labels={["Prueba", PLAN_NAMES.pass, PLAN_NAMES.pro]} start={1}>
        <PlanCard plan={trialPlan} />
        <PassCard name={PLAN_NAMES.pass} badge="Para tu próximo auto" variants={passes} block={planBlock(cfg.planLimits, "pass")} guarantee={PASS_GUARANTEE} initial={pass} />
        <PlanCard plan={proPlan} />
      </PlanCarousel>

      <PlanComparison groups={planComparison(cfg.planLimits, cfg.dealerProgram)} folded={compact} />

      {!compact && cfg.dealerProgram?.enabled ? <AgencyEntry pro={proPlan.href} panel={signedIn ? "/agencia" : `/login?next=${encodeURIComponent("/agencia")}`} channel={cfg.dealerProgram.channelEnabled} /> : null}

      {compact && cfg.dealerProgram?.enabled ? (
        <p className="mt-6 text-base font-semibold">
          <Link href="/planes#plan-agencias" className="underline underline-offset-4">¿Tenés agencia? Con {PLAN_NAMES.pro} mirás tu stock contra el mercado</Link>
        </p>
      ) : null}

      {compact ? null : (
        <section aria-labelledby="plan-custom" className="mt-5 grid gap-5 rounded-lg bg-muted p-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)_minmax(0,14rem)] lg:items-center">
          <div>
            <h3 id="plan-custom" className="text-lg font-bold">{CUSTOM_PLAN.name}</h3>
            <p className="mt-1"><span className="font-bold">{CUSTOM_PLAN.price}</span> <span className="text-ui text-muted-foreground">· {CUSTOM_PLAN.period}</span></p>
            <p className="mt-2 text-ui text-pretty text-muted-foreground">{CUSTOM_PLAN.pitch}</p>
          </div>
          <ul className="grid gap-2.5 text-ui sm:grid-cols-2">
            {CUSTOM_PLAN.features.map((item) => (
              <li key={item} className="flex items-start gap-2.5"><Check aria-hidden className="mt-0.5 size-4 shrink-0" /><span>{item}</span></li>
            ))}
          </ul>
          <div className="space-y-3">
            <p className="text-meta text-pretty text-muted-foreground">{CUSTOM_PLAN.terms}</p>
            <Button asChild variant="outline" className="h-auto min-h-10 w-full whitespace-normal py-2 text-center text-(length:--text-ui) leading-(--text-ui--line-height)">
              <a href={CUSTOM_PLAN.href} target="_blank" rel="noopener noreferrer">{CUSTOM_PLAN.cta}</a>
            </Button>
          </div>
        </section>
      )}

      {/* *:max-w-[68ch]: each paragraph keeps its own measure, in its own size. */}
      <div className="mt-8 max-w-3xl space-y-2 border-t pt-6 text-meta text-pretty text-muted-foreground *:max-w-[68ch]">
        <p className="text-base text-foreground">Una búsqueda es un modelo, con sus versiones, años, kilómetros, presupuesto y zona. Si querés seguir varios modelos, cada uno cuenta como una búsqueda.{modelLessText(cfg.planLimits) ? ` ${modelLessText(cfg.planLimits)}` : ""}</p>
        {compact ? (
          <p className="text-ui">
            <Link href="/planes" className="inline-flex min-h-11 items-center font-semibold text-foreground underline underline-offset-4">Ver condiciones y plan Custom</Link>
          </p>
        ) : (
          <>
            <p>Todos los planes incluyen comparación con autos similares, explicación del precio y señales para revisar antes de contactar al vendedor. {paidAlertsUncapped(cfg.planLimits) ? "En la prueba gratis, los" : "Los"} avisos que pasan el tope del día van al resumen. Las bajas de precio de tus favoritos se avisan de inmediato mientras el acceso siga vigente. La frecuencia de revisión depende de cada portal.</p>
            {/* Only Pro by Mercado Pago subscription renews by itself: automatic payments, or a pilot link. */}
            <p>{cfg.automaticPayments || cfg.commercialPilot
              ? "Los precios pueden actualizarse. Si tu plan se renueva solo, te avisamos por mail 30 días antes de un cambio de precio."
              : "Los precios pueden actualizarse. Ningún plan se renueva ni se cobra solo."}</p>
            <p>{cfg.automaticPayments
              ? "Pagás en Mercado Pago. Activamos el acceso cuando se aprueba el pago."
              : cfg.commercialPilot
                ? "Las altas y la confirmación de pagos se coordinan con la administración."
                : "Las altas pagas están en lista de espera."}</p>
          </>
        )}
      </div>
    </>
  );
}

/** What an agency gets with Pro, their plan: the stock against the market is part of it (Juan, 31/12), so the button goes to Pro and not to the panel. */
function AgencyEntry({ pro, panel, channel }: { pro: string; panel: string; channel: boolean }) {
  return (
    <section aria-labelledby="plan-agencias" className="mt-12 grid gap-5 border-t-2 border-foreground pt-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,14rem)] lg:items-center lg:gap-10">
      <div>
        <h3 id="plan-agencias" className="type-heading text-[1.4rem] leading-tight text-balance md:text-2xl">¿Tenés agencia? Con {PLAN_NAMES.pro} mirás tu stock contra el mercado</h3>
        <p className="mt-2 max-w-[68ch] text-base text-pretty text-muted-foreground">
          Subís la planilla que ya usás, en Excel o CSV. Por cada auto te mostramos si está arriba, abajo o en línea con lo que piden por otros parecidos,
          y cuánta gente lo busca.{channel ? " Y tus autos les llegan a esos compradores." : ""}
        </p>
      </div>
      <div className="space-y-2 text-center">
        <Button asChild variant="outline" className="h-auto min-h-10 w-full whitespace-normal py-2 text-center text-(length:--text-ui) leading-(--text-ui--line-height)">
          <Link href={pro}>Suscribirme {PLAN_NAMES.pro}</Link>
        </Button>
        <Link href={panel} className="inline-flex min-h-11 items-center text-ui underline underline-offset-4">Ya tengo {PLAN_NAMES.pro}: subir mi stock</Link>
      </div>
    </section>
  );
}

/** Prueba gratis and Pro: the same eight rows as Particular, the duration row empty. */
function PlanCard({ plan }: { plan: PublicPlan }) {
  return (
    <article aria-label={plan.name} className={cn(PLAN_CARD, plan.id === "trial" && "bg-muted/40")}>
      {plan.badge ? (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-lg font-bold">{plan.name}</h3>
          {/* Badge merges with the default cn, which reads text-meta as a colour (app/globals.css). */}
          <Badge className="text-(length:--text-meta)">{plan.badge}</Badge>
        </div>
      ) : <h3 className="text-lg font-bold">{plan.name}</h3>}
      <div aria-hidden />
      <p className="mt-4 text-3xl font-bold"><span data-plan-price>{plan.price}</span>
        {plan.was ? <span className="ml-2 text-ui font-medium text-muted-foreground line-through">{plan.was}</span> : null}
        {plan.currency ? <span className="ml-1.5 text-ui font-medium text-muted-foreground">{plan.currency}</span> : null}</p>
      <p className="mt-1 text-ui text-muted-foreground">{plan.period}</p>
      <p className="mt-4 text-base text-pretty text-muted-foreground">{plan.pitch}</p>
      <PlanFeatures {...plan.block} dealer={plan.dealer} />
      <p className="mt-5 text-meta text-pretty text-muted-foreground">{plan.terms}</p>
      <div className="mt-auto pt-6">
        <Button asChild variant="outline" className="h-auto min-h-10 w-full whitespace-normal py-2 text-center text-(length:--text-ui) leading-(--text-ui--line-height)">
          <Link href={plan.href}>{plan.cta}</Link>
        </Button>
      </div>
    </article>
  );
}
