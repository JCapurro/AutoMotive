import type { ReactNode } from "react";
import { prerender } from "react-dom/static";

/**
 * renderToStaticMarkup for trees with async server components (SiteHeader
 * reads the config since the «¿Está bien de precio?» link): the legacy
 * renderer throws «A component suspended…» on them. Same markup, without the
 * `<!-- -->` separators the streaming renderer puts between text nodes.
 */
export async function renderStatic(node: ReactNode): Promise<string> {
  const { prelude } = await prerender(node);
  const html = await new Response(prelude).text();
  return html.replaceAll("<!-- -->", "");
}
