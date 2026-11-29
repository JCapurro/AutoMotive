import { describe, expect, it } from "vitest";

import { FORBIDDEN_TERMS } from "@/lib/copy";
import { alertVerdict, interstitialCar, interstitialHtml } from "@/lib/in-moment-interstitial";
import { CARD_TEXT, cardButton, inMomentSwitches, interstitialExitLabel, interstitialPassNote, parseInMomentOffer } from "@/lib/in-moment-offer";

const OFFER = { plan: "pass_7", amount: 5000, currency: "ARS", days: 7 } as const;
const PAYLOAD = {
  profile_name: "Búsqueda privada de Ana",
  listing: { make: "Ford", model: "Fiesta", trim: "Titanium", year: 2017, price: 11000, currency: "USD", mileage_km: 128000,
    location_text: "Palermo, CABA", images: ["https://http2.mlstatic.com/a.jpg", "https://http2.mlstatic.com/b.jpg"] },
  match: { score: 74, level: "good", diff_pct: 1.5 },
};

describe("oferta en el momento: switches and price", () => {
  it("every switch is off unless it is explicitly true", () => {
    expect(inMomentSwitches(null)).toEqual({ email: false, interstitial: false, detail_card: false });
    expect(inMomentSwitches({ email: "true", interstitial: true, detail_card: 1 })).toEqual({ email: false, interstitial: true, detail_card: false });
  });

  it("takes only a usable 7-day pass in pesos", () => {
    expect(parseInMomentOffer(OFFER)).toEqual(OFFER);
    for (const bad of [null, "/app/pro", {}, { ...OFFER, currency: "USD" }, { ...OFFER, plan: "pass_30" }, { ...OFFER, amount: 0 }, { ...OFFER, days: 1.5 }]) {
      expect(parseInMomentOffer(bad)).toBeNull();
    }
  });

  it("copy: short, positive, the price from the offer, no forbidden terms", () => {
    const offer = parseInMomentOffer({ ...OFFER, amount: 6500 })!;
    expect(cardButton(offer)).toMatch(/^Activar por \$\s?6\.500$/);
    expect(interstitialPassNote(offer)).toMatch(/^7 días por \$\s?6\.500, pago único\./);
    expect(interstitialExitLabel("Mercado Libre")).toBe("Ver en Mercado Libre");
    for (const text of [CARD_TEXT, cardButton(offer), interstitialPassNote(offer)]) {
      for (const term of FORBIDDEN_TERMS) expect(text.toLowerCase()).not.toContain(term);
    }
  });
});

describe("oferta en el momento: the interstitial", () => {
  it("carries the verdict the email had", () => {
    expect(alertVerdict("new_match", PAYLOAD.match)).toEqual({ text: "Buena coincidencia · 74/100", highlight: false });
    expect(alertVerdict("opportunity", { score: 88, level: "high", diff_pct: 8.4 })).toEqual({ text: "8% debajo de publicaciones comparables", highlight: true });
    expect(alertVerdict("new_match", null)).toBeNull();
  });

  it("shows the car of the alert, or of the digest's item", () => {
    expect(interstitialCar("new_match", PAYLOAD, 501)).toEqual({
      name: "Ford Fiesta Titanium 2017", image: "https://http2.mlstatic.com/a.jpg", price: "USD 11.000",
      details: ["128.000 km", "Palermo, CABA"], verdict: "Buena coincidencia · 74/100", highlight: false,
    });
    const digest = { items: [{ listing_id: 7, listing: { title: "Gol Trend", price: 5000, currency: "USD", images: ["http://insecure/x.jpg"] } }] };
    expect(interstitialCar("digest", digest, 7)).toMatchObject({ name: "Gol Trend", image: null });
    expect(interstitialCar("new_match", {}, 1)).toBeNull();
  });

  it("is public: nothing of the account, everything escaped, both buttons through /r", () => {
    const car = interstitialCar("new_match", { ...PAYLOAD, listing: { ...PAYLOAD.listing, trim: "<script>alert(1)</script>" } }, 501)!;
    const html = interstitialHtml({ car, source: "Mercado Libre", offer: OFFER, exitHref: "/r/42?to=listing", passHref: "/r/42?to=pass&p=interstitial" });
    expect(html).not.toContain("Búsqueda privada de Ana");
    expect(html).not.toContain("<script>");
    expect(html).toContain("&lt;script&gt;");
    expect(html).toContain('href="/r/42?to=listing"');
    expect(html).toContain('href="/r/42?to=pass&amp;p=interstitial"');
    expect(html).toContain("Ver en Mercado Libre");
    expect(html).toContain("Seguir recibiendo con el pase");
    expect(html).toContain('<meta name="robots" content="noindex, nofollow">');
  });
});
