"use client";

import { useEffect } from "react";

import { trackPreparationViewed } from "@/app/app/searches/actions";

/**
 * search_preparation_viewed: the person was on a search's page while it was
 * being prepared. Once per tab session and search, with what the page had when
 * it first showed: `matching` (the count the panel said, null without one) and
 * `shown` (cards already in the list). search_results_viewed only exists once
 * there are cards, so without this a wait that ended in leaving left no trace.
 * First-party only (track()), never to Pixel or GA.
 */
export function PreparationViewedReport({ profileId, matching, shown }: { profileId: number; matching: number | null; shown: number }) {
  useEffect(() => {
    const key = `ea_search_preparation_viewed:${profileId}`;
    try {
      if (sessionStorage.getItem(key)) return;
      sessionStorage.setItem(key, "1");
    } catch {
      // No storage (private mode): count it every time rather than never.
    }
    void trackPreparationViewed(profileId, matching, shown);
    // The page refreshes itself while it prepares and the counts move: the first render's are the ones recorded.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [profileId]);
  return null;
}
