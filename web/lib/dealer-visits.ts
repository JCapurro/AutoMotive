/**
 * AG-02 (docs/BACKLOG_AGENCIAS.md): «Quiero ir a verlo». The agency's opening hours, the days a
 * buyer can pick, the visit's state and every text of it. Pure. The rules are the ones of
 * migration 20270210120000_dealer_visits.sql: a day from tomorrow to 14 days ahead (Argentina),
 * on an ISO weekday and slot the agency opens; «Vino» / «No vino» from the visit's day on.
 * The worker's twin of the day and slot words is notifications/dealer_visits.py.
 */

export const VISIT_SLOTS = ["manana", "tarde"] as const;
export type VisitSlot = (typeof VISIT_SLOTS)[number];
export const VISIT_STATUSES = ["pedida", "confirmada", "propuesta", "cancelada"] as const;
export type VisitStatus = (typeof VISIT_STATUSES)[number];

/** ISO weekday (1 Monday .. 7 Sunday) → its name. */
export const WEEKDAY: Record<number, string> = { 1: "lunes", 2: "martes", 3: "miércoles", 4: "jueves", 5: "viernes", 6: "sábado", 7: "domingo" };
export const WEEKDAY_SHORT: Record<number, string> = { 1: "Lun", 2: "Mar", 3: "Mié", 4: "Jue", 5: "Vie", 6: "Sáb", 7: "Dom" };
export const SLOT_LABEL: Record<VisitSlot, string> = { manana: "mañana", tarde: "tarde" };
export const SLOT_TITLE: Record<VisitSlot, string> = { manana: "Mañana", tarde: "Tarde" };

export const VISIT_WINDOW_DAYS = 14;
export const VISIT_NOTE_MAX = 120;

/** { 1: ["manana", "tarde"], 6: ["manana"] }: open days only, slots in order. */
export type VisitHours = Partial<Record<number, VisitSlot[]>>;

export function isVisitSlot(value: unknown): value is VisitSlot {
  return typeof value === "string" && (VISIT_SLOTS as readonly string[]).includes(value);
}

/** dealers.visit_hours, read tolerantly: unknown days and slots out, repeats once, empty days dropped. */
export function parseVisitHours(raw: unknown): VisitHours {
  const out: VisitHours = {};
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return out;
  for (const [key, value] of Object.entries(raw as Record<string, unknown>)) {
    const day = Number(key);
    if (!/^[1-7]$/.test(key) || !Array.isArray(value)) continue;
    const slots = VISIT_SLOTS.filter((s) => value.includes(s));
    if (slots.length) out[day] = slots;
  }
  return out;
}

/** What dealer_set_visit_hours takes: {"1": ["manana", "tarde"], ...}, open days only. */
export function visitHoursPayload(hours: VisitHours): Record<string, VisitSlot[]> {
  const out: Record<string, VisitSlot[]> = {};
  for (let day = 1; day <= 7; day += 1) {
    const slots = VISIT_SLOTS.filter((s) => hours[day]?.includes(s));
    if (slots.length) out[String(day)] = slots;
  }
  return out;
}

export function hasVisitHours(hours: VisitHours): boolean {
  return Object.values(hours).some((slots) => (slots?.length ?? 0) > 0);
}

/** The opening hours' note as typed, trimmed; null when blank or not a string. */
export function visitHoursNote(raw: unknown): string | null {
  return typeof raw === "string" && raw.trim() ? raw.trim().slice(0, VISIT_NOTE_MAX) : null;
}

// ---------------------------------------------------------------- dates (YYYY-MM-DD, no time zone)

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

export function isIsoDate(value: unknown): value is string {
  if (typeof value !== "string" || !ISO_DATE.test(value)) return false;
  const d = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(d.getTime()) && d.toISOString().slice(0, 10) === value;
}

/** Today in Argentina as YYYY-MM-DD (what dealer_visit_today() says). */
export function todayAr(now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/Argentina/Buenos_Aires", year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
}

export function addDays(iso: string, days: number): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

/** ISO weekday of a date: 1 Monday .. 7 Sunday. */
export function isoWeekday(iso: string): number {
  const day = new Date(`${iso}T00:00:00Z`).getUTCDay();
  return day === 0 ? 7 : day;
}

export type OpenDay = { date: string; weekday: number; slots: VisitSlot[] };

/** The days a buyer can pick: tomorrow to 14 days ahead, only those the agency opens, with their slots. */
export function openDays(hours: VisitHours, today: string, windowDays = VISIT_WINDOW_DAYS): OpenDay[] {
  if (!isIsoDate(today)) return [];
  const out: OpenDay[] = [];
  for (let i = 1; i <= windowDays; i += 1) {
    const date = addDays(today, i);
    const weekday = isoWeekday(date);
    const slots = hours[weekday] ?? [];
    if (slots.length) out.push({ date, weekday, slots });
  }
  return out;
}

