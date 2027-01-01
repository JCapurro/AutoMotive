"use server";

import { refresh } from "next/cache";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { ASSISTED_MAX_CHARS, ASSISTED_MIN_CHARS, ASSISTED_WORKER_STALE_MS, AssistedOutput } from "@/lib/assisted";
import { requireUser } from "@/lib/auth";
import { webConfig } from "@/lib/config";
import type { Frequency } from "@/lib/copy";
import { track } from "@/lib/events";
import { thousands } from "@/lib/format";
import { cleanResultsViewed } from "@/lib/list-position";
import { marginAccess } from "@/lib/margin-data";
import { GUIDE_COOKIE, parseGuideCookie } from "@/lib/guide-origin";
import { FINDER_COOKIE, parseFinderCookie } from "@/lib/model-finder";
import { queuePixel } from "@/lib/meta-pixel-server";
import { type PlanLimits, freeResultQuota, locationCap, locationCapText } from "@/lib/pro";
import {
  MODEL_LESS_UNAVAILABLE,
  SearchInput,
  type SearchValues,
  isModelLess,
  matchingChanged,
  previousFiltersProps,
  modelBodyTypes,
  sellerForPlan,
  sortKeys,
  storedSellerTypes,
  toColumns,
  toFilters,
} from "@/lib/search-form";
import { loadSearchCollection } from "@/lib/search-collection-server";
import { cleanPreparationViewed } from "@/lib/search-preparation";
import { type RelaxSuggestion, applyRelax, bestSuggestions, relaxVariants } from "@/lib/search-relax";
import type { Filter } from "@/lib/result-filters";
import type { Sort } from "@/lib/sorts";
import { createAdminClient } from "@/lib/supabase/admin";
import { createClient } from "@/lib/supabase/server";
import type { Filters } from "@/lib/types";
import {
  type WidenTo,
  type ZoneNoticeAnswer,
  type ZoneNoticeData,
  type Zone,
  type ZonePlacement,
  KEEP_FAILED,
  WIDEN_FAILED,
  ZONE_CHANGED,
  isWidenTo,
  noticeGate,
  parseZone,
  sameZone,
  withoutPlace,
  zoneKind,
  zoneOf,
} from "@/lib/zone-notice";
import { reportXConversion } from "@/lib/x-capi";
import { allCount, dismissedZones, zoneNotice } from "@/lib/zone-notice-server";
import type { Json } from "@/types/database";

export type SaveResult = { error?: string; fields?: Record<string, string>; savedId?: number };
/**
 * A search created from the modo asistido (sección 8.4): the llm_jobs row it
 * came from, whether the user changed the proposal, and `stay` to get the new
 * id back instead of a redirect (several vehicles reviewed on one page).
 * `assisted_fallback`: the parse failed and the user filled the form by hand.
 * `assisted_auto`: a single, unambiguous proposal saved without the user
 * touching Guardar (lib/assisted-autosave.ts).
 */
export type SaveOrigin = {
  mode: "assisted" | "assisted_fallback" | "assisted_auto";
  jobId: number | null;
  edited: boolean;
  stay: boolean;
};
/** `unavailable`: the worker isn't running, so no job was queued. */
export type AssistedStart = { jobId?: number; error?: string; unavailable?: boolean };
export type Preview = { count: number; sample: PreviewListing[] };
export type PreviewListing = {
  id: number;
  title: string;
  make: string | null;
  model: string | null;
  trim: string | null;
  year: number | null;
  price: number | null;
  currency: string | null;
  mileage_km: number | null;
  location_text: string | null;
  body_type: string | null;
  /** Agencias: only on a visible agency car, for the «Agencia» chip (absent otherwise). */
  dealer_name?: string;
};

async function enabledSources(supabase: Awaited<ReturnType<typeof createClient>>): Promise<string[]> {
  const { data } = await supabase.from("sources").select("id").eq("enabled", true);
  return (data ?? []).map((s) => s.id);
}

function escapeLike(value: string): string {
  return value.replace(/[\\%_]/g, (c) => `\\${c}`);
}

/** The catalog's spelling of make and model, and its body types; null when the pair isn't in the catalog. */
async function canonical(supabase: Awaited<ReturnType<typeof createClient>>, v: SearchValues) {
  const { data } = await supabase
    .from("vehicle_catalog")
    .select("make, model, body_types")
    .ilike("make", escapeLike(v.make))
    .ilike("model", escapeLike(v.model))
    .is("trim", null)
    .limit(1)
    .maybeSingle();
  return data;
}

