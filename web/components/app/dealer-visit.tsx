"use client";

import { CalendarDays } from "lucide-react";
import { useMemo, useState, useTransition } from "react";

import { answerMyVisit, requestDealerVisit } from "@/app/app/listings/dealer-actions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { analyticsEvent } from "@/lib/google-analytics";
import {
  type MyVisit,
  myVisitText,
  openDays,
  SLOT_TITLE,
  todayAr,
  visitConsentText,
  visitDayChip,
  type VisitHours,
  visitHoursText,
  visitReusable,
  VISITS_COPY,
  type VisitSlot,
} from "@/lib/dealer-visits";

type Props = {
  listingId: number;
  dealerId: number | null;
  dealerName: string;
  /** profiles.phone, to prefill (the buyer can change it). */
  phone: string | null;
  canRequest: boolean;
  existing: MyVisit | null;
  hours: VisitHours;
  hoursNote: string | null;
  /** Today in Argentina as the database sees it; the browser's day otherwise. */
  today: string | null;
  notificationId: number | null;
};

/**
 * AG-02 «Quiero ir a verlo»: the buyer picks an open day of the next 14 and a slot, leaves their
 * name and phone with an unticked consent box, and the agency confirms by email. Once asked: the
 * visit's state, and with a proposal of the agency, take it or cancel. Analytics get ids only.
 */
