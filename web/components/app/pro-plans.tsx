"use client";
import { CheckCircle2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";
import { toast } from "sonner";
import { joinWaitlist } from "@/app/app/pro/actions";
import { startPayment } from "@/app/app/pro/billing-actions";
import { Button } from "@/components/ui/button";
import { pixel } from "@/lib/meta-pixel";
import { analyticsEvent } from "@/lib/google-analytics";
import { CUSTOM_PLAN, OFFER_TIER, PASS_GUARANTEE, PLAN_COPY, type PlanLimitsConfig, planPrice, type Placement, type PlanChoice, type ProOffer, WAITLIST_PLANS, type WaitlistPlan } from "@/lib/pro";
import { planBlock } from "@/lib/plan-lines";
import { cn } from "@/lib/utils";
export function ProPlans({ offer, limits, current, placement, pilot = false, recommended, automatic = false, dealer = [] }: {
  offer: ProOffer; limits: PlanLimitsConfig; current: WaitlistPlan | null; placement: Placement | null; pilot?: boolean; recommended?: PlanChoice; automatic?: boolean;
  /** Pro's lines for agencies (lib/plan-lines.ts dealerLines). */
  dealer?: string[];
}) {
  const [plan, setPlan] = useState<PlanChoice>(recommended ?? current ?? "pass_30");
  const [joined, setJoined] = useState<WaitlistPlan | null>(current);
  const [pending, start] = useTransition();
  const router = useRouter();
  return (
    <form className="space-y-4" onSubmit={(e) => {
      e.preventDefault();
      if (plan === "custom") return;
      start(async () => {
        if (automatic) {
          const result = await startPayment(plan, true, offer.version, offer[plan].amount);
          // Free-search accounts only have an email: paying needs it confirmed and a password.
          if (result.needsAccount) router.push(`/app/cuenta?${new URLSearchParams({ next: `/app/pro?plan=${plan}` })}`);
          else if (result.error) toast.error(result.error);
          else if (result.url) {
            pixel("InitiateCheckout", { content_ids: [plan], value: offer[plan].amount, currency: offer[plan].currency });
            analyticsEvent("begin_checkout", { currency: offer[plan].currency, value: offer[plan].amount, items: [{ item_id: plan, item_name: PLAN_COPY[plan].name }] });
            window.location.assign(result.url);
          }
          return;
        }
        const res = await joinWaitlist(plan, placement);
        if (res.error) { toast.error(res.error); return; }
        setJoined(plan);
      });
    }}>
      <fieldset className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        <legend className="sr-only">Elegí un plan</legend>
        {WAITLIST_PLANS.map((p) => {
          const copy = PLAN_COPY[p];
          const block = planBlock(limits, OFFER_TIER[p]);
          return (
            <label key={p} className={cn("row-span-7 grid cursor-pointer grid-rows-subgrid gap-2 rounded-xl bg-card p-5 ring-1 ring-foreground/10 has-[:focus-visible]:ring-3 has-[:focus-visible]:ring-ring/50", plan === p && "ring-2 ring-primary")}>
              <span className="flex items-center justify-between gap-2">
                <span data-plan-name className="font-medium">{copy.name}</span>
                <input type="radio" name="plan" value={p} checked={plan === p} onChange={() => setPlan(p)} className="size-4 accent-primary" />
              </span>
              <span data-plan-price className="text-2xl font-semibold tracking-tight">{planPrice(offer[p].amount)}</span>
              <span className="text-sm text-muted-foreground">{copy.period} · pesos argentinos</span>
              <span className="text-sm text-muted-foreground">{copy.pitch}</span>
              <span className="grid content-start gap-1.5 text-sm font-medium">
                <span className="font-semibold">{block.lead}</span>
                {block.items.map((feature, i) => <span key={feature}>{i === 0 ? `${feature} · una cuenta` : feature}</span>)}
                {p === "pro_monthly" && dealer.length ? <>
                  <span className="mt-2 font-semibold">Si tenés agencia:</span>
                  {dealer.map((line) => <span key={line}>{line}</span>)}
                </> : null}
              </span>
              <span className="text-sm text-muted-foreground">
                {p === "pro_monthly" ? automatic ? "Renovación mensual automática. Podés cancelar desde Ajustes." : "En este piloto: períodos de 30 días con renovación manual. Si pagás con una suscripción de Mercado Pago, la cancelás ahí." : `Sin renovación automática. ${PASS_GUARANTEE}`}
              </span>
              <span className="inline-flex items-center gap-1 text-xs font-medium text-ok">
                {joined === p ? <><CheckCircle2 className="size-3.5" aria-hidden /> {pilot ? "Solicitud registrada" : "Estás en la lista"}</> : null}
              </span>
            </label>
          );
        })}
        <label className={cn("row-span-7 grid cursor-pointer grid-rows-subgrid gap-2 rounded-xl bg-card p-5 ring-1 ring-foreground/10 has-[:focus-visible]:ring-3 has-[:focus-visible]:ring-ring/50", plan === "custom" && "ring-2 ring-primary")}>
          <span className="flex items-center justify-between gap-2">
            <span data-plan-name className="font-medium">{CUSTOM_PLAN.name}</span>
            <input type="radio" name="plan" value="custom" checked={plan === "custom"} onChange={() => setPlan("custom")} className="size-4 accent-primary" />
          </span>
          <span data-plan-price className="text-2xl font-semibold tracking-tight">{CUSTOM_PLAN.price}</span>
          <span className="text-sm text-muted-foreground">{CUSTOM_PLAN.period}</span>
          <span className="text-sm text-muted-foreground">{CUSTOM_PLAN.pitch}</span>
          <span className="grid content-start gap-1 text-sm font-medium">
            {CUSTOM_PLAN.features.map((feature) => <span key={feature}>{feature}</span>)}
          </span>
          <span className="text-sm text-muted-foreground">{CUSTOM_PLAN.terms}</span>
          <span />
        </label>
      </fieldset>
      {joined && !automatic && plan !== "custom" ? <p role="status" data-testid="waitlist-joined" className="rounded-xl bg-ok/10 p-4 text-sm text-foreground ring-1 ring-ok/25">
        {pilot ? <>Registramos tu solicitud de <strong>{PLAN_COPY[joined].name}</strong>. La administración coordina el pago y activa el período después de verificarlo. Esta solicitud no genera un cobro.</>
          : <>Estás en la lista de espera de <strong>{PLAN_COPY[joined].name}</strong>. Te avisamos cuando abramos las altas; no se genera ningún cobro.</>}
      </p> : null}
      {plan === "custom" ? <Button asChild size="lg" className="h-11 w-full px-5 text-base sm:w-auto">
        <a href={CUSTOM_PLAN.href} target="_blank" rel="noopener noreferrer">{CUSTOM_PLAN.cta}</a>
      </Button> : <Button type="submit" size="lg" className="h-11 w-full px-5 text-base sm:w-auto" disabled={pending || (!automatic && joined === plan)}>
        {automatic ? "Continuar en Mercado Pago" : joined && joined !== plan ? "Cambiar mi solicitud" : pilot ? `Solicitar ${PLAN_COPY[plan].name}` : "Sumarme a la lista de espera"}
      </Button>}
      {automatic && plan !== "custom" ? <p className="text-sm text-muted-foreground">
        Al contratar este plan aceptás los <a href="/terminos" target="_blank" rel="noreferrer" className="underline underline-offset-4">Términos y condiciones</a>.
      </p> : null}
    </form>
  );
}