/**
 * What enforce_plan_features says about a model-less search (docs/CARROCERIA.md),
 * in the form's words; null for any other error.
 */
function modelLessError(message: string): SaveResult | null {
  if (message.includes("plan_feature_unavailable")) return { error: MODEL_LESS_UNAVAILABLE };
  if (message.includes("search_needs_model_or_body_type")) {
    return { error: "Elegí un modelo o al menos una carrocería.", fields: { model: "Elegí un modelo.", body_types: "Elegí al menos una carrocería." } };
  }
  if (message.includes("search_needs_max_price")) {
    const priceMax = "Poné un precio máximo para buscar por carrocería.";
    return { error: priceMax, fields: { price_max: priceMax } };
  }
  return null;
}

/**
 * Create or edit a search (§12). The worker then stores its backfill. A
 * creation the server refuses is recorded (search_save_failed): a user who
 * gave up after an error is otherwise invisible.
 */
export async function saveSearch(id: number | null, raw: SearchInput, origin?: SaveOrigin): Promise<SaveResult> {
  const result = await save(id, raw, origin);
  if (id == null && result.error) {
    const user = await requireUser();
    await track(await createClient(), user.id, "search_save_failed", {
      reason: result.error,
      fields: Object.keys(result.fields ?? {}),
      llm_job_id: origin?.jobId ?? null,
      mode: origin?.mode ?? "structured",
    });
  }
  return result;
}

