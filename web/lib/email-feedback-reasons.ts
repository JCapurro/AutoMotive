/**
 * The reasons of the remarketing emails' links (docs/MAILS_DE_PLAN.md,
 * «Remarketing»): codes and labels are the worker's
 * (notifications/templates.py, FEEDBACK_REASONS). Pure: tests and pages import it.
 */
export const FEEDBACK_REASONS = {
  browsing: "Solo estaba mirando",
  missing_model: "No encontré mi modelo o versión",
  wrong_search: "La búsqueda que armaron no era lo que pedí",
  unclear: "No entendí qué hace Ese Auto",
  bought: "Ya compré un auto",
  other: "Otro motivo",
} as const;
export type FeedbackReason = keyof typeof FEEDBACK_REASONS;

export const FEEDBACK_COMMENT_MAX = 2000;
export const REMARKETING_KINDS = ["search_abandoned", "search_not_started", "search_feedback"];
/** «¿Encontraste tu …?» (reactivación, campaign 5): its «Ya compré» link opens this page with r=bought. */
export const BOUGHT_ASK_KIND = "winback_found";
/** The kinds whose sent emails link here. */
export const FEEDBACK_KINDS = [...REMARKETING_KINDS, BOUGHT_ASK_KIND];

export function feedbackReason(value: unknown): FeedbackReason | null {
  return typeof value === "string" && Object.hasOwn(FEEDBACK_REASONS, value) ? (value as FeedbackReason) : null;
}

export function feedbackEmailId(value: unknown): number | null {
  return typeof value === "string" && /^\d{1,15}$/.test(value) ? Number(value) : null;
}

export function feedbackComment(value: unknown): string | null {
  const text = typeof value === "string" ? value.trim().slice(0, FEEDBACK_COMMENT_MAX) : "";
  return text || null;
}

/** What the page asks: «¿Ya compraste?» for the reactivation email, «¿Qué te frenó?» for remarketing. */
export function feedbackCopy(kind: string): { title: string; description: string } {
  return kind === BOUGHT_ASK_KIND
    ? { title: "¿Ya compraste?", description: "Contanos cómo te fue. Si querés, sumá unas palabras." }
    : { title: "¿Qué te frenó?", description: "Elegí lo que más se acerque. Si querés, sumá unas palabras." };
}

/**
 * The thank-you page's ?listo=: "compro" after «¿Ya compraste?», which must not
 * invite that person to start a search; "1" after the remarketing question.
 */
export function feedbackDone(kind: string): "compro" | "1" {
  return kind === BOUGHT_ASK_KIND ? "compro" : "1";
}

/** The reason that comes marked: the link's, or «Ya compré» on the reactivation email. */
export function chosenReason(kind: string, value: unknown): FeedbackReason | null {
  return feedbackReason(value) ?? (kind === BOUGHT_ASK_KIND ? "bought" : null);
}

/** The reasons an email offers: wrong_search only after an assisted request (1A, or its follow-up). */
export function offeredReasons(kind: string, after: unknown): FeedbackReason[] {
  const asked = kind === "search_abandoned" || (kind === "search_feedback" && after === "search_abandoned");
  return (Object.keys(FEEDBACK_REASONS) as FeedbackReason[]).filter((r) => r !== "wrong_search" || asked);
}
