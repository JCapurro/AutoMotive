import { Check } from "lucide-react";

import { type DealerService, SERVICE_LABEL, SERVICES_COPY } from "@/lib/dealer-services";

/**
 * AG-01: what the agency declares it offers, next to «Quiero que me contacten».
 * The note goes in «» because it is the agency's words, not ours.
 */
export function DealerServices({ dealerName, services, note }: { dealerName: string; services: DealerService[]; note: string | null }) {
  if (!services.length) return null;
  return (
    <div data-testid="dealer-services" className="space-y-1.5">
      <p className="text-sm font-semibold">{SERVICES_COPY.offers(dealerName)}</p>
      <ul className="grid gap-1 text-sm">
        {services.map((code) => (
          <li key={code} className="grid grid-cols-[16px_1fr] items-start gap-1.5">
            <Check className="mt-0.5 size-3.5" aria-hidden />
            {SERVICE_LABEL[code]}
          </li>
        ))}
      </ul>
      {note ? <p data-testid="dealer-services-note" className="text-sm text-muted-foreground">«{note}»</p> : null}
    </div>
  );
}
