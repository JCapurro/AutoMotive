"use server";

import { webConfig } from "@/lib/config";
import { claimThrottle, clientIpKey } from "@/lib/email-only";
import { priceCheckPrompt, publicPriceGap } from "@/lib/price-check";
import { type LookupProblem, type ManualCar, type ManualField, parseManualCar, parsePastedLink } from "@/lib/price-lookup";
import { findListing, listingHref, logLookupCar, logLookupEvent, mayLookUp, priceLookupOn } from "@/lib/price-lookup-server";
import { createAdminClient } from "@/lib/supabase/admin";
import type { PriceRef } from "@/lib/types";

export type LinkAnswer =
  | { status: "found"; href: string }
  | { status: "pending"; requestId: string }
  | { status: "problem"; problem: LookupProblem };

const problem = (p: LookupProblem): LinkAnswer => ({ status: "problem", problem: p });

/** A pasted link: its page when we have the ad, else a read queued for the worker (Mercado Libre only). */
export async function lookupLink(text: string): Promise<LinkAnswer> {
  if (!(await priceLookupOn())) return problem("paused");
  const link = parsePastedLink(String(text));
  if (link.kind !== "mercadolibre" && link.kind !== "source") return problem(link.kind);
  if (!(await mayLookUp())) return problem("limit");
  const answer = await resolveLink(link);
  await logLookupEvent("price_lookup_submitted", {
    how: "link",
    site: link.kind === "mercadolibre" ? "mercadolibre" : link.facebook ? "facebook" : (link.sources[0] ?? null),
    result: answer.status === "problem" ? answer.problem : answer.status,
  });
  return answer;
}

async function resolveLink(link: Extract<ReturnType<typeof parsePastedLink>, { kind: "mercadolibre" | "source" }>): Promise<LinkAnswer> {
  const id = await findListing(link);
  if (id != null) {
    const href = await listingHref(id);
    if (href) return { status: "found", href };
  }
  if (link.kind === "source") return problem(link.facebook ? "facebook" : "other");
  const { data, error } = await createAdminClient().rpc("price_lookup_request", {
    p_external_id: link.externalId, p_url: link.url,
  });
  if (error) console.error("price_lookup_request:", error.message);
  // Off, or past the day's cap of reads: the same «Probá en un rato».
  return data ? { status: "pending", requestId: data } : problem("paused");
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

/** What became of a queued read. */
export async function pollLookup(requestId: string): Promise<LinkAnswer> {
  if (!(await priceLookupOn()) || !UUID.test(String(requestId))) return problem("paused");
  const { data } = await createAdminClient()
    .from("price_lookup_requests")
    .select("status, listing_id")
    .eq("id", requestId)
    .maybeSingle();
  if (!data) return problem("paused");
  if (data.status === "queued" || data.status === "running") return { status: "pending", requestId };
  if (data.status === "done" && data.listing_id != null) {
    const href = await listingHref(data.listing_id);
    if (href) return { status: "found", href };
  }
  return problem(data.status === "gone" || data.status === "not_car" ? data.status : "paused");
}

export type ManualAnswer =
  | { status: "invalid"; field: ManualField }
  | { status: "problem"; problem: "limit" | "paused" }
  | {
      status: "compared";
      car: ManualCar;
      priceUsd: number | null;
      comparables: PriceRef | null;
      /** Past price_check.max_gap_pct: not stated in public. */
      unreliable: boolean;
      prompt: string;
    };

/** The catalog's spelling of a make and model typed in any case; else as typed. */
async function canonical(make: string, model: string): Promise<{ make: string; model: string }> {
  const like = (s: string) => s.replace(/[\\%_]/g, "\\$&");
  const { data } = await createAdminClient()
    .from("vehicle_catalog")
    .select("make, model")
    .is("trim", null)
    .ilike("make", like(make))
    .ilike("model", like(model))
    .limit(1);
  return data?.[0] ?? { make, model };
}

/** A car typed by hand, against the same comparables as a listing's page. */
export async function checkManual(input: Record<ManualField | "currency", string>): Promise<ManualAnswer> {
  if (!(await priceLookupOn())) return { status: "problem", problem: "paused" };
  const parsed = parseManualCar({
    make: String(input.make ?? ""), model: String(input.model ?? ""), year: String(input.year ?? ""),
    km: String(input.km ?? ""), price: String(input.price ?? ""), currency: String(input.currency ?? ""),
  });
  if ("field" in parsed) return { status: "invalid", field: parsed.field };
  if (!(await mayLookUp())) return { status: "problem", problem: "limit" };
  const car = { ...parsed.car, ...(await canonical(parsed.car.make, parsed.car.model)) };
  const { data, error } = await createAdminClient().rpc("price_check_car", {
    p_make: car.make, p_model: car.model, p_year: car.year, p_km: car.km, p_price: car.price, p_currency: car.currency,
  });
  if (error) {
    console.error("price_check_car:", error.message);
    return { status: "problem", problem: "paused" };
  }
  const read = data as { price_usd: number | null; comparables: PriceRef | null };
  const cfg = await webConfig();
  const enough = (read.comparables?.n ?? 0) >= cfg.minComparables;
  const unreliable = publicPriceGap(
    { price_usd: read.price_usd, price_partial: false, description_facts: null },
    read.comparables, cfg.minComparables, cfg.priceCheck.maxGapPct,
  ).unreliable;
  await logLookupEvent("price_lookup_submitted", { how: "manual", result: enough ? "compared" : "few" });
  await logLookupCar({ how: "manual", ...car, price_usd: read.price_usd, enough });
  if (!enough) {
    await logLookupEvent("price_check_no_reference", { how: "manual", make: car.make, model: car.model, year: car.year });
  }
  const prompt = priceCheckPrompt(
    { make: car.make, model: car.model, year: car.year, price_usd: read.price_usd },
    { yearTol: cfg.comparables.yearTol, partial: unreliable },
  );
  return { status: "compared", car, priceUsd: read.price_usd, comparables: read.comparables, unreliable, prompt: prompt ?? "" };
}

const PAGE_EVENTS = ["price_lookup_viewed", "price_lookup_cta_started"] as const;

/** /precio's own events (the listing pages have log_price_check_event). Capped per IP and minute. */
export async function logLookupPageEvent(name: (typeof PAGE_EVENTS)[number]): Promise<void> {
  if (!PAGE_EVENTS.includes(name) || !(await priceLookupOn())) return;
  try {
    if (!(await claimThrottle("price_lookup_event", await clientIpKey(), 10, 60))) return;
  } catch {
    return;
  }
  await logLookupEvent(name, {});
}
