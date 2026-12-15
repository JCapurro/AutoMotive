"use client";

import { useState, useTransition } from "react";

import { setDealerVisitHours } from "@/app/agencia/actions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { hasVisitHours, SLOT_TITLE, VISIT_NOTE_MAX, VISIT_SLOTS, type VisitHours, VISITS_COPY, type VisitSlot, WEEKDAY } from "@/lib/dealer-visits";

const DAYS = [1, 2, 3, 4, 5, 6, 7] as const;

/** AG-02: the days × mañana/tarde the agency takes visits, plus its real hours in its own words. */
export function VisitHoursForm({ initial, initialNote }: { initial: VisitHours; initialNote: string | null }) {
  const [hours, setHours] = useState<VisitHours>(initial);
  const [note, setNote] = useState(initialNote ?? "");
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [pending, run] = useTransition();

  function toggle(day: number, slot: VisitSlot, on: boolean) {
    setSaved(null);
    setHours((now) => ({ ...now, [day]: VISIT_SLOTS.filter((s) => (s === slot ? on : now[day]?.includes(s))) }));
  }

  function submit(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    setSaved(null);
    const payload = Object.fromEntries(DAYS.map((d) => [String(d), hours[d] ?? []]));
    run(async () => {
      const result = await setDealerVisitHours({ hours: payload, note }).catch(() => ({ error: "No pudimos guardar. Probá de nuevo." }));
      if (result.error) setError(result.error);
      else setSaved(hasVisitHours(hours) ? VISITS_COPY.saved : VISITS_COPY.savedClosed);
    });
  }

  return (
    <form onSubmit={submit} className="max-w-xl space-y-4" data-testid="visit-hours-form">
      <table className="w-full max-w-sm border-collapse text-[15px]">
        <caption className="sr-only">{VISITS_COPY.sectionTitle}</caption>
        <thead>
          <tr className="border-b-2 border-foreground text-left text-[13px] text-muted-foreground">
            <th scope="col" className="py-1.5 font-medium">Día</th>
            {VISIT_SLOTS.map((s) => <th key={s} scope="col" className="w-24 py-1.5 text-center font-medium">{SLOT_TITLE[s]}</th>)}
          </tr>
        </thead>
        <tbody>
          {DAYS.map((day) => (
            <tr key={day} className="border-b">
              <th scope="row" className="py-2 text-left font-normal capitalize">{WEEKDAY[day]}</th>
              {VISIT_SLOTS.map((s) => (
                <td key={s} className="py-2 text-center">
                  <input
                    type="checkbox"
                    className="size-4 accent-foreground"
                    aria-label={`${WEEKDAY[day]} a la ${SLOT_TITLE[s].toLowerCase()}`}
                    data-testid={`visit-hours-${day}-${s}`}
                    checked={hours[day]?.includes(s) ?? false}
                    disabled={pending}
                    onChange={(e) => toggle(day, s, e.target.checked)}
                  />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <div className="space-y-1.5">
        <Label htmlFor="visit-hours-note">{VISITS_COPY.noteLabel}</Label>
        <Input
          id="visit-hours-note"
          maxLength={VISIT_NOTE_MAX}
          placeholder={VISITS_COPY.notePlaceholder}
          value={note}
          onChange={(e) => { setNote(e.target.value); setSaved(null); }}
        />
        <p className="text-xs text-muted-foreground">{VISITS_COPY.noteHint}</p>
      </div>
      {error ? <p role="alert" className="text-sm text-destructive">{error}</p> : null}
      {saved ? <p role="status" className="text-sm">{saved}</p> : null}
      <Button type="submit" className="h-10" disabled={pending}>{pending ? "Guardando…" : VISITS_COPY.save}</Button>
    </form>
  );
}
