import "server-only";

import { unstable_cache } from "next/cache";

import { createAdminClient } from "@/lib/supabase/admin";

/**
 * The names of the sources being read (public.sources.enabled), most read
 * first, for the home's wording (lib/home-sources.ts). Shared by every visit
 * for an hour; «directo» (the dealers' own stock) is not a portal. A failed
 * read throws inside the cache, so it is never kept.
 */
const cachedSources = unstable_cache(
  async (): Promise<string[]> => {
    const { data, error } = await createAdminClient()
      .from("sources").select("name").eq("enabled", true).neq("id", "directo").order("priority");
    if (error) throw new Error(`sources: ${error.message}`);
    return (data ?? []).map((row) => row.name);
  },
  ["active-sources"],
  { revalidate: 3600 },
);

/** null when they can't be read: the page then names no portal rather than a list that may be wrong. */
export async function activeSourceNames(): Promise<string[] | null> {
  try {
    return await cachedSources();
  } catch {
    return null;
  }
}
