import type { Metadata } from "next";
import { describe, expect, it, vi } from "vitest";

// The link preview (WhatsApp, X) reads og:* and twitter:*: without them these
// pages showed the layout's site-wide title.
vi.mock("server-only", () => ({}));
vi.mock("@/lib/config", () => ({ webConfig: vi.fn() }));
vi.mock("@/lib/sell-intent-server", () => ({ currentAnswer: vi.fn(), resolveViewer: vi.fn() }));

import { metadata as bot } from "@/app/bot/page";
import { metadata as login } from "@/app/login/page";
import { metadata as privacy } from "@/app/privacidad/page";
import { metadata as terms } from "@/app/terminos/page";
import { metadata as sellIntent } from "@/app/vender-mi-auto/page";
import { sharePreview } from "@/lib/share-preview";

const pages: [string, Metadata][] = [
  ["/bot", bot], ["/login", login], ["/privacidad", privacy], ["/terminos", terms], ["/vender-mi-auto", sellIntent],
];

describe("each public page shares its own title", () => {
  it.each(pages)("%s", (path, meta) => {
    expect(typeof meta.title).toBe("string");
    expect(meta.openGraph).toMatchObject({
      type: "website", locale: "es_AR", siteName: "eseauto.com.ar", title: meta.title, url: path, images: ["/opengraph-image"],
    });
    expect(meta.twitter).toMatchObject({ card: "summary_large_image", title: meta.title });
    // No new copy: the preview's description is the page's own, or none (Next then uses the page's meta description).
    expect(meta.openGraph?.description).toBe(meta.description ?? undefined);
    expect(meta.twitter?.description).toBe(meta.description ?? undefined);
  });
});

describe("sharePreview", () => {
  it("leaves the description out when the page has none", () => {
    const { openGraph, twitter } = sharePreview({ title: "Ingresar", path: "/login" });
    expect(openGraph).not.toHaveProperty("description");
    expect(twitter).not.toHaveProperty("description");
  });
});
