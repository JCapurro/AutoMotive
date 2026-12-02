"use client";

import { ExternalLink } from "lucide-react";
import { useEffect, useRef } from "react";

import { LandingSearch } from "@/components/landing-search";
import { logPriceCheckEvent } from "@/components/price-check/price-check-events";

/** price_check_viewed, once per page load (Strict Mode's second effect is skipped). */
export function PriceCheckTracker({ listingId }: { listingId: number }) {
  const done = useRef<number | null>(null);
  useEffect(() => {
    if (done.current === listingId) return;
    done.current = listingId;
    logPriceCheckEvent("price_check_viewed", listingId);
  }, [listingId]);
  return null;
}

/** «Avisame si aparece uno mejor»: the home's search with the text already written. */
export function PriceCheckCta({ listingId, prompt }: { listingId: number; prompt: string }) {
  return <LandingSearch initialText={prompt} onStart={() => logPriceCheckEvent("price_check_cta_started", listingId)} />;
}

/** The original listing, in a new tab. */
export function PriceCheckOutbound({ listingId, href, label }: { listingId: number; href: string; label: string }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer nofollow"
      data-testid="price-check-outbound"
      onClick={() => logPriceCheckEvent("price_check_outbound_clicked", listingId)}
      className="inline-flex min-h-11 items-center gap-1.5 text-[15px] font-medium underline underline-offset-4"
    >
      {label} <ExternalLink className="size-4" aria-hidden />
    </a>
  );
}
