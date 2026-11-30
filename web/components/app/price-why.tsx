"use client";

import { useEffect, useRef } from "react";

import { trackPriceWhy } from "@/app/app/listings/actions";
import type { PriceWhy } from "@/lib/price-why";

/**
 * «¿Por qué a este precio?» on the listing page (lib/price-why.ts builds it, pure). Logs
 * price_why_viewed once it renders and price_why_expanded when the person opens «Cómo lo sabemos».
 */
export function PriceWhyBlock({ listingId, why, comparables }: { listingId: number; why: PriceWhy; comparables: number }) {
  const seen = useRef<number | null>(null);
  const opened = useRef(false);
  useEffect(() => {
    if (seen.current === listingId) return;
    seen.current = listingId;
    void trackPriceWhy(listingId, "viewed", why.unexplained);
  }, [listingId, why.unexplained]);

  return (
    <div className="mt-5 border-t pt-4" data-testid="price-why">
      <h3 className="text-base font-semibold">¿Por qué a este precio?</h3>
      <p className="mt-2 text-[15px]">{why.verdict}</p>
      {why.reasons.length ? (
        <ul className="mt-2 divide-y">
          {why.reasons.map((r) => (
            <li key={`${r.signal}:${r.text}`} className="py-2 text-[15px]" data-testid="price-why-reason">
              <span className="font-semibold">{r.source}:</span> {r.text}
              {r.effect ? <span className="text-muted-foreground"> {r.effect}</span> : null}
            </li>
          ))}
        </ul>
      ) : null}
      {why.unexplained && why.questions.length ? (
        <div className="mt-3" data-testid="price-why-questions">
          <p className="text-sm font-medium">Antes de avanzar, preguntale al vendedor:</p>
          <ul className="mt-1 list-disc space-y-1 pl-5 text-[15px]">
            {why.questions.map((q) => <li key={q}>{q}</li>)}
          </ul>
        </div>
      ) : null}
      <details
        className="mt-3 text-sm text-muted-foreground"
        onToggle={(e) => {
          if ((e.currentTarget as HTMLDetailsElement).open && !opened.current) {
            opened.current = true;
            void trackPriceWhy(listingId, "expanded", why.unexplained);
          }
        }}
      >
        <summary className="cursor-pointer underline decoration-border underline-offset-3">Cómo lo sabemos</summary>
        <p className="mt-2">
          Comparamos el precio con {comparables} publicaciones parecidas. Lo que dice el vendedor sale del aviso, tal cual;
          conviene confirmarlo al verlo. Cuánto más baratos se publican los avisos que declaran lo mismo es una relación que
          medimos, no lo que tendría que costar este auto.
        </p>
      </details>
    </div>
  );
}
