"use client";

import { useEffect } from "react";

import { trackPlansViewed } from "@/app/app/pro/actions";

/**
 * plans_viewed: the plans page was shown, and which plan came chosen (`plan`,
 * null without one). Once per tab session and plan. The plan emails' buttons
 * land here (docs/MAILS_DE_PLAN.md), and without this a click that didn't pick
 * a plan left no trace of having reached the page.
 * First-party only (track()), never to Pixel or GA.
 */
export function PlansViewedReport({ plan }: { plan: string | null }) {
  useEffect(() => {
    const key = `ea_plans_viewed:${plan ?? ""}`;
    try {
      if (sessionStorage.getItem(key)) return;
      sessionStorage.setItem(key, "1");
    } catch {
      // No storage (private mode): count it every time rather than never.
    }
    void trackPlansViewed(plan);
  }, [plan]);
  return null;
}