async function save(id: number | null, raw: SearchInput, origin?: SaveOrigin): Promise<SaveResult> {
  const user = await requireUser();
  const parsed = SearchInput.safeParse(raw);
  if (!parsed.success) {
    const fields = Object.fromEntries(parsed.error.issues.map((i) => [String(i.path[0]), i.message]));
    return { error: "Revisá los campos marcados.", fields };
  }
  const supabase = await createClient();
  // No make and no model: a search by body type, for plans with model_less_search (the database checks it again).
  const modelLess = isModelLess(parsed.data);
  const [vehicle, { data: thresholdAlerts }, { data: modelLessSearch }, { data: access }, { data: sellerFilter }, before, margin] = await Promise.all([
    modelLess ? null : canonical(supabase, parsed.data),
    supabase.rpc("my_plan_feature", { p_feature: "threshold_alerts" }),
    modelLess ? supabase.rpc("my_plan_feature", { p_feature: "model_less_search" }) : { data: null },
    parsed.data.location && parsed.data.extra_locations.length ? supabase.rpc("my_plan_snapshot") : { data: null },
    supabase.rpc("my_plan_feature", { p_feature: "seller_filter" }),
    id == null ? null : supabase
      .from("search_profiles")
      .select("filters, preferences, origin_lat, origin_lon, radius_km")
      .eq("id", id)
      .maybeSingle()
      .then(({ data }) => data),
    marginAccess(supabase),
  ]);
  if (id != null && !before) return { error: "La búsqueda no existe." };
  // PRO-01: what was stored, for the strict seller filter a plan without it can keep but not set.
  const storedSeller = storedSellerTypes(before?.filters as Filters | undefined);
  // PRO-02: only with the margin (Pro, and a database with the column) the threshold in USD is written, at least the plan's minimum.
  const thresholdUsd = margin ? (parsed.data.opportunity_threshold_usd ?? null) : undefined;
  if (margin && thresholdUsd != null && thresholdUsd < margin.minThresholdUsd) {
    const message = `El mínimo es USD ${thousands(margin.minThresholdUsd)}.`;
    return { error: "Revisá los campos marcados.", fields: { opportunity_threshold_usd: message } };
  }
  // The place of its own plus the ones it adds, within the plan's cap (null: no cap).
  const cap = locationCap(access as PlanLimits | null);
  if (cap != null && parsed.data.location && parsed.data.extra_locations.length + 1 > cap) {
    return { error: `${locationCapText(cap)} Sacá alguna zona o elegí un plan con más.`, fields: { location: "Demasiadas zonas para tu plan." } };
  }
  if (modelLess && modelLessSearch !== true) return { error: MODEL_LESS_UNAVAILABLE };
  if (!modelLess && !vehicle) return { error: "Elegí una marca y un modelo de la lista.", fields: { model: "Modelo desconocido." } };
  // Within a model, only the body types the form offers for it (the catalog's, when it lists several).
  const offered = modelBodyTypes(vehicle?.body_types);
  const vehicleValues = vehicle
    ? { make: vehicle.make, model: vehicle.model, body_types: parsed.data.body_types.filter((code) => offered.includes(code)) }
    : {};
  // Only a plan with the threshold (Pro) keeps one; any other plan saves none.
  const values = { ...sellerForPlan(parsed.data, sellerFilter === true, storedSeller), ...vehicleValues,
    opportunity_threshold_pct: thresholdAlerts ? parsed.data.opportunity_threshold_pct : null,
    opportunity_threshold_usd: thresholdUsd };
  const sources = await enabledSources(supabase);
  const valid = values.sources.filter((s) => sources.includes(s));
  if (!valid.length) return { error: "Elegí al menos una fuente.", fields: { sources: "Elegí al menos una fuente." } };
  const columns = toColumns({ ...values, sources: valid }, sources);
  const row = {
    ...columns,
    filters: columns.filters as { [key: string]: Json },
    preferences: columns.preferences as { [key: string]: Json },
  };

  if (id == null) {
    const { data: profile } = await supabase.from("profiles").select("default_channels").single();
    // The same active search twice (two tabs, a resubmit) would alert twice: open the one that exists.
    const same = await sameActiveSearch(supabase, user.id, row);
    if (same != null) {
      if (origin?.stay) return { savedId: same };
      redirect(`/app/searches/${same}`);
    }
    const rawQuery = origin?.jobId != null ? await jobText(supabase, origin.jobId) : null;
    const { data, error } = await supabase
      .from("search_profiles")
      .insert({
        ...row,
        user_id: user.id,
        channels: profile?.default_channels ?? ["email"],
        raw_query: rawQuery,
      })
      .select("id")
      .single();
    if (error) {
      // Lost the race to an identical submit (search_profiles_active_unique_idx): same outcome as finding it above.
      const winner = isDuplicate(error) ? await sameActiveSearch(supabase, user.id, row) : null;
      if (winner != null) {
        if (origin?.stay) return { savedId: winner };
        redirect(`/app/searches/${winner}`);
      }
      if (error.message.includes("plan_access_expired")) return { error: "Tu acceso venció. Elegí Particular o Pro en Planes para volver a buscar." };
      if (error.message.includes("plan_limit_exceeded")) {
        return { error: "Llegaste al máximo de búsquedas de tu plan." };
      }
      return modelLessError(error.message) ?? { error: "No pudimos guardar la búsqueda. Probá de nuevo." };
    }
    if (thresholdUsd != null) {
      await track(supabase, user.id, "margin_threshold_set", { profile_id: data.id, threshold_usd: thresholdUsd, previous: null });
    }
    await track(supabase, user.id, "search_profile_created", {
      mode: origin?.mode ?? "structured",
      profile_id: data.id,
      by_body_type: modelLess,
      ...(origin ? { llm_job_id: origin.jobId, edited: origin.edited } : {}),
    });
    const sellerTypes = storedSellerTypes(columns.filters);
    if (sellerTypes.length) {
      await track(supabase, user.id, "seller_filter_set", { profile_id: data.id, seller_types: sellerTypes, mode: origin?.mode ?? "structured" });
    }
    // Several reviewed models report the request when the review ends (finishAssisted).
    if (!origin?.stay) {
      await recordSearchRequest(supabase, user.id, origin?.mode === "assisted" ? origin.jobId : null, origin?.mode ?? "structured", modelLess);
    }
    // The free trial's 72 hours start with the first active search (/app/pro).
    const { count } = await supabase.from("search_profiles").select("id", { count: "exact", head: true });
    if (count === 1) {
      await queuePixel("StartTrial", { content_name: "first_search" }, `trial:${user.id}`);
      await reportXConversion("firstSearch", `trial:${user.id}`);
    }
    await queuePixel("SearchCreated", { mode: origin?.mode ?? "structured" }, `search:${data.id}`);
    if (origin?.stay) return { savedId: data.id };
    redirect(`/app/searches/${data.id}`);
  }

  if (!before) return { error: "La búsqueda no existe." };
  const previousUsd = margin
    ? ((await supabase.from("search_profiles").select("opportunity_threshold_usd").eq("id", id).maybeSingle()).data?.opportunity_threshold_usd ?? null)
    : null;
  const rematch = matchingChanged(before, columns);
  const { error } = await supabase
    .from("search_profiles")
    .update({ ...row, ...(rematch ? { rematch_requested_at: new Date().toISOString() } : {}) })
    .eq("id", id);
  if (error && isDuplicate(error)) return { error: DUPLICATE_ACTIVE };
  if (error) return modelLessError(error.message) ?? { error: "No pudimos guardar los cambios. Probá de nuevo." };
  await track(supabase, user.id, "search_profile_updated", { profile_id: id, filters_changed: rematch, ...previousFiltersProps(before, columns) });
  const sellerTypes = storedSellerTypes(columns.filters);
  if (JSON.stringify(sellerTypes) !== JSON.stringify(storedSeller)) {
    await track(supabase, user.id, "seller_filter_set", { profile_id: id, seller_types: sellerTypes, mode: "edit" });
  }
  if (margin && thresholdUsd !== previousUsd) {
    await track(supabase, user.id, "margin_threshold_set", { profile_id: id, threshold_usd: thresholdUsd ?? null, previous: previousUsd });
  }
  redirect(`/app/searches/${id}`);
}

