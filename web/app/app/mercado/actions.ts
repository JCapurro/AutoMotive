"use server";

import { requireUser } from "@/lib/auth";
import { track } from "@/lib/events";
import { createClient } from "@/lib/supabase/server";

const EVENTS = { viewed: "market_radar_viewed", filtered: "market_radar_filtered" } as const;

/** What was looked at in the market report: a make, a model and a zone (no make: the list of what people look for). */
export async function trackMarketRadar(
  event: keyof typeof EVENTS,
  at: { make: string | null; model: string | null; zone: string },
): Promise<void> {
  try {
    if (!Object.hasOwn(EVENTS, event)) return;
    const user = await requireUser();
    const short = (value: unknown) => (typeof value === "string" && value ? value.slice(0, 80) : null);
    await track(await createClient(), user.id, EVENTS[event], { make: short(at?.make), model: short(at?.model), zone: short(at?.zone) });
  } catch {
    // An event must never break the report.
  }
}
