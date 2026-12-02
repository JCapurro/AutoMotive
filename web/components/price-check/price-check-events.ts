"use client";

import { analyticsEvent } from "@/lib/google-analytics";
import { createClient } from "@/lib/supabase/client";

export type PriceCheckEventName = "price_check_viewed" | "price_check_cta_started" | "price_check_outbound_clicked";

/**
 * «¿Está bien de precio?»: the public page's events (log_price_check_event,
 * signed in or not). Like the guides', a base without the RPC, the switch off
 * or a cap reached says nothing, and it never breaks the page. GA4 gets the
 * same event, with the visitor's consent.
 */
export function logPriceCheckEvent(name: PriceCheckEventName, listingId: number): void {
  analyticsEvent(name, { listing_id: listingId });
  try {
    void createClient()
      .rpc("log_price_check_event", { p_name: name, p_listing_id: listingId })
      .then(() => undefined, () => undefined);
  } catch {
    // No Supabase in this browser: the event is lost, the page works.
  }
}