type Client = Awaited<ReturnType<typeof createClient>>;

const DUPLICATE_ACTIVE = "Ya tenés otra búsqueda activa igual a esta. Pausá una de las dos o cambiá algún filtro.";

/** The database refused a second identical active search (20261101120000_unique_active_search). */
function isDuplicate(error: { code?: string; message: string }): boolean {
  return error.code === "23505" && error.message.includes("search_profiles_active_unique_idx");
}

/** The user's active search with exactly these filters and place, if any. */
async function sameActiveSearch(
  supabase: Client, userId: string,
  row: { filters: unknown; origin_lat?: number | null; origin_lon?: number | null; radius_km?: number | null },
): Promise<number | null> {
  const { data } = await supabase.from("search_profiles").select("id, filters, origin_lat, origin_lon, radius_km")
    .eq("user_id", userId).eq("enabled", true);
  // Through sortKeys: the database returns jsonb keys in its own order (and nested ones too, as in extra_locations).
  const same = (data ?? []).find((p) => JSON.stringify(sortKeys(p.filters)) === JSON.stringify(sortKeys(row.filters))
    && p.origin_lat === (row.origin_lat ?? null) && p.origin_lon === (row.origin_lon ?? null) && p.radius_km === (row.radius_km ?? null));
  return same?.id ?? null;
}

/**
 * search_created, once per request: the plan, the models the request named
 * and the searches created from them. A structured form is one model.
 * by_body_type: the search, or a vehicle of the request, has no model (docs/CARROCERIA.md).
 */
async function recordSearchRequest(
  supabase: Client, userId: string, jobId: number | null, mode: string, byBodyType = false,
): Promise<void> {
  const { data: access } = await supabase.rpc("my_plan_snapshot");
  const plan = (access as { plan?: string } | null)?.plan ?? null;
  if (jobId == null) {
    await track(supabase, userId, "search_created", { plan, mode, models_detected: 1, searches_created: 1, by_body_type: byBodyType });
    await recordSearchOrigin(supabase, userId, plan, mode);
    return;
  }
  const job = String(jobId);
  const { data: recorded } = await supabase.from("events").select("id").eq("name", "search_created").eq("props->>llm_job_id", job).limit(1);
  if (recorded?.length) return;
  const [{ data: row }, { count }] = await Promise.all([
    supabase.from("llm_jobs").select("output").eq("id", jobId).maybeSingle(),
    supabase.from("events").select("id", { count: "exact", head: true }).eq("name", "search_profile_created").eq("props->>llm_job_id", job),
  ]);
  const output = AssistedOutput.safeParse(row?.output);
  await track(supabase, userId, "search_created", {
    plan, mode, llm_job_id: jobId,
    models_detected: output.success ? output.data.drafts.length : null,
    searches_created: count ?? 0,
    by_body_type: output.success
      ? output.data.drafts.some((d) => isModelLess(d.values) && d.values.body_types.length > 0)
      : null,
  });
  await recordSearchOrigin(supabase, userId, plan, mode);
}

/**
 * Where the search came from, if a page left its cookie in the last day, once:
 * «Buscar este» in /elegir is model_finder_search_created with the model it
 * suggested; «Crear mi búsqueda» in a guide, guide_search_created with the
 * guide (the same one log_guide_event counts for those slugs).
 */
