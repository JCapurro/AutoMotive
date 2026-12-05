import type { Metadata } from "next";

/**
 * og:* and twitter:* for a public page, so a shared link (WhatsApp, X) shows
 * the page's own title instead of the layout's site-wide one. A page's own
 * openGraph drops the layout's picture, so the site's one is named again.
 * Without a description, Next fills og:description and twitter:description
 * with the page's description (the layout's, when the page has none).
 */
export function sharePreview(page: { title: string; path: string; description?: string }): Pick<Metadata, "openGraph" | "twitter"> {
  const { title, path, description } = page;
  return {
    openGraph: {
      type: "website", locale: "es_AR", siteName: "eseauto.com.ar", title, url: path, images: ["/opengraph-image"],
      ...(description ? { description } : {}),
    },
    twitter: { card: "summary_large_image", title, ...(description ? { description } : {}) },
  };
}
