"use client";

import { useEffect } from "react";

import { trackCompare } from "@/app/app/saved/actions";

/** saved_compared: once per tab session for each set of cars, whatever their order. First-party only (track()). */
export function CompareViewed({ ids, sameModel }: { ids: number[]; sameModel: boolean }) {
  const set = [...ids].sort((a, b) => a - b).join(",");
  useEffect(() => {
    const key = `ea_compared:${set}`;
    try {
      if (sessionStorage.getItem(key)) return;
      sessionStorage.setItem(key, "1");
    } catch {
      // No storage (private mode): count it every time rather than never.
    }
    void trackCompare(set.split(",").length, sameModel);
  }, [set, sameModel]);
  return null;
}