async function recordSearchOrigin(supabase: Client, userId: string, plan: string | null, mode: string): Promise<void> {
  let pick: ReturnType<typeof parseFinderCookie> = null;
  let origin: ReturnType<typeof parseGuideCookie> = null;
  try {
    const store = await cookies();
    pick = parseFinderCookie(store.get(FINDER_COOKIE)?.value);
    if (pick) store.delete(FINDER_COOKIE);
    origin = parseGuideCookie(store.get(GUIDE_COOKIE)?.value);
    if (origin) store.delete(GUIDE_COOKIE);
  } catch {
    // Outside a request (or cookies unavailable): the search is saved, the event is lost.
    return;
  }
  if (pick) await track(supabase, userId, "model_finder_search_created", { plan, mode, make: pick.make, model: pick.model });
  if (!origin) return;
  const { data: guide } = await supabase.from("model_guides").select("id, make, model")
    .eq("slug_make", origin.slugMake).eq("slug_model", origin.slugModel)
    .order("generation_label", { nullsFirst: true }).order("id").limit(1).maybeSingle();
  if (guide) await track(supabase, userId, "guide_search_created", { plan, mode, guide_id: guide.id, make: guide.make, model: guide.model });
}

/** The review of an assisted request ended (models saved, discarded or none fit the plan). */
export async function finishAssisted(jobId: number): Promise<void> {
  const user = await requireUser();
  if (!Number.isSafeInteger(jobId) || jobId <= 0) return;
  await recordSearchRequest(await createClient(), user.id, jobId, "assisted");
}

/**
 * What the assisted request showed (sección 8.4, medición): the review screen
 * with its proposals, or the manual form after a failed read. Once per job and
 * screen, whatever the re-renders. preview_count: how many current listings
 * the single proposal matches (a review that shows "0" may explain a drop-off).
 */
export async function trackAssistedView(
  jobId: number | null,
  view:
    | { name: "assisted_review_shown"; drafts: number; resolved: number; values?: SearchInput; autosaved?: boolean }
    | { name: "assisted_fallback_shown"; reason: string },
): Promise<void> {
  const user = await requireUser();
  if (jobId != null && (!Number.isSafeInteger(jobId) || jobId <= 0)) return;
  const supabase = await createClient();
  if (jobId != null) {
    const { data: seen } = await supabase.from("events").select("id").eq("name", view.name)
      .eq("props->>llm_job_id", String(jobId)).limit(1);
    if (seen?.length) return;
  }
  if (view.name === "assisted_fallback_shown") {
    await track(supabase, user.id, view.name, { llm_job_id: jobId, reason: String(view.reason).slice(0, 40) });
    return;
  }
  const preview = view.values ? await previewSearch(view.values) : null;
  await track(supabase, user.id, view.name, {
    llm_job_id: jobId,
    drafts: view.drafts,
    resolved: view.resolved,
    autosaved: view.autosaved ?? false,
    ...(preview ? { preview_count: preview.count } : {}),
  });
}

/** What the user typed for an assisted job (RLS: only their own jobs). */
async function jobText(supabase: Awaited<ReturnType<typeof createClient>>, jobId: number): Promise<string | null> {
  const { data } = await supabase.from("llm_jobs").select("input").eq("id", jobId).maybeSingle();
  const text = (data?.input as { text?: unknown } | undefined)?.text;
  return typeof text === "string" ? text : null;
}

/**
 * Modo asistido (sección 8.4, paso 2): queue the text for the worker's LLM.
 * The page then waits for the job's output (Realtime, with polling).
 */
export async function startAssisted(text: string): Promise<AssistedStart> {
  const user = await requireUser();
  const clean = text.trim();
  if (clean.length < ASSISTED_MIN_CHARS) return { error: "Contanos qué auto buscás: modelo, años, presupuesto…" };
  if (clean.length > ASSISTED_MAX_CHARS) return { error: `Usá menos de ${ASSISTED_MAX_CHARS} caracteres.` };
  if (!(await workerAlive())) return { unavailable: true };
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("llm_jobs")
    .insert({ user_id: user.id, kind: "parse_search", input: { text: clean } })
    .select("id")
    .single();
  if (error) {
    if (error.message.includes("plan_access_expired")) return { error: "Tu acceso venció. Elegí un plan para volver a buscar." };
    if (error.message.includes("llm_rate_limited")) {
      return { error: "Hiciste muchas consultas seguidas. Probá en un rato o completá el formulario." };
    }
    return { error: "No pudimos enviar tu búsqueda. Probá de nuevo o completá el formulario." };
  }
  await track(supabase, user.id, "assisted_search_requested", { llm_job_id: data.id, chars: clean.length });
  return { jobId: data.id };
}

/**
 * Whether the worker beat recently (worker_heartbeat is server-only). If the
 * heartbeat can't be read, assume it's alive: the wait's deadline still covers it.
 */
async function workerAlive(): Promise<boolean> {
  const { data, error } = await createAdminClient().from("worker_heartbeat").select("beat_at").maybeSingle();
  if (error) return true;
  return data != null && Date.now() - new Date(data.beat_at).getTime() < ASSISTED_WORKER_STALE_MS;
}

