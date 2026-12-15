/**
 * AG-01 (docs/BACKLOG_AGENCIAS.md): what an agency says it offers on its cars, and what a buyer
 * wants to hear about when asking to be contacted. The closed list of
 * public.dealer_service_codes() (20270209120000_dealer_services), in its order; the worker's twin
 * is worker/intelligence/copy.py DEALER_SERVICES. Ese Auto only repeats what the agency declares:
 * no rates, no amounts, no promise of its own.
 */

export const DEALER_SERVICE_CODES = ["financiacion", "toma_usado", "cuotas_sin_interes", "garantia", "transferencia_incluida"] as const;
export type DealerService = (typeof DEALER_SERVICE_CODES)[number];

/** On the listing page and in the alert email: what the buyer gets. */
export const SERVICE_LABEL: Record<DealerService, string> = {
  financiacion: "Financiación propia",
  toma_usado: "Toma tu usado",
  cuotas_sin_interes: "Cuotas sin interés con tarjeta",
  garantia: "Garantía",
  transferencia_incluida: "Transferencia incluida",
};

/** In /agencia/datos: what the agency ticks, in its own voice. */
export const SERVICE_AGENCY_LABEL: Record<DealerService, string> = {
  financiacion: "Financiación propia",
  toma_usado: "Tomo usados como parte de pago",
  cuotas_sin_interes: "Cuotas sin interés con tarjeta",
  garantia: "Garantía",
  transferencia_incluida: "Transferencia incluida",
};

/** In the contact form: what the buyer wants to talk about. */
export const INTEREST_LABEL: Record<DealerService, string> = {
  financiacion: "Financiar una parte",
  toma_usado: "Entregar mi usado",
  cuotas_sin_interes: "Pagar en cuotas sin interés",
  garantia: "La garantía",
  transferencia_incluida: "La transferencia incluida",
};

/** In /agencia/consultas: what the buyer ticked, said to the agency. */
export const INTEREST_AGENCY_LABEL: Record<DealerService, string> = {
  financiacion: "financiar una parte",
  toma_usado: "entregar su usado",
  cuotas_sin_interes: "cuotas sin interés",
  garantia: "la garantía",
  transferencia_incluida: "la transferencia incluida",
};

export const SERVICES_COPY = {
  /** /agencia/datos */
  sectionTitle: "Lo que ofrecés",
  sectionHint: "Lo mostramos en la ficha de cada auto tuyo, junto a «Quiero que me contacten», y en los avisos por email. Marcá solo lo que ofrecés hoy.",
  noteLabel: "Aclaración (opcional)",
  notePlaceholder: "Por ejemplo: financiamos hasta la mitad",
  noteHint: "Hasta 120 letras. Se ve tal cual la escribís.",
  save: "Guardar servicios",
  saved: "Listo, ya se ve en tus autos.",
  /** The listing page, above the list. */
  offers: (dealer: string) => `${dealer} ofrece`,
  /** The contact form. */
  interestsLegend: "¿Qué te interesa? (opcional)",
  /** /agencia/consultas */
  interestsLine: "Le interesa",
} as const;

export const SERVICE_NOTE_MAX = 120;

export function isDealerService(value: unknown): value is DealerService {
  return typeof value === "string" && (DEALER_SERVICE_CODES as readonly string[]).includes(value);
}

/** Known codes only, once each, in the list's order (as the database keeps them). */
export function dealerServices(raw: unknown): DealerService[] {
  const seen = new Set(Array.isArray(raw) ? raw.filter(isDealerService) : []);
  return DEALER_SERVICE_CODES.filter((c) => seen.has(c));
}

/** The note as the agency typed it, trimmed; null when blank or not a string. */
export function serviceNote(raw: unknown): string | null {
  return typeof raw === "string" && raw.trim() ? raw.trim().slice(0, SERVICE_NOTE_MAX) : null;
}

/** «Le interesa: entregar su usado y la garantía.» for the agency's inbox; null with none. */
export function interestsText(raw: unknown): string | null {
  const labels = dealerServices(raw).map((c) => INTEREST_AGENCY_LABEL[c]);
  if (!labels.length) return null;
  const list = labels.length === 1 ? labels[0] : `${labels.slice(0, -1).join(", ")} y ${labels[labels.length - 1]}`;
  return `${SERVICES_COPY.interestsLine}: ${list}.`;
}
