"use client";

import { CalendarDays, MessageCircle, Phone } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";
import { toast } from "sonner";

import { answerVisit, markVisit, setLeadStatus } from "@/app/agencia/actions";
import { askSaleSource } from "@/components/agencia/sale-question";
import { Button } from "@/components/ui/button";
import { NativeSelect } from "@/components/ui/native-select";
import { whatsappUrl } from "@/lib/dealer-contact";
import { LEAD_ORIGIN, LEAD_STATUS } from "@/lib/dealer-insights";
import { interestsText } from "@/lib/dealer-services";
import {
  addDays, canAnswerVisit, canMarkVisit, isVisitSlot, SLOT_TITLE, VISIT_SLOTS, VISIT_STATUS_AGENCY, VISIT_WINDOW_DAYS,
  type VisitSlot, type VisitStatus, VISITS_COPY, visitDayChip, visitWhenText,
} from "@/lib/dealer-visits";
import { formatArPhone, normalizeArPhone } from "@/lib/phone";

export type InboxLead = {
  id: number;
  vehicle: string;
  listingId: number | null;
  name: string;
  phone: string;
  message: string | null;
  date: string;
  origin: string;
  status: string;
  /** AG-01: what the buyer ticked (codes of the closed list). */
  interests?: string[];
  /** AG-02: a visit request (dealer_leads.kind = 'visita'); null for a contact. */
  visit?: { date: string; slot: string; status: string; proposedDate: string | null; proposedSlot: string | null; attended: boolean | null } | null;
};

