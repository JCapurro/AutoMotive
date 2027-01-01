/**
 * A guide's address and the trail it leaves. Apart from lib/guides.ts (which
 * re-exports the slugs): the browser only needs this, without zod or the copy lint.
 */
export const SLUG_PATTERN = /^[a-z0-9]+(-[a-z0-9]+)*$/;
export function isSlug(value: unknown): value is string {
  return typeof value === "string" && value.length <= 80 && SLUG_PATTERN.test(value);
}

/**
 * «Crear mi búsqueda» in a guide leaves this cookie for a day (the guide's two
 * slugs): the search it leads to, saved on another page, is logged as
 * guide_search_created. Like /elegir's (lib/model-finder.ts), but not left when
 * the visitor rejected the measurement cookies.
 */
export const GUIDE_COOKIE = "ea_guide";
export const GUIDE_COOKIE_MAX_AGE = 24 * 60 * 60;

export function guideCookieValue(slugMake: string, slugModel: string): string {
  return `${slugMake}.${slugModel}`;
}

export function parseGuideCookie(value: string | undefined): { slugMake: string; slugModel: string } | null {
  const [slugMake, slugModel, ...rest] = (value ?? "").split(".");
  return isSlug(slugMake) && isSlug(slugModel) && rest.length === 0 ? { slugMake, slugModel } : null;
}
