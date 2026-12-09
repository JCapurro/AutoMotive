import { ASSISTED_MAX_CHARS } from "@/lib/assisted-limits";

/** The destination travels through password login, Google and email confirmation. */
export function searchStartHref(signedIn: boolean, text = ""): string {
  const prompt = text.trim();
  const next = prompt
    ? `/app/searches/new?${new URLSearchParams({ prompt })}`
    : "/app/searches/new";
  if (signedIn) return next;
  return prompt ? `/login?${new URLSearchParams({ next })}` : "/login?next=/app/searches/new";
}

/**
 * `revisar=1` on the new search's address: the proposal is shown to confirm
 * instead of being saved at once (/elegir's «Buscar este»). Any other address
 * is returned as it came.
 */
export function reviewFirstHref(href: string): string {
  if (!href.startsWith("/app/searches/new?") || /[?&]revisar=/.test(href)) return href;
  return `${href}&revisar=1`;
}

export function searchIntentReview(value: string | string[] | undefined): boolean {
  return value === "1";
}

export function searchIntentPrompt(value: string | string[] | undefined): string {
  return typeof value === "string" && value.length <= ASSISTED_MAX_CHARS ? value.trim() : "";
}
