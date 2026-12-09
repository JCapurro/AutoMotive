/**
 * Meta Pixel (ads attribution). Empty id = no pixel: local and e2e runs stay
 * out of the ads data. Shared by the browser component and the server queue.
 */
export const metaPixelId = process.env.NEXT_PUBLIC_META_PIXEL_ID ?? "";

/** Cookie the server fills with events the browser fires on its next tick (see queuePixel). */
export const PIXEL_QUEUE_COOKIE = "px_q";

/**
 * The visitor's answer to the cookie banner: "granted" or "denied". A cookie,
 * not localStorage, so the server can respect it (Conversions API, see
 * lib/meta-capi.ts). Meta, GA4 and Clarity all read it.
 */
export const CONSENT_COOKIE = "ads_consent";

/**
 * Consent is granted by default: no answer yet counts as "granted", and only
 * "Rechazar" (ads_consent=denied) turns Meta, GA4 and Clarity off. Takes
 * document.cookie (the server side, lib/meta-capi.ts, checks the same value).
 */
export function trackingAllowed(cookie: string): boolean {
  return !cookie.split(";").some((c) => c.trim() === `${CONSENT_COOKIE}=denied`);
}

/**
 * Phones and short screens: there the floating banner covers the page's main
 * button («Crear mi búsqueda» on the home), so it waits for the first scroll.
 */
export const BANNER_WAITS_MEDIA = "(max-width: 639px), (max-height: 600px)";

/**
 * Whether the cookie banner is drawn. Until the visitor picks it's up, except
 * that on a screen that `waits` it appears once `revealed`: the visitor
 * scrolled, or the page can't scroll. `reopened`: "Cambiar preferencias de
 * cookies" asked for it.
 */
export function bannerShown(cookie: string, { reopened, waits, revealed }: { reopened: boolean; waits: boolean; revealed: boolean }): boolean {
  if (reopened) return true;
  if (cookie.split(";").some((c) => c.trim().startsWith(`${CONSENT_COOKIE}=`))) return false;
  return !waits || revealed;
}

/** A page no taller than the screen never fires a scroll: the banner can't wait for one there. */
export function pageScrolls(scrollHeight: number, viewportHeight: number): boolean {
  return scrollHeight > viewportHeight;
}

/**
 * Pages whose URL carries a secret: confirmation and reset links (/auth/…) and
 * the unsubscribe link (/baja?t=…). Meta, GA4 and Clarity never run there,
 * since all three report the page URL. Nor on /bot, read by site owners
 * about our crawler, not by buyers.
 */
export function untrackedPath(pathname: string): boolean {
  return pathname.startsWith("/auth/") || pathname === "/baja" || pathname === "/bot";
}

/** Standard events Meta optimizes on, plus our own (trackCustom). */
export type PixelEvent =
  | "PageView"
  | "Lead"
  | "CompleteRegistration"
  | "StartTrial"
  | "ViewContent"
  | "AddToWishlist"
  | "InitiateCheckout"
  | "Purchase"
  | "SearchCreated"
  | "ListingClick"
  | "PaywallViewed";

const STANDARD = new Set<PixelEvent>([
  "PageView",
  "Lead",
  "CompleteRegistration",
  "StartTrial",
  "ViewContent",
  "AddToWishlist",
  "InitiateCheckout",
  "Purchase",
]);

export type PixelParams = Record<string, string | number | string[] | undefined>;
export type QueuedPixel = { event: PixelEvent; params?: PixelParams; id?: string };

type Fbq = (...args: unknown[]) => void;

/**
 * Fires one event from the browser. `id` is the eventID Meta dedupes on, kept
 * stable (e.g. `purchase:<checkout id>`) so a later Conversions API copy of the
 * same event isn't counted twice.
 */
export function pixel(event: PixelEvent, params?: PixelParams, id?: string, tries = 10): void {
  if (typeof window === "undefined" || !metaPixelId) return;
  const fbq = (window as unknown as { fbq?: Fbq }).fbq;
  // Effects can run before the afterInteractive snippet defines fbq.
  if (!fbq) {
    if (tries > 0) window.setTimeout(() => pixel(event, params, id, tries - 1), 500);
    return;
  }
  fbq(STANDARD.has(event) ? "track" : "trackCustom", event, params ?? {}, id ? { eventID: id } : undefined);
}

/** Where the payment screen was seen: the trial offer's surfaces, or the free-limit popup. */
export type PaywallSurface = "sheet" | "strip" | "card" | "quota_popup";

/**
 * The person saw a payment screen (custom event, so ads can be read and
 * audiences built on it). Fired next to the Supabase `trial_offer_viewed` /
 * `quota_popup_viewed`, after the same once-per-tab dedupe; the eventID keeps
 * Meta from counting a repeat of the same surface and search twice.
 */
export function paywallPixel(surface: PaywallSurface, profileId: number): void {
  pixel("PaywallViewed", { content_name: surface }, `paywall:${surface}:${profileId}`);
}
