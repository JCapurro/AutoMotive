"use client";

import { X } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { trackInMomentCard } from "@/app/app/pro/actions";
import { Button } from "@/components/ui/button";
import { CARD_CLOSE, CARD_TEXT, cardButton, type InMomentOffer } from "@/lib/in-moment-offer";
import { PASS_CHECKOUT } from "@/lib/tracking";

/**
 * Oferta en el momento, pieza C: a small card at the top of a listing page
 * reached from an alert (?n=). Not a pop-up. The server shows it once per day
 * and account (its view is recorded here); closing it hides it until the next day.
 */
export function InMomentCard({ offer, notificationId }: { offer: InMomentOffer; notificationId: number }) {
  const [open, setOpen] = useState(true);
  const seen = useRef(false);
  useEffect(() => {
    if (seen.current) return;
    seen.current = true;
    void trackInMomentCard("viewed", notificationId);
  }, [notificationId]);
  if (!open) return null;
  return (
    <aside aria-label="Pase de 7 días" data-testid="in-moment-card"
      className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2.5 rounded-lg border-2 border-foreground bg-background py-3 pr-2 pl-4 text-[15px]">
      <p className="min-w-0 flex-1 basis-60">{CARD_TEXT}</p>
      <div className="flex items-center gap-1">
        <Button asChild size="sm" className="h-9 px-3.5">
          <Link href={PASS_CHECKOUT} prefetch={false} onClick={() => void trackInMomentCard("clicked", notificationId)}>{cardButton(offer)}</Link>
        </Button>
        <Button type="button" variant="ghost" size="icon" className="size-9 text-muted-foreground" aria-label={CARD_CLOSE}
          onClick={() => { setOpen(false); void trackInMomentCard("dismissed", notificationId); }}>
          <X className="size-4" aria-hidden />
        </Button>
      </div>
    </aside>
  );
}
