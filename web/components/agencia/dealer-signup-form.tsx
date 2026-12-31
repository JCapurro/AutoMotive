import Link from "next/link";

import { DealerProfileForm } from "@/components/agencia/dealer-profile-form";

/** /agencia without an agency yet: what the panel gives, and the form. */
export function DealerSignupForm() {
  return (
    <section className="space-y-5" data-testid="dealer-signup">
      <div className="max-w-2xl space-y-2">
        <h1 className="type-heading text-[1.9rem] leading-tight">Tu stock, contra el mercado</h1>
        <p className="text-[15px] text-muted-foreground">
          Cargá tus autos, de a uno o con la planilla que ya usás. Con el plan Pro te mostramos cómo está de precio cada uno contra
          autos parecidos y cuánta gente lo busca. <Link href="/planes#plan-agencias" className="underline underline-offset-2">Ver el plan Pro</Link>
        </p>
      </div>
      <DealerProfileForm mode="create" />
    </section>
  );
}
