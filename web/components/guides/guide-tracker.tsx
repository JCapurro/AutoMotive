"use client";

import { useEffect, useRef } from "react";

import { guideViewItem, logGuideEvent, onHumanSign } from "@/components/guides/guide-events";

/**
 * Once per page load: guide_viewed and GA4 view_item (item_category = guide) when it
 * opens, and guide_read at the first sign of a person (guide_viewed counts robots too).
 */
export function GuideTracker({ slugMake, slugModel, name }: { slugMake: string; slugModel: string; name: string }) {
  // Strict Mode remounts effects in development; the refs survive it, so each counts once.
  const viewed = useRef<string | null>(null);
  const read = useRef<string | null>(null);
  useEffect(() => {
    const key = `${slugMake}/${slugModel}`;
    if (viewed.current === key) return;
    viewed.current = key;
    logGuideEvent("guide_viewed", slugMake, slugModel);
    guideViewItem(slugMake, slugModel, name);
  }, [slugMake, slugModel, name]);
  useEffect(() => {
    const key = `${slugMake}/${slugModel}`;
    if (read.current === key) return;
    return onHumanSign(() => {
      read.current = key;
      logGuideEvent("guide_read", slugMake, slugModel);
    });
  }, [slugMake, slugModel]);
  return null;
}