/** "N publicaciones actuales coinciden": the hard filters over the last 30 days (preview_search). */
export async function previewSearch(raw: SearchInput): Promise<Preview | null> {
  await requireUser();
  const parsed = SearchInput.safeParse(raw);
  if (!parsed.success) return null;
  const supabase = await createClient();
  const v = parsed.data;
  // A model-less count only for plans that can save one (preview_search itself isn't gated).
  const [sources, { data: allowed }] = await Promise.all([
    enabledSources(supabase),
    isModelLess(v) ? supabase.rpc("my_plan_feature", { p_feature: "model_less_search" }) : { data: true },
  ]);
  if (allowed !== true) return null;
  const { data, error } = await supabase.rpc("preview_search", {
    p_filters: toFilters(v, sources) as Json,
    p_origin_lat: v.location?.lat,
    p_origin_lon: v.location?.lon,
    p_radius_km: v.location?.radius_km,
  });
  if (error || !data) return null;
  return data as unknown as Preview;
}

/**
 * search_preparation_viewed: a search's page was open while it was being
 * prepared (components/app/preparation-viewed-report.tsx). Only to the events
 * table, never to Pixel or GA. Never throws: an event must not break the page.
 */
export async function trackPreparationViewed(profileId: number, matching: number | null, shown: number): Promise<void> {
  const clean = cleanPreparationViewed(profileId, matching, shown);
  if (!clean) return;
  try {
    const user = await requireUser();
    const supabase = await createClient();
    const { data: own } = await supabase.from("search_profiles").select("id").eq("id", clean.profileId).eq("user_id", user.id).maybeSingle();
    if (!own) return;
    await track(supabase, user.id, "search_preparation_viewed", {
      search_profile_id: clean.profileId,
      ...(clean.matching != null ? { matching: clean.matching } : {}),
      shown: clean.shown,
    });
  } catch (error) {
    console.error("search preparation event not recorded:", error);
  }
}

export async function setSearchEnabled(id: number, enabled: boolean): Promise<SaveResult> {
  const user = await requireUser();
  const supabase = await createClient();
  const { error } = await supabase.from("search_profiles").update({ enabled }).eq("id", id);
  if (!error) {
    await track(supabase, user.id, enabled ? "search_profile_resumed" : "search_profile_paused", { profile_id: id });
  }
  if (error && isDuplicate(error)) return { error: DUPLICATE_ACTIVE };
  if (error?.message.includes("plan_access_expired")) return { error: "Tu acceso venció. Elegí un plan para reanudar." };
  if (error?.message.includes("plan_limit_exceeded")) return { error: "Llegaste al máximo de búsquedas activas. Pausá otra o elegí un plan con más capacidad." };
  const modelLess = error ? modelLessError(error.message) : null;
  if (modelLess) return { error: modelLess.error };
  if (error) return { error: "No pudimos cambiar el estado. Probá de nuevo." };
  refresh();
  return {};
}

export async function setSearchFrequency(id: number, frequency: Frequency): Promise<void> {
  const user = await requireUser();
  const supabase = await createClient();
  const { error } = await supabase.from("search_profiles").update({ notification_frequency: frequency }).eq("id", id);
  if (!error) {
    await track(supabase, user.id, "search_profile_updated", { profile_id: id, notification_frequency: frequency });
  }
  refresh();
}

/** Hides the "¿Por qué hay pocos resultados?" card (search_diagnoses, RLS: own row, dismissed_at only). */
export async function dismissDiagnosis(id: number): Promise<void> {
  await requireUser();
  const supabase = await createClient();
  await supabase.from("search_diagnoses").update({ dismissed_at: new Date().toISOString() }).eq("search_profile_id", id);
  refresh();
}

/**
 * Aviso de zona on the modo asistido's card (docs/AVISO_ZONA.md): asked
 * every few seconds after the autosave until the search is ready to count.
 * The results page works it out in its own render (zoneNotice). A read that
 * fails answers `pending`, so the card asks again; `none` ends its polling.
 */
