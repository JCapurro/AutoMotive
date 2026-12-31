import "server-only";

import { unstable_cache } from "next/cache";

import { createAdminClient } from "@/lib/supabase/admin";

/** Under this the count is not shown: a portal that is down says nothing about what we cover. */
export const MIN_COVERAGE = 300;

/**
 * Listings added in the last 24 h, for the home's «No todo precio bajo es una
 * oportunidad». Shared by every visit for an hour; «directo» (the dealers' own
 * stock) is not a portal. A failed read throws inside the cache, so it is
 * never kept.
 */
const cachedCount = unstable_cache(
  async (): Promise<number> => {
    const { count, error } = await createAdminClient()
      .from("listings").select("id", { count: "exact", head: true })
      .gt("first_seen_at", new Date(Date.now() - 24 * 3_600_000).toISOString()).neq("source", "directo");
    if (error || count == null) throw new Error(`listings: ${error?.message ?? "no count"}`);
    return count;
  },
  ["home-coverage"],
  { revalidate: 3600 },
);

/** null when it can't be read or is too low to say anything: the home then leaves the figure out. */
export async function listingsLastDay(): Promise<number | null> {
  try {
    const count = await cachedCount();
    return count >= MIN_COVERAGE ? count : null;
  } catch {
    return null;
  }
}
