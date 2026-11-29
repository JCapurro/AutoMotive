/**
 * /r/<notification_id> (sección 7.3): every link of an alert goes through it.
 *
 *   /r/<id>?to=listing         → the listing at its source
 *   /r/<id>?to=detail          → the listing's page in Ese Auto
 *   /r/<id>?to=…&l=<listing>   → one item of a digest
 *   /r/<id>?to=pass&p=<piece>  → the 7-day pass's checkout (oferta en el momento:
 *                                the email's button or the interstitial's)
 *
 * A click is recorded with public.track_notification_click (clicked_at, and
 * opened_at the first time, plus an alert_clicked event). Link-preview
 * crawlers (Telegram fetches the first link of a message) and HEAD requests
 * are redirected without counting.
 */

/**
 * The 7-day pass's checkout (docs/PAGO_CON_CODIGO.md): an email-only account
 * proves its inbox with a code (the login asks it when there is no session)
 * and goes on to Mercado Pago; an account with a password and no plan lands
 * on the plans page with the pass chosen.
 */
export const PASS_CHECKOUT = `/app/cuenta?${new URLSearchParams({ next: "/app/pro?plan=pass_7" })}`;

const PREVIEW_BOTS =
  /telegrambot|twitterbot|facebookexternalhit|slackbot|whatsapp|discordbot|googlebot|bingbot|linkedinbot|preview/i;

export function isPreview(userAgent: string | null | undefined): boolean {
  return Boolean(userAgent && PREVIEW_BOTS.test(userAgent));
}

export type ClickTarget = "listing" | "detail" | "pass";
/** Where a pass button was (oferta en el momento); the card's lives on the detail page, not here. */
export type OfferLinkPiece = "email" | "interstitial";

export function parseClick(notificationId: string, search: URLSearchParams) {
  if (!/^\d+$/.test(notificationId)) return null;
  const raw = search.get("to");
  const to: ClickTarget = raw === "detail" || raw === "pass" ? raw : "listing";
  const l = search.get("l");
  const click = { notificationId: Number(notificationId), to, listingId: l && /^\d+$/.test(l) ? Number(l) : null };
  if (to !== "pass") return click;
  const piece: OfferLinkPiece = search.get("p") === "interstitial" ? "interstitial" : "email";
  return { ...click, piece };
}

/** Where a click lands: the source's URL, or the detail page (which knows the alert it came from). */
export function destination(
  to: ClickTarget,
  row: { listing_id: number; url: string },
  notificationId: number,
): string {
  if (to === "pass") return PASS_CHECKOUT;
  return to === "detail" ? `/app/listings/${row.listing_id}?n=${notificationId}` : row.url;
}
