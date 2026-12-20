import "server-only";

import { cache } from "react";

import { type CostConfig, parseCostEstimator } from "@/lib/cost-estimator";
import { type DealerSellersConfig, parseDealerSellers } from "@/lib/dealer-buying";
import { type DealerProgram, parseDealerProgram } from "@/lib/dealer-program";
import { type InMomentSwitches, inMomentSwitches } from "@/lib/in-moment-offer";
import { type LandingHeroConfig, landingHeroConfig } from "@/lib/landing-hero";
import { type ModelFinderConfig, modelFinderConfig } from "@/lib/model-finder";
import { type PriceCheckConfig, priceCheckConfig } from "@/lib/price-check";
import { type PriceLookupConfig, priceLookupConfig } from "@/lib/price-lookup";
import { type PriceWhySwitches, priceWhySwitches } from "@/lib/price-why";
import { type FounderOffer, parseFounderOffer, type PlanLimitsConfig, planLimits, type ProOffer, proOffer } from "@/lib/pro";
import { type RiskConfig, riskConfig } from "@/lib/risk-checklist";
import { type SellIntentConfig, sellIntentConfig } from "@/lib/sell-intent";
import { createAdminClient } from "@/lib/supabase/admin";
import { paymentsEnabled } from "@/lib/mercadopago-server";
import { type TrialReserveConfig, trialReserveConfig } from "@/lib/trial-reserve";
import { type ZoneNoticeConfig, zoneNoticeConfig } from "@/lib/zone-notice";

/**
 * app_config is server-only (sección 4.4): read with the service role. Only
 * the few values the web shows are exposed, with the seed's defaults.
 */
export type WebConfig = {
  minComparables: number;
  /** public.comparables' pool (seed: ±1 año, ±25% km, últimos 30 días). */
  comparables: { yearTol: number; kmTolPct: number; maxAgeDays: number };
  watchlistStaleDays: number;
  proOffer: ProOffer;
  /** app_config.plan_limits: what each plan includes, as the database applies it. */
  planLimits: PlanLimitsConfig;
  commercialPilot: boolean;
  automaticPayments: boolean;
  /** app_config.email_only_signup: the free search's email-only accounts and their brakes. */
  emailOnlySignup: EmailOnlySignup;
  /** app_config.risk (PAR-02): the «Antes de señar» checklist switch and its official links (none until Juan loads them). */
  risk: RiskConfig;
  /** app_config.cost_estimator (PAR-01), parsed tolerantly: null without the row or its root as_of; an invalid block is null. */
  costEstimator: CostConfig | null;
  /** app_config.sell_intent (PAR-05, Prueba B): the question, and the agencies checkbox (off until Juan approves its Privacy line). */
  sellIntent: SellIntentConfig;
  /** app_config.zone_notice (docs/AVISO_ZONA.md): the zone notice's switch, off without the row; null when app_config couldn't be read (the notice waits, as with any failed read). */
  zoneNotice: ZoneNoticeConfig | null;
  /** app_config.trial_reserve (docs/PRUEBA_HONESTA.md): room in the trial for new listings, off without the row; null when app_config couldn't be read. */
  trialReserve: TrialReserveConfig | null;
  /** app_config.landing_hero: the home's new hero and the share of visitors who see it, off without the row; null when app_config couldn't be read (today's hero stays). */
  landingHero: LandingHeroConfig | null;
  /** app_config.dealer_program (docs/superpowers/specs/2026-11-18-agencias-design.md §1): the agencies' panel and channel, both off without the row or when app_config couldn't be read. */
  dealerProgram: DealerProgram;
  /** app_config.in_moment_offer (docs/superpowers/specs/2026-11-29-oferta-en-el-momento-design.md): the three pieces' switches, all off without the row or when app_config couldn't be read. */
  inMomentOffer: InMomentSwitches;
  /** app_config.price_why (docs/superpowers/specs/2026-11-27-por-que-a-este-precio-design.md): the block's switches, all off without the row or when app_config couldn't be read. */
  priceWhy: PriceWhySwitches;
  /** app_config.price_check (docs/PLAN_ESTA_BIEN_DE_PRECIO.md): the public page /precio and «Mandar por WhatsApp», off without the row or when app_config couldn't be read. */
  priceCheck: PriceCheckConfig;
  /** app_config.price_lookup (docs/PLAN_ESTA_BIEN_DE_PRECIO.md, fase 2): /precio takes a link or a car by hand, off without the row or when app_config couldn't be read. */
  priceLookup: PriceLookupConfig;
  /** app_config.model_finder (docs/superpowers/specs/2026-12-05-asistente-elegir-modelo-design.md): /elegir and its entrances, off without the row or when app_config couldn't be read. */
  modelFinder: ModelFinderConfig;
  /** app_config.dealer_program, fase 3: «Vendedores» (sellers_enabled, off without it) and the dealers' daily cap of requests. */
  dealerSellers: DealerSellersConfig;
};

