/**
 * Oferta en el momento, pieza B: the page /r/<id> shows an email-only account
 * without a session, instead of sending it straight to the source. A plain,
 * self-contained HTML page (no app shell, no scripts, no tracking pixels):
 * the car as the alert email already showed it, «Ver en <fuente>» and the pass.
 *
 * Nothing of the account is here: no email, no search name, no plan. A
 * forwarded alert shows the public listing and the verdict its email carried,
 * and both buttons go through /r/<id>, which never opens a session.
 */
import { LEVEL, type Level } from "@/lib/copy";
import { km, money, vehicle } from "@/lib/format";
import {
  type InMomentOffer,
  INTERSTITIAL_PASS_BUTTON,
  interstitialExitLabel,
  interstitialPassNote,
} from "@/lib/in-moment-offer";

export type InterstitialCar = {
  name: string;
  image: string | null;
  price: string | null;
  details: string[];
  verdict: string | null;
  /** The verdict is the opportunity's «X% debajo…»: it gets the highlight, as in the email. */
  highlight: boolean;
};

type PayloadListing = {
  make?: string | null; model?: string | null; trim?: string | null; year?: number | null; title?: string | null;
  price?: number | null; currency?: string | null; mileage_km?: number | null; location_text?: string | null;
  images?: unknown;
};
type PayloadMatch = { score?: number | null; level?: string | null; diff_pct?: number | null };

function firstUrl(images: unknown): string | null {
  if (!Array.isArray(images)) return null;
  for (const img of images) {
    const url = typeof img === "string" ? img : img && typeof img === "object" && "url" in img ? String((img as { url: unknown }).url) : null;
    if (url && /^https:\/\//.test(url)) return url;
  }
  return null;
}

/** The verdict the alert email carried: the opportunity's gap, or the match's level and score. */
export function alertVerdict(kind: string, match: PayloadMatch | null | undefined): { text: string; highlight: boolean } | null {
  if (!match) return null;
  const diff = typeof match.diff_pct === "number" && Number.isFinite(match.diff_pct) ? Math.round(match.diff_pct) : 0;
  if (kind === "opportunity" && diff > 0) return { text: `${diff}% debajo de publicaciones comparables`, highlight: true };
  const level = match.level && match.level in LEVEL ? LEVEL[match.level as Level].label : null;
  if (!level) return null;
  const score = typeof match.score === "number" && Number.isFinite(match.score) ? ` · ${Math.round(match.score)}/100` : "";
  return { text: `${level}${score}`, highlight: false };
}

/** The car from the alert's payload (what the email showed), never the account's data. */
export function interstitialCar(kind: string, payload: unknown, listingId: number): InterstitialCar | null {
  const p = (payload && typeof payload === "object" ? payload : {}) as {
    listing?: PayloadListing; match?: PayloadMatch; items?: { listing_id?: number; listing?: PayloadListing; match?: PayloadMatch }[];
  };
  // A digest's item, or the alert's own car.
  const item = Array.isArray(p.items) ? p.items.find((i) => Number(i?.listing_id) === listingId) : undefined;
  const listing = item?.listing ?? p.listing;
  if (!listing) return null;
  const verdict = alertVerdict(kind, item?.match ?? p.match);
  return {
    name: vehicle(listing),
    image: firstUrl(listing.images),
    price: listing.price != null ? money(listing.price, listing.currency) : null,
    details: [km(listing.mileage_km), listing.location_text?.trim() || null].filter((x): x is string => Boolean(x)),
    verdict: verdict?.text ?? null,
    highlight: verdict?.highlight ?? false,
  };
}

function esc(value: string): string {
  return value.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

const INK = "#14213d";
const MUTED = "#4e5a73";
const BORDER = "#d8dde6";
const PANEL = "#f1f3f7";
const YELLOW = "#ffe14d";

export function interstitialHtml({ car, source, exitHref, passHref, offer }: {
  car: InterstitialCar; source: string | null; exitHref: string; passHref: string; offer: InMomentOffer;
}): string {
  const photo = car.image
    ? `<img src="${esc(car.image)}" alt="${esc(car.name)}" referrerpolicy="no-referrer" class="photo">`
    : "";
  const details = car.details.length ? `<p class="details">${esc(car.details.join(" · "))}</p>` : "";
  const verdict = car.verdict ? `<p class="verdict${car.highlight ? " hl" : ""}">${esc(car.verdict)}</p>` : "";
  const price = car.price
    ? `<p class="price">${esc(car.price)}</p><p class="small">Precio publicado</p>`
    : "";
  return `<!doctype html>
<html lang="es-AR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<meta name="referrer" content="no-referrer">
<title>${esc(car.name)} · Ese Auto</title>
<style>
*{box-sizing:border-box}
html{color-scheme:light}
body{margin:0;background:${PANEL};color:${INK};font-family:Arial,Helvetica,sans-serif;-webkit-text-size-adjust:100%}
.bar{height:5px;background:${YELLOW}}
.wrap{max-width:520px;margin:0 auto;padding:16px 16px 32px}
.brand{font-size:20px;font-weight:bold;letter-spacing:-.5px;margin:4px 0 14px}
.card{background:#fff;border:1px solid ${BORDER};border-radius:10px;overflow:hidden}
.photo{display:block;width:100%;aspect-ratio:4/3;object-fit:cover;background:${PANEL}}
.body{padding:18px 18px 20px}
h1{margin:0;font-size:23px;line-height:29px}
.details{margin:6px 0 0;font-size:14px;line-height:21px;color:${MUTED}}
.price{margin:14px 0 0;font-size:30px;line-height:36px;font-weight:bold}
.small{margin:0;font-size:11px;line-height:17px;color:${MUTED}}
.verdict{margin:12px 0 0;font-size:14px;line-height:21px;color:${MUTED}}
.verdict.hl{padding:9px 12px;background:${YELLOW};color:${INK};font-weight:bold;border-radius:4px}
.btn{display:block;margin-top:14px;padding:15px 16px;border-radius:6px;text-align:center;font-size:16px;line-height:22px;font-weight:bold;text-decoration:none}
.btn:focus-visible{outline:3px solid ${INK};outline-offset:2px}
.exit{margin-top:20px;background:${INK};color:#fff}
.pass{background:${YELLOW};color:${INK}}
.note{margin:8px 0 0;font-size:13px;line-height:19px;color:${MUTED};text-align:center}
@media (min-width:768px){.wrap{padding-top:40px}}
</style>
</head>
<body>
<div class="bar"></div>
<main class="wrap">
<p class="brand">Ese Auto</p>
<article class="card">
${photo}
<div class="body">
<h1>${esc(car.name)}</h1>
${details}
${price}
${verdict}
<a class="btn exit" href="${esc(exitHref)}" rel="noreferrer">${esc(interstitialExitLabel(source))} &rarr;</a>
<a class="btn pass" href="${esc(passHref)}">${esc(INTERSTITIAL_PASS_BUTTON)}</a>
<p class="note">${esc(interstitialPassNote(offer))}</p>
</div>
</article>
</main>
</body>
</html>`;
}
