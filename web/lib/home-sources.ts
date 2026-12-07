/**
 * The sources the home names («Cómo funciona», the FAQ and its FAQPage),
 * from public.sources as it stands (lib/active-sources.ts), so the page never
 * names fewer or other portals than the ones being read. Pure.
 */

/** Up to this many are named one by one; past it, the first ones and «y N sitios más». */
export const SOURCES_NAMED = 5;

export type SourcesCopy = {
  /** «Cómo funciona», step 2. Empty: no chips. */
  chips: string[];
  /** The FAQ's «¿De dónde salen los autos?». */
  answer: string;
};

const list = (items: string[]) => (items.length > 1 ? `${items.slice(0, -1).join(", ")} y ${items[items.length - 1]}` : items[0]);
const CADENCE = "Cada cuánto revisamos cada portal depende del portal.";

/**
 * `names` in priority order (the most read first). A list one longer than
 * SOURCES_NAMED is named whole («y 1 sitio más» says less than the name).
 * Unknown (null, unreadable): no names at all, rather than a list that may be wrong.
 */
export function sourcesCopy(names: string[] | null): SourcesCopy {
  const all = [...new Set((names ?? []).map((n) => n.trim()).filter(Boolean))];
  if (!all.length) return { chips: [], answer: `De las publicaciones de portales y sitios de autos usados. ${CADENCE}` };
  if (all.length <= SOURCES_NAMED + 1) return { chips: all, answer: `De las publicaciones de ${list(all)}. ${CADENCE}` };
  const named = all.slice(0, SOURCES_NAMED);
  const rest = all.length - named.length;
  return {
    chips: [...named, `y ${rest} más`],
    answer: `De las publicaciones de ${named.join(", ")} y ${rest} sitios más. ${CADENCE}`,
  };
}