export type EmailOnlySignup = {
  enabled: boolean;
  perIpHour: number;
  perDay: number;
  linksPerUserHour: number;
  linksPerIpHour: number;
  lookupsPerIpHour: number;
  /** Legacy config retained for compatibility; email navigation never starts sessions. */
  alertSessionsPerUserHour: number;
};

/** Missing or malformed values fall back to the migration's defaults; enabled only when explicitly true. */
export function emailOnlySignup(raw: unknown): EmailOnlySignup {
  const value = (raw ?? {}) as Record<string, unknown>;
  const count = (key: string, fallback: number) => {
    const n = Number(value[key] ?? fallback);
    return Number.isFinite(n) && n >= 0 ? Math.floor(n) : fallback;
  };
  return {
    enabled: value.enabled === true,
    perIpHour: count("per_ip_hour", 10),
    perDay: count("per_day", 100),
    linksPerUserHour: count("links_per_user_hour", 3),
    linksPerIpHour: count("links_per_ip_hour", 20),
    lookupsPerIpHour: count("lookups_per_ip_hour", 30),
    alertSessionsPerUserHour: count("alert_sessions_per_user_hour", 10),
  };
}

/**
 * Pro's founder price as the public plans show it: the offer plus the
 * /fundador/<code> link that buys it (Juan, 20/12: the plans' button goes
 * straight to the founder checkout, so the link is public while the offer is
 * shown). Null while the offer is closed (no code or no places) or full.
 */
export type PublicFounder = FounderOffer & { href: string };
export const publicFounderOffer = cache(async (): Promise<PublicFounder | null> => {
  const admin = createAdminClient();
  const { data } = await admin.from("app_config").select("value").eq("key", "agency_founders").maybeSingle();
  const code = (data?.value as { code?: unknown } | null | undefined)?.code;
  if (typeof code !== "string" || !code) return null;
  const offer = parseFounderOffer((await admin.rpc("founder_offer", { p_code: code })).data);
  return offer && offer.left > 0 ? { ...offer, href: `/fundador/${code}` } : null;
});

export const webConfig = cache(async (): Promise<WebConfig> => {
  const { data, error } = await createAdminClient()
    .from("app_config")
    .select("key, value")
    .in("key", ["comparables", "watchlist_stale_days", "pro_offer", "commercial_pilot", "plan_limits", "alerts_max_per_user_day", "email_only_signup", "risk", "cost_estimator", "sell_intent", "zone_notice", "trial_reserve", "landing_hero", "dealer_program", "in_moment_offer", "price_why", "price_check", "price_lookup", "model_finder"]);
  const values = Object.fromEntries((data ?? []).map((row) => [row.key, row.value]));
  const comparables = (values.comparables ?? {}) as { min_n?: number; year_tol?: number; km_tol_pct?: number; max_age_days?: number };
  return {
    minComparables: Number(comparables.min_n ?? 5),
    comparables: {
      yearTol: Number(comparables.year_tol ?? 1),
      kmTolPct: Number(comparables.km_tol_pct ?? 25),
      maxAgeDays: Number(comparables.max_age_days ?? 30),
    },
    watchlistStaleDays: Number(values.watchlist_stale_days ?? 30),
    proOffer: proOffer(values.pro_offer),
    planLimits: planLimits(values.plan_limits, Number(values.alerts_max_per_user_day ?? 10)),
    commercialPilot: (values.commercial_pilot as { enabled?: boolean } | undefined)?.enabled === true,
    automaticPayments: paymentsEnabled() && (values.commercial_pilot as { enabled?: boolean } | undefined)?.enabled === true,
    emailOnlySignup: emailOnlySignup(values.email_only_signup),
    risk: riskConfig(values.risk),
    costEstimator: parseCostEstimator(values.cost_estimator),
    sellIntent: sellIntentConfig(values.sell_intent),
    zoneNotice: error ? null : zoneNoticeConfig(values.zone_notice),
    trialReserve: error ? null : trialReserveConfig(values.trial_reserve),
    landingHero: error ? null : landingHeroConfig(values.landing_hero),
    dealerProgram: parseDealerProgram(error ? null : values.dealer_program),
    dealerSellers: parseDealerSellers(error ? null : values.dealer_program),
    inMomentOffer: inMomentSwitches(error ? null : values.in_moment_offer),
    priceWhy: priceWhySwitches(error ? null : values.price_why),
    priceCheck: priceCheckConfig(error ? null : values.price_check),
    priceLookup: priceLookupConfig(error ? null : values.price_lookup),
    modelFinder: modelFinderConfig(error ? null : values.model_finder),
  };
});