export async function zoneNoticeFor(id: number): Promise<ZoneNoticeAnswer> {
  const user = await requireUser();
  if (!Number.isSafeInteger(id) || id <= 0) return { state: "none" };
  // Its switch (app_config.zone_notice): off, none before any other read, which ends the
  // card's polling; unread, pending, so the card asks again.
  const zoneSwitch = (await webConfig()).zoneNotice;
  if (zoneSwitch == null) return { state: "pending" };
  if (!zoneSwitch.enabled) return { state: "none" };
  const supabase = await createClient();
  const [{ data: profile, error: profileError }, { data: counts }, { data: access, error: limitsError }, dismissed] = await Promise.all([
    supabase.from("search_profiles").select("*").eq("id", id).maybeSingle(),
    supabase.rpc("search_result_counts", { p_profile_id: id }),
    supabase.rpc("my_plan_limits"),
    dismissedZones(supabase, id),
  ]);
  // Without the plan's limits the trial's quota and cap are unknown.
  if (profileError || limitsError) return { state: "pending" };
  if (!profile) return { state: "none" };
  const input = { profile, count: allCount(counts), access: (access ?? null) as PlanLimits | null, dismissed };
  // The sources' first reads (an admin read) only once nothing else rules the notice out.
  const quotaReached = freeResultQuota(input.access)?.reached ?? false;
  const gate = noticeGate({ profile, count: input.count, quotaReached, dismissed: dismissed ?? [], reading: dismissed == null });
  if (gate !== "count") return { state: gate };
  const { data: catalog } = await supabase.from("sources").select("id,name,enabled").order("priority");
  return zoneNotice(supabase, { ...input, sources: await loadSearchCollection(profile, user.id, catalog) });
}

/**
 * The notice's «Ampliá tu rango»: a wider radius around the same place, or
 * the whole country (no place, as the form saves «Todo el país»), for a
 * search with one zone of its own. The worker redoes the backfill
 * (rematch_requested_at). `shown`: what the notice said: its zone, which
 * the search must still have (the counts were for it), and the counts for
 * the event. The bot's card for the old zone goes too
 * (search_diagnoses.dismissed_at).
 */
export async function widenSearchZone(
  id: number, to: WidenTo, place: ZonePlacement, shown: { zone: Zone; count: number; options: number },
): Promise<SaveResult> {
  const user = await requireUser();
  const shownZone = parseZone(shown?.zone);
  if (!Number.isSafeInteger(id) || id <= 0 || !isWidenTo(to) || (place !== "card" && place !== "page") || !shownZone) {
    return { error: WIDEN_FAILED };
  }
  const supabase = await createClient();
  const { data: profile, error: readError } = await supabase.from("search_profiles")
    .select("enabled, filters, origin_lat, origin_lon, radius_km").eq("id", id).maybeSingle();
  if (readError) return { error: WIDEN_FAILED };
  if (!profile) return { error: "La búsqueda no existe." };
  if (!profile.enabled) return { error: "Reanudá la búsqueda para ampliar la zona." };
  const filters = (profile.filters ?? {}) as Filters;
  const zone = zoneOf(profile);
  // Edited since the notice (another tab or device): its counts aren't this search's.
  if (!zone || !sameZone(zone, shownZone) || filters.extra_locations?.length) return { error: ZONE_CHANGED };
  if (to !== "pais" && to <= zone[2]) return { error: WIDEN_FAILED };
  const now = new Date().toISOString();
  const change = to === "pais"
    ? { origin_lat: null, origin_lon: null, radius_km: null, filters: withoutPlace(filters) as { [key: string]: Json } }
    : { radius_km: to };
  const { data, error } = await supabase.from("search_profiles")
    .update({ ...change, rematch_requested_at: now }).eq("id", id).select("id");
  if (error && isDuplicate(error)) return { error: DUPLICATE_ACTIVE };
  if (error?.message.includes("plan_access_expired")) return { error: "Tu acceso venció. Elegí un plan para volver a buscar." };
  if (error || !data?.length) return { error: WIDEN_FAILED };
  await supabase.from("search_diagnoses").update({ dismissed_at: now }).eq("search_profile_id", id);
  await track(supabase, user.id, "search_zone_widened", {
    profile_id: id, place, zone_kind: zoneKind(filters.location_label), from_radius: zone[2], to,
    all_count: Number.isSafeInteger(shown?.count) ? shown.count : null,
    option_count: Number.isSafeInteger(shown?.options) ? shown.options : null,
  });
  // Admin metrics count edits by this name (search_profile_updated); via tells this one apart.
  await track(supabase, user.id, "search_profile_updated", { profile_id: id, filters_changed: true, via: "zone_notice" });
  if (place === "page") refresh();
  return {};
}

/**
 * «Dejar así»: the notice stays hidden for the zone it showed (events), and
 * so does the bot's card. A search whose zone changed since keeps both, and
 * the page shows it as it is now. A read or an event that fails says so: the
 * notice would come back.
 */
