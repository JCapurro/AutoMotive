import type { SupabaseClient } from "@supabase/supabase-js";

import type { Database, Json } from "@/types/database";

/** The most a search_preparation_viewed count takes (as trackTrialOffer's counts). */
const MAX_COUNT = 100_000;

/**
 * What a first preparation can say before the worker's first pass ends: how
 * many published listings pass the search's hard filters now (preview_search,
 * the count the search form shows). Null when it fails or finds none: the
 * panel then keeps its text without a number.
 */
export async function preparationCount(
  supabase: SupabaseClient<Database>,
  profile: { filters: unknown; origin_lat: number | null; origin_lon: number | null; radius_km: number | null },
): Promise<number | null> {
  try {
    const zoned = profile.origin_lat != null && profile.origin_lon != null && profile.radius_km != null && profile.radius_km > 0;
    const { data, error } = await supabase.rpc("preview_search", {
      p_filters: (profile.filters ?? {}) as Json,
      p_origin_lat: zoned ? profile.origin_lat! : undefined,
      p_origin_lon: zoned ? profile.origin_lon! : undefined,
      p_radius_km: zoned ? profile.radius_km! : undefined,
    });
    const count = Number((data as { count?: unknown } | null)?.count);
    return error || !Number.isInteger(count) || count <= 0 ? null : count;
  } catch {
    return null;
  }
}

/** trackPreparationViewed's check: null when any part is invalid, the event isn't recorded. */
export function cleanPreparationViewed(
  profileId: unknown,
  matching: unknown,
  shown: unknown,
): { profileId: number; matching: number | null; shown: number } | null {
  const count = (n: unknown): n is number => typeof n === "number" && Number.isInteger(n) && n >= 0 && n <= MAX_COUNT;
  if (typeof profileId !== "number" || !Number.isInteger(profileId) || profileId <= 0) return null;
  if (!count(shown) || (matching !== null && !count(matching))) return null;
  return { profileId, matching, shown };
}
