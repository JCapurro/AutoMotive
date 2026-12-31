import { createElement } from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
vi.mock("@/lib/price-lookup-server", () => ({ priceLookupOn: vi.fn(async () => false) }));
vi.mock("@/lib/model-finder-server", () => ({ modelFinderOn: vi.fn(async () => false) }));

import { SiteFooter } from "@/components/site-footer";
import { SiteHeader } from "@/components/site-header";
import { copyProblem, GUIDE_COPY, guideForListing } from "@/lib/guides";
import { modelFinderOn } from "@/lib/model-finder-server";
import { priceLookupOn } from "@/lib/price-lookup-server";
import { renderStatic } from "@/lib/test-utils/render";

const index = [
  { make: "Ford", model: "Focus", slugMake: "ford", slugModel: "focus", updatedAt: "2026-11-01T00:00:00Z" },
  { make: "Volkswagen", model: "Gol Trend", slugMake: "volkswagen", slugModel: "gol-trend", updatedAt: "2026-11-01T00:00:00Z" },
];

describe("guideForListing (the ficha's «Ver la guía del …»)", () => {
  it("finds the published model by make and catalog model, ignoring case and spaces", () => {
    expect(guideForListing(index, "FORD", " focus ")?.slugModel).toBe("focus");
    expect(guideForListing(index, "volkswagen", "Gol Trend")?.slugModel).toBe("gol-trend");
  });

  it("is null without a published guide, a make or a model", () => {
    expect(guideForListing(index, "Ford", "Fiesta")).toBeNull();
    expect(guideForListing(index, "Chevrolet", "Focus")).toBeNull();
    expect(guideForListing(index, null, "Focus")).toBeNull();
    expect(guideForListing(index, "Ford", "")).toBeNull();
    expect(guideForListing([], "Ford", "Focus")).toBeNull();
  });

  it("the link's text is clean copy", () => {
    expect(copyProblem(GUIDE_COPY.listingLink)).toBeNull();
    expect(GUIDE_COPY.listingLink.replace("{name}", "Ford Focus")).toBe("Ver la guía del Ford Focus");
  });
});

describe("«Guías» in the public header and footer", () => {
  it("the header links to /guias next to Inicio and Planes, current on the guides' pages", async () => {
    const home = await renderStatic(createElement(SiteHeader, { signedIn: false, page: "home" }));
    expect(home).toMatch(/<a[^>]*href="\/guias"[^>]*>Guías<\/a>/);
    expect(home).not.toMatch(/<a aria-current="page"[^>]*href="\/guias"/);
    const guides = await renderStatic(createElement(SiteHeader, { signedIn: false, page: "guias" }));
    expect(guides).toMatch(/<a aria-current="page"[^>]*href="\/guias">Guías<\/a>/);
    expect(guides.indexOf(">Planes<")).toBeLessThan(guides.indexOf(">Guías<"));
    expect(guides).not.toContain('href="/precio"');
  });

  it("links to /precio and the seller's page only while price_lookup is on", async () => {
    vi.mocked(priceLookupOn).mockResolvedValueOnce(true);
    const html = await renderStatic(createElement(SiteHeader, { signedIn: false, page: "vender" }));
    expect(html).toMatch(/<button[^>]*aria-expanded="false"[^>]*>Herramientas/);
    expect(html).toMatch(/<a[^>]*href="\/precio"[^>]*>.*¿Está bien de precio\?/);
    expect(html).toMatch(/<a[^>]*aria-current="page"[^>]*href="\/a-cuanto-publico-mi-auto"|<a[^>]*href="\/a-cuanto-publico-mi-auto"[^>]*aria-current="page"/);
    const off = await renderStatic(createElement(SiteHeader, { signedIn: false, page: "home" }));
    expect(off).not.toContain("/a-cuanto-publico-mi-auto");
  });

  it("with every tool on they go under «Herramientas», each link in the page's HTML", async () => {
    vi.mocked(priceLookupOn).mockResolvedValueOnce(true);
    vi.mocked(modelFinderOn).mockResolvedValueOnce(true);
    const html = await renderStatic(createElement(SiteHeader, { signedIn: false, page: "elegir" }));
    expect(html).toMatch(/<button[^>]*aria-expanded="false"[^>]*>Herramientas/);
    expect(html).toMatch(/<a[^>]*href="\/precio"[^>]*>.*¿Está bien de precio\?/);
    expect(html).toMatch(/<a[^>]*aria-current="page"[^>]*href="\/elegir"|<a[^>]*href="\/elegir"[^>]*aria-current="page"/);
    // The row itself keeps three links.
    expect(html).not.toMatch(/<a[^>]*href="\/precio"[^>]*>¿Está bien de precio\?<\/a>/);
  });

  it("the assistant alone keeps its own link in the row", async () => {
    vi.mocked(modelFinderOn).mockResolvedValueOnce(true);
    const html = await renderStatic(createElement(SiteHeader, { signedIn: false, page: "home" }));
    expect(html).toMatch(/<a[^>]*href="\/elegir"[^>]*>¿Qué auto me conviene\?<\/a>/);
    expect(html).not.toContain("Herramientas");
  });

  it("the footer links to /guias with the legal links", async () => {
    const html = await renderStatic(createElement(SiteFooter));
    expect(html).toMatch(/<a[^>]*href="\/guias"[^>]*>Guías<\/a>/);
    expect(html).toContain('href="/privacidad"');
  });
});
