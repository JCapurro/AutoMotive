"use client";

import { logGuideEvent, rememberGuide } from "@/components/guides/guide-events";
import { LandingSearch } from "@/components/landing-search";
import { EMPTY_BUILDER } from "@/lib/landing-hero";

/**
 * The guide's search: the home's builder with the guide's model already in it, so only the
 * budget and the zone are left to tap. The session is read in the browser: signed out it opens
 * the same email-only signup as the landing, signed in it goes to /app/searches/new?prompt=…
 * (the assisted mode). `name` is «Ford Fiesta»; `prompt`, the whole «Busco un Ford Fiesta 2011 a 2019».
 */
export function GuideCta({ name, prompt, budgets, slugMake, slugModel }: {
  name: string; prompt: string; budgets: number[]; slugMake: string; slugModel: string;
}) {
  return (
    <LandingSearch
      quick={{ start: { ...EMPTY_BUILDER, model: name, base: prompt }, budgets }}
      onFirstTouch={() => logGuideEvent("guide_search_started", slugMake, slugModel)}
      onStart={() => {
        rememberGuide(slugMake, slugModel);
        logGuideEvent("guide_cta_clicked", slugMake, slugModel);
      }}
    />
  );
}
