import { AccountMenu, AcquirePlanButton, MobileNav, TopNav } from "@/components/app/app-nav";
import { Logo } from "@/components/logo";
import { canViewHealth } from "@/lib/health-auth";
import { isAdmin } from "@/lib/admin";
import { requireUser } from "@/lib/auth";
import { webConfig } from "@/lib/config";
import { myDealer } from "@/lib/dealer-server";
import { canAcquirePlan, type PlanLimits } from "@/lib/pro";
import { createClient } from "@/lib/supabase/server";

/** Agencias: «Mi agencia» only with the panel on and an agency of one's own (no call while the panel is off). */
async function hasDealer(): Promise<boolean> {
  const { dealerProgram } = await webConfig();
  if (!dealerProgram?.enabled) return false;
  return (await myDealer()) !== null;
}

export default async function AppLayout({ children }: LayoutProps<"/app">) {
  const user = await requireUser();
  const supabase = await createClient();
  const [admin, healthOwner, { data: rawAccess, error: accessError }, dealer] = await Promise.all([
    isAdmin(), canViewHealth(), supabase.rpc("my_plan_snapshot"), hasDealer(),
  ]);
  const access = accessError ? null : rawAccess as PlanLimits | null;
  const showAcquirePlan = canAcquirePlan(access);
  // As public.plan_feature: an admin has every feature.
  const market = admin || access?.limits?.market_radar === true;

  return (
    <>
      <div className="flex min-h-dvh flex-col bg-background">
        <header className="sticky top-0 z-30 border-b bg-background/95 backdrop-blur-sm">
          <div className="mx-auto flex h-[60px] w-full max-w-6xl items-center gap-[12px] px-[16px] sm:px-6 md:h-15 md:gap-7 lg:px-10">
            <Logo href="/app" className="shrink-0 whitespace-nowrap" />
            <TopNav admin={admin} healthOwner={healthOwner} dealer={dealer} market={market} canAcquirePlan={showAcquirePlan} />
            <div className="hidden h-full items-center md:flex"><AccountMenu email={user.email} dealer={dealer} market={market} /></div>
            {/* Below 360 px «Planes» gives way, so the icons never push the page sideways.
                The phone row is sized in px, so a large text setting can't push the account menu off the screen. */}
            <div className="ml-auto flex h-full items-center gap-[6px] md:hidden">
              <AcquirePlanButton canAcquirePlan={showAcquirePlan} className="h-[32px] px-[10px] text-[13px] max-[359px]:hidden" />
              <MobileNav healthOwner={healthOwner} />
              <AccountMenu email={user.email} dealer={dealer} market={market} />
            </div>
          </div>
        </header>
        <main className="mx-auto w-full max-w-6xl flex-1 px-4 pt-7 pb-16 sm:px-6 md:pt-10 lg:px-10">
          {children}
        </main>
      </div>
    </>
  );
}
