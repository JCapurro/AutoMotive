"use client";

import { useState, useTransition } from "react";

import { setDealerServices } from "@/app/agencia/actions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { DEALER_SERVICE_CODES, type DealerService, SERVICE_AGENCY_LABEL, SERVICE_NOTE_MAX, SERVICES_COPY } from "@/lib/dealer-services";

/** AG-01: what the agency offers, ticked from the closed list, plus a short note in its own words. */
export function DealerServicesForm({ initial, initialNote }: { initial: DealerService[]; initialNote: string | null }) {
  const [services, setServices] = useState<DealerService[]>(initial);
  const [note, setNote] = useState(initialNote ?? "");
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [pending, run] = useTransition();

  function toggle(code: DealerService, on: boolean) {
    setSaved(false);
    setServices((now) => DEALER_SERVICE_CODES.filter((c) => (c === code ? on : now.includes(c))));
  }

  function submit(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    setSaved(false);
    run(async () => {
      const result = await setDealerServices({ services, note }).catch(() => ({ error: "No pudimos guardar. Probá de nuevo." }));
      if (result.error) setError(result.error);
      else setSaved(true);
    });
  }

  return (
    <form onSubmit={submit} className="max-w-xl space-y-4" data-testid="dealer-services-form">
      <fieldset className="space-y-2">
        <legend className="sr-only">{SERVICES_COPY.sectionTitle}</legend>
        {DEALER_SERVICE_CODES.map((code) => (
          <label key={code} className="flex items-center gap-2.5 text-[15px]">
            <input
              type="checkbox"
              className="size-4 shrink-0 accent-foreground"
              data-testid={`dealer-service-${code}`}
              checked={services.includes(code)}
              disabled={pending}
              onChange={(e) => toggle(code, e.target.checked)}
            />
            {SERVICE_AGENCY_LABEL[code]}
          </label>
        ))}
      </fieldset>
      <div className="space-y-1.5">
        <Label htmlFor="dealer-services-note">{SERVICES_COPY.noteLabel}</Label>
        <Input
          id="dealer-services-note"
          maxLength={SERVICE_NOTE_MAX}
          placeholder={SERVICES_COPY.notePlaceholder}
          value={note}
          onChange={(e) => { setNote(e.target.value); setSaved(false); }}
        />
        <p className="text-xs text-muted-foreground">{SERVICES_COPY.noteHint}</p>
      </div>
      {error ? <p role="alert" className="text-sm text-destructive">{error}</p> : null}
      {saved ? <p role="status" className="text-sm">{SERVICES_COPY.saved}</p> : null}
      <Button type="submit" className="h-10" disabled={pending}>{pending ? "Guardando…" : SERVICES_COPY.save}</Button>
    </form>
  );
}