/** The buyers who asked to be contacted, with their consent: name, phone, message. Only the agency's members read it (RLS). */
export function LeadInbox({ leads, today }: { leads: InboxLead[]; today: string }) {
  const router = useRouter();
  const [pending, run] = useTransition();
  if (!leads.length) {
    return <p className="rounded-lg bg-muted p-8 text-center text-sm text-muted-foreground">Todavía no tenés consultas.</p>;
  }
  return (
    <ul className="border-t-2 border-foreground" data-testid="lead-inbox">
      {leads.map((l) => {
        // An Argentine mobile as typed («11 2345-6789») gets its +54 9 for the call and WhatsApp links.
        const e164 = normalizeArPhone(l.phone);
        const tel = e164 ?? l.phone;
        const wa = whatsappUrl(e164 ? e164.slice(1) : null, `Hola ${l.name}, te escribo de la agencia por el ${l.vehicle} que viste en Ese Auto.`);
        return (
          <li key={l.id} className="grid gap-x-6 gap-y-1.5 border-b py-3.5 md:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)_auto]" data-testid="lead-row">
            <div className="min-w-0">
              <p className="font-bold">{l.name}</p>
              <p className="flex flex-wrap gap-x-3 text-sm">
                <a href={`tel:${tel}`} className="inline-flex items-center gap-1 underline underline-offset-2"><Phone className="size-3.5" aria-hidden /> {e164 ? formatArPhone(e164) : l.phone}</a>
                {wa ? <a href={wa} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 underline underline-offset-2"><MessageCircle className="size-3.5" aria-hidden /> WhatsApp</a> : null}
              </p>
            </div>
            <div className="min-w-0 text-sm">
              <p className="font-semibold">{l.vehicle}</p>
              {l.visit ? <VisitLine leadId={l.id} visit={l.visit} today={today} /> : null}
              {interestsText(l.interests) ? <p data-testid="lead-interests" className="font-medium">{interestsText(l.interests)}</p> : null}
              {l.message ? <p className="whitespace-pre-line text-muted-foreground">{l.message}</p> : null}
              <p className="text-xs text-muted-foreground">{l.date} · desde {LEAD_ORIGIN[l.origin] ?? l.origin}</p>
            </div>
            <NativeSelect
              size="sm"
              aria-label={`Estado de la consulta de ${l.name}`}
              value={l.status}
              disabled={pending}
              onChange={(e) => {
                const status = e.target.value;
                run(async () => {
                  const result = await setLeadStatus(l.id, status).catch(() => ({ error: "No pudimos guardar. Probá de nuevo." }));
                  if (result.error) toast.error(result.error);
                  else if (status === "sold") askSaleSource({ leadId: l.id, vehicle: l.vehicle }, () => router.refresh());
                  router.refresh();
                });
              }}
            >
              {Object.entries(LEAD_STATUS).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
            </NativeSelect>
          </li>
        );
      })}
    </ul>
  );
}

/**
 * AG-02: a visit request in the inbox. While asked (or proposed) and its day has not passed:
 * «Confirmar» / «Proponer otro horario»; from its day on: «Vino» / «No vino».
 */
function VisitLine({ leadId, visit, today }: { leadId: number; visit: NonNullable<InboxLead["visit"]>; today: string }) {
  const router = useRouter();
  const [pending, run] = useTransition();
  const [proposing, setProposing] = useState(false);
  const [date, setDate] = useState("");
  const [slot, setSlot] = useState<VisitSlot>("manana");
  const slotOk = isVisitSlot(visit.slot);
  const status = visit.status as VisitStatus;
  const days = Array.from({ length: VISIT_WINDOW_DAYS }, (_, i) => addDays(today, i + 1));

  function act(fn: () => Promise<{ ok?: boolean; error?: string }>) {
    run(async () => {
      const result = await fn().catch(() => ({ error: "No pudimos guardar. Probá de nuevo." }));
      if (result.error) toast.error(result.error);
      else setProposing(false);
      router.refresh();
    });
  }

  return (
    <div className="my-1 space-y-1.5" data-testid="lead-visit">
      <p className="flex items-start gap-1.5 font-medium">
        <CalendarDays className="mt-0.5 size-3.5 shrink-0" aria-hidden />
        <span>
          {slotOk ? VISITS_COPY.wantsToCome(visitWhenText(visit.date, visit.slot as VisitSlot)) : "Quiere ir a verlo"}
          <span className="text-muted-foreground"> · {VISIT_STATUS_AGENCY[status] ?? visit.status}</span>
        </span>
      </p>
      {status === "propuesta" && visit.proposedDate && isVisitSlot(visit.proposedSlot) ? (
        <p className="text-muted-foreground">{VISITS_COPY.proposed(visitWhenText(visit.proposedDate, visit.proposedSlot))}</p>
      ) : null}
      {canAnswerVisit(visit, today) && !proposing ? (
        <div className="flex flex-wrap gap-2">
          {status === "pedida" ? (
            <Button size="sm" data-testid="visit-confirm" disabled={pending} onClick={() => act(() => answerVisit(leadId, { action: "confirmar" }))}>{VISITS_COPY.confirm}</Button>
          ) : null}
          <Button size="sm" variant="outline" data-testid="visit-propose" disabled={pending} onClick={() => setProposing(true)}>{VISITS_COPY.propose}</Button>
        </div>
      ) : null}
      {proposing ? (
        <form
          className="flex flex-wrap items-end gap-2"
          data-testid="visit-propose-form"
          onSubmit={(e) => { e.preventDefault(); if (date) act(() => answerVisit(leadId, { action: "proponer", date, slot })); }}
        >
          <NativeSelect size="sm" aria-label="Día que proponés" value={date} onChange={(e) => setDate(e.target.value)} required>
            <option value="">Elegí el día</option>
            {days.map((d) => <option key={d} value={d}>{visitDayChip(d)}</option>)}
          </NativeSelect>
          <NativeSelect size="sm" aria-label="Franja que proponés" value={slot} onChange={(e) => setSlot(e.target.value as VisitSlot)}>
            {VISIT_SLOTS.map((s) => <option key={s} value={s}>{SLOT_TITLE[s]}</option>)}
          </NativeSelect>
          <Button size="sm" type="submit" disabled={pending || !date}>{VISITS_COPY.send}</Button>
          <Button size="sm" type="button" variant="ghost" disabled={pending} onClick={() => setProposing(false)}>{VISITS_COPY.cancel}</Button>
        </form>
      ) : null}
      {canMarkVisit(visit, today) ? (
        <div className="flex flex-wrap items-center gap-2" data-testid="visit-mark">
          <span className="text-muted-foreground">{VISITS_COPY.cameQuestion}</span>
          <Button size="sm" variant={visit.attended === true ? "default" : "outline"} aria-pressed={visit.attended === true} disabled={pending}
            onClick={() => act(() => markVisit(leadId, true))}>{VISITS_COPY.came}</Button>
          <Button size="sm" variant={visit.attended === false ? "default" : "outline"} aria-pressed={visit.attended === false} disabled={pending}
            onClick={() => act(() => markVisit(leadId, false))}>{VISITS_COPY.didNotCome}</Button>
        </div>
      ) : null}
    </div>
  );
}
