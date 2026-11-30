/**
 * Oferta en el momento (docs/superpowers/specs/2026-11-29-oferta-en-el-momento-design.md,
 * aprobada por Juan el 29/11/2026). The pass offer goes to where the person
 * is once an alert reached them, in three pieces, each behind its own switch
 * in app_config.in_moment_offer (all off by default):
 *
 *   email         the worker's line under the car of a match alert (worker/notifications);
 *   interstitial  /r/<id> for an email-only account without a session: the car,
 *                 «Ver en <fuente>» and the pass, instead of going straight to the source;
 *   detail_card   a small card on the listing page reached from an alert (?n=),
 *                 once per day and account, dismissible.
 *
 * public.in_moment_offer(user, piece) decides who gets a piece (the switch,
 * the free plan, the email's 2nd alert, the card's once a day) and gives the
 * 7-day pass's price from app_config.pro_offer. Copy: short, positive, what
 * the pass gives, one line (Juan, 21/11).
 */
import { planPrice } from "@/lib/pro";

export const IN_MOMENT_PIECES = ["email", "interstitial", "detail_card"] as const;
export type InMomentPiece = (typeof IN_MOMENT_PIECES)[number];
export function isInMomentPiece(value: unknown): value is InMomentPiece {
  return typeof value === "string" && (IN_MOMENT_PIECES as readonly string[]).includes(value);
}

/** The events that measure it, each with props.piece. */
export const IN_MOMENT_EVENTS = {
  viewed: "in_moment_offer_viewed",
  clicked: "in_moment_offer_clicked",
  dismissed: "in_moment_offer_dismissed",
} as const;

export type InMomentSwitches = Record<InMomentPiece, boolean>;
/** app_config.in_moment_offer: each switch on only when explicitly true (no row, all off). */
export function inMomentSwitches(raw: unknown): InMomentSwitches {
  const value = raw && typeof raw === "object" ? raw as Record<string, unknown> : {};
  return { email: value.email === true, interstitial: value.interstitial === true, detail_card: value.detail_card === true };
}

export type InMomentOffer = { plan: "pass_7"; amount: number; currency: "ARS"; days: number };

/** public.in_moment_offer's answer, or null (not for this account, or not usable). */
export function parseInMomentOffer(raw: unknown): InMomentOffer | null {
  if (!raw || typeof raw !== "object") return null;
  const value = raw as Record<string, unknown>;
  const amount = Number(value.amount);
  const days = Number(value.days);
  if (value.plan !== "pass_7" || value.currency !== "ARS") return null;
  if (!Number.isFinite(amount) || amount <= 0 || !Number.isInteger(days) || days <= 0) return null;
  return { plan: "pass_7", amount, currency: "ARS", days };
}

/** «$ 5.000», as the plans page writes it. */
export function offerPrice(offer: InMomentOffer): string {
  return planPrice(offer.amount);
}

// Pieza B: the interstitial.
export const INTERSTITIAL_PASS_BUTTON = "Seguir recibiendo con el pase";
export function interstitialExitLabel(source: string | null): string {
  return source ? `Ver en ${source}` : "Ver la publicación";
}
export function interstitialPassNote(offer: InMomentOffer): string {
  return `${offer.days} días por ${offerPrice(offer)}, pago único. Te avisamos de cada auto nuevo.`;
}

// Pieza C: the card on the listing page.
export const CARD_TEXT = "Este lo encontramos para vos. Con el pase seguís recibiendo los nuevos.";
export function cardButton(offer: InMomentOffer): string {
  return `Activar por ${offerPrice(offer)}`;
}
export const CARD_CLOSE = "Cerrar";
