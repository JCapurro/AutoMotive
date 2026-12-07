import { Sparkles } from "lucide-react";
import type { Metadata } from "next";
import { headers } from "next/headers";
import Link from "next/link";

import { AssistedSearch } from "@/components/app/assisted-search";
import { SearchForm } from "@/components/app/search-form";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import type { SearchLimit } from "@/lib/assisted";
import { isEmailOnly, requireUser } from "@/lib/auth";
import { webConfig } from "@/lib/config";
import { track } from "@/lib/events";
import { MODEL_FINDER_COPY, MODEL_FINDER_PATH } from "@/lib/model-finder";
import { type PlanLimits, freeResultQuota, locationCap, planPrice, searchCapacity } from "@/lib/pro";
import type { SearchValues } from "@/lib/search-form";
import { searchIntentPrompt, searchIntentReview } from "@/lib/search-intent";
import { approximateLocationFromHeaders } from "@/lib/search-location";
import { createClient } from "@/lib/supabase/server";

import { loadFormData } from "../form-data";

export const metadata: Metadata = { title: "Nueva búsqueda" };

export default async function NewSearchPage({ searchParams }: PageProps<"/app/searches/new">) {
  const user = await requireUser();
  const approximateLocation = approximateLocationFromHeaders(await headers());
  const params = await searchParams;
  const prompt = searchIntentPrompt(params.prompt);
  // From /elegir: the search is shown to confirm, not saved at once.
  const reviewFirst = searchIntentReview(params.revisar);
  const supabase = await createClient();
  const [{ catalog, sources, defaultFrequency, thresholdAlerts, marginThreshold, modelLessSearch, sellerFilter, lockedPro }, { data: snapshot }, cfg, emailOnly] = await Promise.all([
    loadFormData(supabase),
    // The plan and the trial's quota (my_plan_snapshot plus free_results_used).
    supabase.rpc("my_plan_limits"),
    webConfig(),
    isEmailOnly(),
  ]);
  // An email-only account comes from the landing with what it wants: here without it, the intent got lost on the way.
  if (emailOnly && !prompt) await recordMissingIntent(supabase, user.id);
  // One model is one search: a request with more models than the plan has room for asks which to activate.
  const access = (snapshot ?? null) as PlanLimits | null;
  const capacity = searchCapacity(access);
  const maxLocations = locationCap(access);
  // A trial that used its quota gets no new alerts: the forms don't promise them (docs/PRUEBA_HONESTA.md).
  const quota = freeResultQuota(access);
  const trialFull = quota?.reached ? quota.limit : null;
  const limit: SearchLimit | null = access && capacity != null ? {
    capacity,
    maxProfiles: access.limits.max_profiles ?? capacity,
    activeSearches: access.active_searches ?? 0,
    upsell: access.plan === "free"
      ? `Con Particular seguís hasta ${cfg.planLimits.pass.maxProfiles} modelos a la vez por ${planPrice(cfg.proOffer.pass_30.amount)}.`
      : null,
  } : null;

  const initial: SearchValues = {
    name: "",
    make: "",
    model: "",
    trim: "",
    trims: [],
    trim_strict: false,
    year_min: null,
    year_max: null,
    price_max: null,
    currency: "USD",
    km_max: null,
    transmission: "",
    fuel: "",
    body_types: [],
    colors: [],
    sources: sources.map((s) => s.id),
    location: null,
    extra_locations: [],
    km_target: null,
    price_target: null,
    seller_type: "",
    seller_strict: false,
    notification_frequency: defaultFrequency,
    notify_min_level: "good",
    opportunity_threshold_pct: null,
  };

  return (
    <div className="space-y-5">
      <div className="space-y-1">
        <h1 className="text-xl font-semibold tracking-tight">Nueva búsqueda</h1>
        <p className="text-sm text-muted-foreground">Decinos qué auto estás buscando. Ese Auto monitorea por vos.</p>
        {cfg.modelFinder?.enabled === true ? (
          <p className="text-sm">
            <Link href={MODEL_FINDER_PATH} className="font-medium underline underline-offset-3" data-testid="model-finder-entry">{MODEL_FINDER_COPY.entry}</Link>
          </p>
        ) : null}
      </div>
      {emailOnly && user.email ? <p className="rounded-lg bg-muted px-4 py-3 text-sm [overflow-wrap:anywhere]">
        Te vamos a avisar a <b>{user.email}</b>. Si no ves nuestros emails, buscalos en Spam o Promociones.
      </p> : null}
      <Tabs defaultValue="assisted">
        <TabsList>
          <TabsTrigger value="assisted">
            <Sparkles aria-hidden /> Asistido
          </TabsTrigger>
          <TabsTrigger value="structured">Estructurado</TabsTrigger>
        </TabsList>
        <TabsContent value="structured" className="pt-3">
          <SearchForm
            catalog={catalog}
            sources={sources}
            initial={initial}
            profileId={null}
            approximateLocation={approximateLocation}
            thresholdAlerts={thresholdAlerts}
            marginThreshold={marginThreshold}
            modelLessSearch={modelLessSearch}
            maxLocations={maxLocations}
            sellerFilter={sellerFilter}
            lockedPro={lockedPro}
            trialFull={trialFull}
            finderLink={cfg.modelFinder?.enabled === true}
          />
        </TabsContent>
        <TabsContent value="assisted" forceMount className="pt-3 data-[state=inactive]:hidden">
          <AssistedSearch
            catalog={catalog}
            sources={sources}
            base={initial}
            initialText={prompt}
            reviewFirst={reviewFirst}
            approximateLocation={approximateLocation}
            limit={limit}
            trialFull={trialFull}
            thresholdAlerts={thresholdAlerts}
            modelLessSearch={modelLessSearch}
            maxLocations={maxLocations}
            sellerFilter={sellerFilter}
            // The assisted forms have no threshold by margin, Pro's either.
            lockedPro={{ ...lockedPro, margin: false }}
          />
        </TabsContent>
      </Tabs>
    </div>
  );
}

/** search_intent_missing, once per account: an email-only sign-up without searches landed here without its prompt. */
async function recordMissingIntent(supabase: Awaited<ReturnType<typeof createClient>>, userId: string) {
  const [{ count: searches }, { count: recorded }] = await Promise.all([
    supabase.from("search_profiles").select("id", { count: "exact", head: true }),
    supabase.from("events").select("id", { count: "exact", head: true }).eq("name", "search_intent_missing"),
  ]);
  if (searches === 0 && recorded === 0) await track(supabase, userId, "search_intent_missing", {});
}