export async function dismissZoneNotice(id: number, place: ZonePlacement, shownZone: Zone): Promise<SaveResult> {
  const user = await requireUser();
  const shown = parseZone(shownZone);
  if (!Number.isSafeInteger(id) || id <= 0 || !shown) return { error: KEEP_FAILED };
  const supabase = await createClient();
  const { data: profile, error } = await supabase.from("search_profiles")
    .select("origin_lat, origin_lon, radius_km").eq("id", id).maybeSingle();
  if (error) return { error: KEEP_FAILED };
  const zone = profile ? zoneOf(profile) : null;
  if (zone && sameZone(zone, shown)) {
    const kept = await track(supabase, user.id, "zone_notice_dismissed", { profile_id: id, zone, place: place === "card" ? "card" : "page" });
    if (!kept) return { error: KEEP_FAILED };
    await supabase.from("search_diagnoses").update({ dismissed_at: new Date().toISOString() }).eq("search_profile_id", id);
  }
  if (place === "page") refresh();
  return {};
}

/** zone_notice_shown, once per search and zone whatever the placement and the re-renders. */
export async function trackZoneNoticeShown(place: ZonePlacement, notice: ZoneNoticeData): Promise<void> {
  const user = await requireUser();
  const id = notice?.profileId;
  const zone = parseZone(notice?.zone);
  if (!Number.isSafeInteger(id) || id <= 0 || !zone) return;
  const supabase = await createClient();
  const { data: seen } = await supabase.from("events").select("props")
    .eq("name", "zone_notice_shown").eq("props->>profile_id", String(id));
  if (seen?.some((row) => sameZone(parseZone((row.props as { zone?: unknown } | null)?.zone), zone))) return;
  await track(supabase, user.id, "zone_notice_shown", {
    profile_id: id,
    place: place === "card" ? "card" : "page",
    zone,
    zone_kind: notice.kind,
    cold: notice.cold === true,
    count_source: "all_count",
    all_count: notice.count,
    options: Array.isArray(notice.options)
      ? notice.options.map((o) => `${o.to}:${o.count}${o.capped ? "+" : ""}`)
      : [],
  });
}

export async function deleteSearch(id: number): Promise<void> {
  const user = await requireUser();
  const supabase = await createClient();
  const { error } = await supabase.from("search_profiles").delete().eq("id", id);
  if (!error) await track(supabase, user.id, "search_profile_deleted", { profile_id: id });
  redirect("/app");
}

/**
 * Zero results in the preview (lib/search-relax.ts): the search with one filter
 * loosened at a time, counted in parallel (at most MAX_RELAX_VARIANTS
 * preview_search calls); the best ones with some listing. Only searches with a model.
 */
export async function relaxSuggestions(raw: SearchInput): Promise<RelaxSuggestion[]> {
  await requireUser();
  const parsed = SearchInput.safeParse(raw);
  if (!parsed.success) return [];
  const variants = relaxVariants(parsed.data);
  if (!variants.length) return [];
  const supabase = await createClient();
  const sources = await enabledSources(supabase);
  const counted = await Promise.all(variants.map(async (variant) => {
    const v = applyRelax(parsed.data, variant.change);
    const { data, error } = await supabase.rpc("preview_search", {
      p_filters: toFilters(v, sources) as Json,
      p_origin_lat: v.location?.lat,
      p_origin_lon: v.location?.lon,
      p_radius_km: v.location?.radius_km,
    });
    const count = error ? 0 : Number((data as { count?: unknown } | null)?.count ?? 0);
    return { ...variant, count: Number.isFinite(count) ? count : 0 };
  }));
  return bestSuggestions(counted);
}

/**
 * Valor justo §6.3: what a results page showed (search_results_viewed), the
 * page's own listing ids in order. Only to the events table, never to Pixel or
 * GA; not user activity (v_validation_criteria, admin_users, /admin's days).
 */
export async function trackResultsViewed(
  profileId: number,
  sort: Sort,
  filter: Filter,
  page: number,
  listingIds: number[],
): Promise<void> {
  const clean = cleanResultsViewed(profileId, sort, filter, page, listingIds);
  if (!clean) return;
  const user = await requireUser();
  const supabase = await createClient();
  const { data: own } = await supabase.from("search_profiles").select("id").eq("id", clean.profileId).eq("user_id", user.id).maybeSingle();
  if (!own) return;
  await track(supabase, user.id, "search_results_viewed", {
    profile_id: clean.profileId,
    sort: clean.sort,
    filter: clean.filter,
    page: clean.page,
    listing_ids: clean.listingIds,
  });
}
