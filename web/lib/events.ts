import "server-only";

import type { SupabaseClient } from "@supabase/supabase-js";

import { IDENTITY_EVENTS, rememberAdIdentity } from "@/lib/ad-identity";
import type { Database, Json } from "@/types/database";

/**
 * Tracking events (sección 11), written with the user's own client: RLS only
 * lets a user log events as themselves. A failed event never breaks the action;
 * it returns whether the event was recorded, for an action whose only change
 * is the event («Dejar así» of the zone notice).
 *
 * The events that reach Meta, X and GA4 (public.ad_conversions_outbox) also
 * remember this browser's ad identifiers, after the response (lib/ad-identity.ts).
 */
export async function track(
  supabase: SupabaseClient<Database>,
  userId: string,
  name: string,
  props: Record<string, Json | undefined> = {},
): Promise<boolean> {
  const { error } = await supabase.from("events").insert({ user_id: userId, name, props: props as { [key: string]: Json } });
  if (error) console.error(`event ${name} not recorded:`, error.message);
  else if (IDENTITY_EVENTS.has(name)) rememberAdIdentity(userId);
  return !error;
}