export function DealerVisit({ listingId, dealerId, dealerName, phone, canRequest, existing, hours, hoursNote, today, notificationId }: Props) {
  const day0 = today ?? todayAr();
  const days = useMemo(() => openDays(hours, day0), [hours, day0]);
  const [visit, setVisit] = useState<MyVisit | null>(existing);
  const [open, setOpen] = useState(false);
  const [date, setDate] = useState<string>("");
  const [slot, setSlot] = useState<VisitSlot | "">("");
  const [name, setName] = useState("");
  const [tel, setTel] = useState(phone ?? "");
  const [consent, setConsent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, start] = useTransition();

  const active = visit && !visitReusable(visit, day0) ? visit : null;
  const chosen = days.find((d) => d.date === date) ?? null;

  function answer(action: "accept" | "cancel") {
    if (!visit) return;
    setError(null);
    start(async () => {
      const result = await answerMyVisit(listingId, visit.id, action).catch(() => ({ error: "No pudimos guardar. Probá de nuevo." }));
      if ("visit" in result && result.visit) setVisit(result.visit);
      else setError(result.error ?? "No pudimos guardar. Probá de nuevo.");
    });
  }

  if (active) {
    const text = myVisitText(active, dealerName);
    return (
      <div data-testid="dealer-visit-done" className="space-y-2" role="status">
        <p className="text-[15px] font-semibold">{text.title}</p>
        {text.detail ? <p className="text-sm text-muted-foreground">{text.detail}</p> : null}
        {error ? <p role="alert" className="text-sm text-destructive">{error}</p> : null}
        {active.attended === null && active.status !== "cancelada" ? (
          <div className="flex flex-wrap gap-2">
            {active.status === "propuesta" ? (
              <Button data-testid="dealer-visit-accept" className="h-10" disabled={pending} onClick={() => answer("accept")}>{VISITS_COPY.accept}</Button>
            ) : null}
            <Button data-testid="dealer-visit-cancel" variant="ghost" className="h-10" disabled={pending} onClick={() => answer("cancel")}>{VISITS_COPY.cancelVisit}</Button>
          </div>
        ) : null}
      </div>
    );
  }
  if (!canRequest || !days.length) return null;

  if (!open) {
    return (
      <Button data-testid="dealer-visit-open" variant="outline" className="h-11 w-full text-[15px]" onClick={() => setOpen(true)}>
        <CalendarDays aria-hidden /> {VISITS_COPY.open}
      </Button>
    );
  }

  function submit(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    start(async () => {
      try {
        const result = await requestDealerVisit(listingId, { date, slot, name, phone: tel, consent, notificationId });
        if (result.error || !result.visit) {
          setError(result.error ?? "No pudimos guardar. Probá de nuevo.");
          return;
        }
        setVisit(result.visit);
        if (result.created) analyticsEvent("dealer_visit_requested", { listing_id: listingId, dealer_id: dealerId ?? undefined, origin: notificationId ? "alert" : "ficha" });
      } catch {
        setError("No pudimos guardar. Probá de nuevo.");
      }
    });
  }

  return (
    <form onSubmit={submit} data-testid="dealer-visit-form" className="space-y-3">
      <p className="text-sm text-muted-foreground">{VISITS_COPY.intro(dealerName)}</p>
      <p className="text-sm">
        <span className="font-medium">{VISITS_COPY.hours}:</span> {visitHoursText(hours)}
        {hoursNote ? <span className="block text-muted-foreground">«{hoursNote}»</span> : null}
      </p>
      <fieldset className="space-y-1.5">
        <legend className="text-sm font-medium">{VISITS_COPY.dayLegend}</legend>
        <div className="flex flex-wrap gap-1.5" data-testid="dealer-visit-days">
          {days.map((d) => (
            <label key={d.date} className="cursor-pointer">
              <input
                type="radio"
                name="visit-day"
                className="peer sr-only"
                value={d.date}
                checked={date === d.date}
                onChange={() => { setDate(d.date); if (slot && !d.slots.includes(slot)) setSlot(""); if (d.slots.length === 1) setSlot(d.slots[0]); }}
              />
              <span className="inline-flex h-9 items-center rounded-md border px-2.5 text-sm peer-checked:border-foreground peer-checked:bg-foreground peer-checked:text-background peer-focus-visible:ring-2 peer-focus-visible:ring-ring">
                {visitDayChip(d.date)}
              </span>
            </label>
          ))}
        </div>
      </fieldset>
      {chosen ? (
        <fieldset className="space-y-1.5">
          <legend className="text-sm font-medium">{VISITS_COPY.slotLegend}</legend>
          <div className="flex gap-1.5" data-testid="dealer-visit-slots">
            {chosen.slots.map((s) => (
              <label key={s} className="cursor-pointer">
                <input type="radio" name="visit-slot" className="peer sr-only" value={s} checked={slot === s} onChange={() => setSlot(s)} />
                <span className="inline-flex h-9 items-center rounded-md border px-3 text-sm peer-checked:border-foreground peer-checked:bg-foreground peer-checked:text-background peer-focus-visible:ring-2 peer-focus-visible:ring-ring">
                  {SLOT_TITLE[s]}
                </span>
              </label>
            ))}
          </div>
        </fieldset>
      ) : null}
      <div className="space-y-1.5">
        <Label htmlFor="dealer-visit-name">Nombre</Label>
        <Input id="dealer-visit-name" autoComplete="given-name" required minLength={2} maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="dealer-visit-phone">Teléfono</Label>
        <Input id="dealer-visit-phone" type="tel" inputMode="tel" autoComplete="tel-national" required maxLength={40} placeholder="11 2345-6789" value={tel} onChange={(e) => setTel(e.target.value)} />
      </div>
      <label className="flex items-start gap-2.5 text-sm">
        <input type="checkbox" data-testid="dealer-visit-consent" className="mt-0.5 size-4 shrink-0 accent-foreground" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
        <span>{visitConsentText(dealerName)}</span>
      </label>
      {error ? <p role="alert" className="text-sm text-destructive">{error}</p> : null}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" className="h-10" disabled={!consent || !date || !slot || pending}>{pending ? VISITS_COPY.sending : VISITS_COPY.submit}</Button>
        <Button type="button" variant="ghost" className="h-10" onClick={() => setOpen(false)} disabled={pending}>{VISITS_COPY.cancel}</Button>
      </div>
    </form>
  );
}
