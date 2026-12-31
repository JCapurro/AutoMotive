import { Check } from "lucide-react";
import type { Metadata } from "next";

import { PlansViewedReport } from "@/components/app/plans-viewed-report";
import { ProPlans } from "@/components/app/pro-plans";
import { BillingStatus } from "@/components/app/billing-status";
import { FounderOfferCard } from "@/components/app/founder-offer";
import { requireUser } from "@/lib/auth";
import { webConfig } from "@/lib/config";
import { dealerLines, zonesForAllText } from "@/lib/plan-lines";
import { accessDate, alertCapsText, extendsPass, isPlacement, isWaitlistPlan, parseFounderOffer, type PlanLimits, PRO_BENEFITS } from "@/lib/pro";
import { createAdminClient } from "@/lib/supabase/admin";
import { createClient } from "@/lib/supabase/server";

export const metadata: Metadata = { title: "Planes" };

export default async function ProPage({ searchParams }: PageProps<"/app/pro">) {
  await requireUser();
  const { from, plan, fundador } = await searchParams;
  const founderCode = typeof fundador === "string" && /^[a-f0-9]{8,32}$/.test(fundador) ? fundador : null;
  const supabase = await createClient();
  const [{ data: waitlist }, cfg, { data: checkouts }, { data: snapshot }] = await Promise.all([
    supabase.from("pro_waitlist").select("plan").maybeSingle(),
    webConfig(),
    supabase.from("billing_checkouts").select("id,offer,amount,status,init_point,next_payment_at,sync_error,created_at,founder_number,founder_price_until").order("created_at", { ascending: false }).limit(3),
    supabase.rpc("my_plan_snapshot"),
  ]);
  // The code is the secret: only the service role can check it.
  const founder = founderCode ? parseFounderOffer((await createAdminClient().rpc("founder_offer", { p_code: founderCode })).data) : null;
  const access = (snapshot ?? null) as PlanLimits | null;
  const extending = extendsPass(access);

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <PlansViewedReport plan={isWaitlistPlan(plan) ? plan : null} />
      <header className="space-y-2">
        <p className="text-sm font-medium text-warn">Planes de Ese Auto</p>
        <h1 className="text-2xl font-semibold tracking-tight">Elegí cuánto querés buscar</h1>
        <p className="text-muted-foreground">
          Particular acompaña la compra de tu próximo auto. Pro es para agencias y revendedores que necesitan llegar primero.
          Custom se adapta a tus necesidades, con alcance y precio a convenir.
          {zonesForAllText(cfg.planLimits) ? ` ${zonesForAllText(cfg.planLimits)}` : ""}
          {cfg.automaticPayments ? " Particular y Pro se pagan en Mercado Pago; activamos tu acceso al confirmar el pago." : cfg.commercialPilot ? " Coordinamos el pago y verificamos cada alta durante este piloto." : " Particular y Pro todavía están en lista de espera."}
        </p>
      </header>
      {extending && access?.expires_at ? <p role="status" className="rounded-xl bg-ok/10 p-4 text-sm text-foreground ring-1 ring-ok/25">
        Tenés Particular hasta el {accessDate(access.expires_at)}. Si lo extendés, los 30 días se suman a tu vencimiento.
      </p> : null}

      {founderCode && founder ? <FounderOfferCard code={founderCode} founder={founder} version={cfg.proOffer.version} automatic={cfg.automaticPayments} /> : null}
      {founderCode && !founder ? <p role="status" className="rounded-xl bg-muted p-4 text-sm">Este link de precio fundador ya no está vigente. Podés contratar Pro al precio normal.</p> : null}

      <ul className="grid gap-2 sm:grid-cols-2">
        {PRO_BENEFITS.map((b) => (
          <li key={b} className="flex items-center gap-2 text-sm">
            <Check className="size-4 shrink-0 text-ok" aria-hidden />
            {b}
          </li>
        ))}
      </ul>

      <ProPlans
        offer={cfg.proOffer}
        limits={cfg.planLimits}
        current={isWaitlistPlan(waitlist?.plan) ? waitlist.plan : null}
        recommended={isWaitlistPlan(plan) || plan === "custom" ? plan : extending ? "pass_30" : undefined}
        placement={isPlacement(from) ? from : "plans"}
        pilot={cfg.commercialPilot}
        automatic={cfg.automaticPayments}
        dealer={dealerLines(cfg.dealerProgram)}
      />
      {(checkouts ?? []).map((checkout) => <BillingStatus key={checkout.id} checkout={checkout} />)}
      <p className="text-sm text-muted-foreground">Cada modelo guardado, o cada búsqueda por carrocería sin modelo, cuenta como una búsqueda; pausar libera capacidad.
        {" "}{alertCapsText(cfg.planLimits)}{" "}
        En Custom, las condiciones se definen en la propuesta.
        Las bajas de precio de favoritos pueden avisarse de inmediato mientras tu acceso siga vigente.
        La detección depende de la disponibilidad de cada fuente.</p>
    </div>
  );
}