/** «martes 22/12» */
export function visitDayText(iso: string): string {
  if (!isIsoDate(iso)) return "";
  const [, m, d] = iso.split("-");
  return `${WEEKDAY[isoWeekday(iso)]} ${Number(d)}/${Number(m)}`;
}

/** «lun 21/12» for the day chips. */
export function visitDayChip(iso: string): string {
  if (!isIsoDate(iso)) return "";
  const [, m, d] = iso.split("-");
  return `${WEEKDAY_SHORT[isoWeekday(iso)]} ${Number(d)}/${Number(m)}`;
}

/** «el martes 22/12 a la mañana» */
export function visitWhenText(date: string, slot: VisitSlot): string {
  return `el ${visitDayText(date)} a la ${SLOT_LABEL[slot]}`;
}

/** «Lunes y miércoles, mañana y tarde · Sábado, mañana»: the hours in a line. */
export function visitHoursText(hours: VisitHours): string {
  const groups: { days: number[]; slots: VisitSlot[] }[] = [];
  for (let day = 1; day <= 7; day += 1) {
    const slots = hours[day];
    if (!slots?.length) continue;
    const same = groups.find((g) => g.slots.join() === slots.join());
    if (same) same.days.push(day);
    else groups.push({ days: [day], slots });
  }
  const list = (items: string[]) => (items.length === 1 ? items[0] : `${items.slice(0, -1).join(", ")} y ${items[items.length - 1]}`);
  return groups
    .map((g) => {
      const days = list(g.days.map((d) => WEEKDAY[d]));
      return `${days.charAt(0).toUpperCase()}${days.slice(1)}, ${list(g.slots.map((s) => SLOT_LABEL[s]))}`;
    })
    .join(" · ");
}

// ---------------------------------------------------------------- the visit

export type MyVisit = {
  id: number;
  createdAt: string;
  status: VisitStatus;
  date: string;
  slot: VisitSlot;
  proposedDate: string | null;
  proposedSlot: VisitSlot | null;
  attended: boolean | null;
  address: string | null;
  locality: string | null;
};

/** my_visit of listing_dealer_card(), or the "visit" of an RPC's answer, read tolerantly. */
export function parseMyVisit(raw: unknown): MyVisit | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const r = raw as Record<string, unknown>;
  const status = VISIT_STATUSES.find((s) => s === r.visit_status);
  if (typeof r.id !== "number" || !status || !isIsoDate(r.visit_date) || !isVisitSlot(r.visit_slot)) return null;
  const proposed = isIsoDate(r.proposed_date) && isVisitSlot(r.proposed_slot);
  const str = (v: unknown) => (typeof v === "string" && v.trim() ? v.trim() : null);
  return {
    id: r.id,
    createdAt: str(r.created_at) ?? "",
    status,
    date: r.visit_date,
    slot: r.visit_slot,
    proposedDate: proposed ? (r.proposed_date as string) : null,
    proposedSlot: proposed ? (r.proposed_slot as VisitSlot) : null,
    attended: typeof r.attended === "boolean" ? r.attended : null,
    address: str(r.address),
    locality: str(r.locality),
  };
}

/** Whether the visit is still going on (dealer_visit_live): asked, proposed or confirmed, not marked, and its
 *  day (the proposed one while «propuesta») not past. Otherwise the buyer can ask for a new one. */
export function visitLive(v: Pick<MyVisit, "status" | "date" | "proposedDate" | "attended">, today: string): boolean {
  const day = v.status === "propuesta" ? (v.proposedDate ?? v.date) : v.date;
  return (v.status === "pedida" || v.status === "propuesta" || v.status === "confirmada") && v.attended === null && day >= today;
}

/** «Vino» / «No vino» from the visit's day on, on a visit asked or confirmed. */
export function canMarkVisit(v: { status: string | null; date: string | null }, today: string): boolean {
  return !!v.date && (v.status === "pedida" || v.status === "confirmada") && v.date <= today;
}

/** «Confirmar» / «Proponer otro horario» while asked or proposed and its day has not passed. */
export function canAnswerVisit(v: { status: string | null; date: string | null }, today: string): boolean {
  return !!v.date && (v.status === "pedida" || v.status === "propuesta") && v.date >= today;
}

/** «Av. Calchaquí 1200, Quilmes» */
export function visitPlace(v: Pick<MyVisit, "address" | "locality">): string | null {
  const parts = [v.address, v.locality].filter((p): p is string => !!p);
  return parts.length ? parts.join(", ") : null;
}

