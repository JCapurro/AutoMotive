"use client";

import { logGuideEvent } from "@/components/guides/guide-events";
import { GUIDE_PRICES_COPY } from "@/lib/guides-copy";

/** The block's link to the page's single form (#crear-busqueda), with guide_prices_cta_clicked. */
export function GuidePricesLink({ slugMake, slugModel }: { slugMake: string; slugModel: string }) {
  return (
    <a
      href="#crear-busqueda"
      data-testid="guide-prices-cta"
      onClick={() => logGuideEvent("guide_prices_cta_clicked", slugMake, slugModel)}
      className="font-semibold underline underline-offset-4"
    >
      {GUIDE_PRICES_COPY.link}
    </a>
  );
}
