"use client";

import { useEffect } from "react";

import { trackMarketRadar } from "@/app/app/mercado/actions";

/** market_radar_viewed: once per tab session for each model and zone. First-party only (track()). */
export function MarketViewedReport({ make, model, zone }: { make: string | null; model: string | null; zone: string }) {
  useEffect(() => {
    const key = `ea_market_viewed:${make ?? ""}:${model ?? ""}:${zone}`;
    try {
      if (sessionStorage.getItem(key)) return;
      sessionStorage.setItem(key, "1");
    } catch {
      // No storage (private mode): count it every time rather than never.
    }
    void trackMarketRadar("viewed", { make, model, zone });
  }, [make, model, zone]);
  return null;
}