/** What the buyer reads on the listing page once they asked. */
export function myVisitText(v: MyVisit, dealerName: string): { title: string; detail: string | null } {
  const when = visitWhenText(v.date, v.slot);
  const place = visitPlace(v);
  if (v.status === "confirmada") {
    return { title: `${dealerName} te espera ${when}.`, detail: place ? `Dirección: ${place}.` : null };
  }
  if (v.status === "propuesta" && v.proposedDate && v.proposedSlot) {
    return { title: `${dealerName} te propone ir ${visitWhenText(v.proposedDate, v.proposedSlot)}.`, detail: `Habías pedido ${when}.` };
  }
  if (v.status === "cancelada") return { title: "Cancelaste tu visita.", detail: null };
  return { title: `Pediste ir ${when}. La agencia te va a confirmar por mail.`, detail: place ? `Dirección: ${place}.` : null };
}

/** The text saved with a visit (dealer_leads.consent_text, 20 to 300 characters). */
export function visitConsentText(dealerName: string): string {
  const name = dealerName.trim() || "la agencia";
  return `Acepto que Ese Auto le pase mi nombre y mi teléfono a ${name} para coordinar mi visita a ver este auto.`.slice(0, 300);
}

/** The buyer's errors in words (the contact's ones come from leadErrorText). */
export function visitErrorText(code: string): string | null {
  if (code === "visits_off") return "Las visitas todavía no están disponibles.";
  if (code === "invalid_visit:date") return "Elegí un día de los próximos 14.";
  if (code === "invalid_visit:slot") return "Elegí mañana o tarde.";
  if (code === "invalid_visit:closed") return "Ese día la agencia no atiende. Elegí otro.";
  if (code === "invalid_visit:same") return "Elegí un día o una franja distinta de la que pidió.";
  if (code === "invalid_visit:action" || code === "invalid_visit:attended") return "No pudimos guardar. Probá de nuevo.";
  if (code === "visit_not_found") return "No encontramos esa visita.";
  if (code === "visit_closed") return "Esa visita ya tiene respuesta.";
  if (code === "visit_past") return "Ese día ya pasó.";
  if (code === "visit_not_yet") return "Lo podés marcar desde el día de la visita.";
  return null;
}

/** The agency's inbox: the visit's state in a word. */
export const VISIT_STATUS_AGENCY: Record<VisitStatus, string> = {
  pedida: "Te pide confirmar",
  confirmada: "Confirmada",
  propuesta: "Esperando su respuesta",
  cancelada: "La canceló",
};

export const VISITS_COPY = {
  /** /agencia/datos */
  sectionTitle: "Días de visita",
  sectionHint: "Elegí cuándo pueden ir a ver tus autos. En la ficha aparece «Quiero ir a verlo» y vos confirmás cada pedido desde Consultas.",
  noteLabel: "Horario (opcional)",
  notePlaceholder: "Por ejemplo: 9 a 13 y 16 a 20",
  noteHint: "Hasta 120 letras. Se ve tal cual lo escribís.",
  save: "Guardar días",
  saved: "Listo, ya se puede pedir visita en tus autos.",
  savedClosed: "Guardado. Sin días marcados, tus autos no muestran «Quiero ir a verlo».",
  /** The listing page */
  open: "Quiero ir a verlo",
  intro: (dealer: string) => `Elegí cuándo querés ir. ${dealer} te confirma por mail.`,
  dayLegend: "Día",
  slotLegend: "Franja",
  hours: "Atiende",
  submit: "Pedir visita",
  sending: "Enviando…",
  cancel: "Cancelar",
  cancelVisit: "Cancelar visita",
  accept: "Voy ese día",
  /** /agencia/consultas */
  wantsToCome: (when: string) => `Quiere ir a verlo ${when}`,
  proposed: (when: string) => `Le propusiste ${when}.`,
  confirm: "Confirmar",
  propose: "Proponer otro horario",
  send: "Enviar propuesta",
  came: "Vino",
  didNotCome: "No vino",
  cameQuestion: "¿Vino?",
} as const;

/** The agency's month: «3 pedidos de visita: 2 confirmados y 1 vino.»; null without visits. */
export function visitsSentence(v: { requested: number; confirmed: number; attended: number } | null | undefined): string | null {
  if (!v || v.requested <= 0) return null;
  const asked = v.requested === 1 ? "1 pedido de visita" : `${v.requested} pedidos de visita`;
  const confirmed = v.confirmed === 1 ? "1 confirmado" : `${v.confirmed} confirmados`;
  const came = v.attended === 1 ? "1 vino" : `${v.attended} vinieron`;
  return `Este mes: ${asked}, ${confirmed} y ${came}.`;
}
