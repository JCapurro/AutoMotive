import { describe, expect, it, vi } from "vitest";

// The link preview (WhatsApp, X) reads og:* and twitter:*: without them the
// layout's site-wide title showed for /planes.
vi.mock("server-only", () => ({}));
vi.mock("@/lib/auth", () => ({ currentUser: vi.fn() }));
vi.mock("@/lib/config", () => ({ webConfig: vi.fn() }));

import { metadata } from "@/app/planes/page";

describe("/planes", () => {
  it("shares the page's own title and description, with the site's picture", () => {
    const { title, description } = metadata;
    expect(title).toBe("Planes");
    expect(description).toMatch(/^Compará la prueba gratis/);
    expect(metadata.openGraph).toMatchObject({
      type: "website", locale: "es_AR", siteName: "eseauto.com.ar", title, description, url: "/planes", images: ["/opengraph-image"],
    });
    expect(metadata.twitter).toMatchObject({ card: "summary_large_image", title, description });
  });
});
