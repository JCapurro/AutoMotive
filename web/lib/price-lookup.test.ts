import { describe, expect, it } from "vitest";

import { PRICE_LOOKUP_CONFIG_MESSAGE, validateConfigChange } from "@/lib/admin-config";
import { PRICE_CHECK_FORBIDDEN } from "@/lib/price-check";
import { offersForm, parseManualCar, parsePastedLink, PRICE_LOOKUP_COPY, priceLookupConfig } from "@/lib/price-lookup";

const AD = "https://auto.mercadolibre.com.ar/MLA-1436925521-volkswagen-golf-_JM";

describe("price_lookup switch", () => {
  it("is off without the row, and has its defaults", () => {
    expect(priceLookupConfig(undefined)).toEqual({ enabled: false, perIpHour: 20, perDay: 1000 });
    expect(priceLookupConfig({ enabled: "yes", per_ip_hour: -1, per_day: 5 })).toEqual({ enabled: false, perIpHour: 20, perDay: 5 });
    expect(priceLookupConfig({ enabled: true }).enabled).toBe(true);
  });

  it("is validated in /admin", () => {
    const current = { enabled: false, per_ip_hour: 20, per_day: 1000, ml_per_day: 200 };
    expect(validateConfigChange("price_lookup", { ...current, enabled: true }, current)).toBeNull();
    expect(validateConfigChange("price_lookup", { ...current, ml_per_day: -1 }, current)).toBe(PRICE_LOOKUP_CONFIG_MESSAGE);
  });
});

describe("a pasted link", () => {
  it("reads the ad's id of a Mercado Libre link, without its query", () => {
    expect(parsePastedLink(`${AD}?utm_source=x#polycard`)).toEqual({ kind: "mercadolibre", externalId: "MLA1436925521", url: AD });
    expect(parsePastedLink(`Mirá este auto: ${AD} está bueno`)).toMatchObject({ kind: "mercadolibre", externalId: "MLA1436925521" });
    expect(parsePastedLink("auto.mercadolibre.com.ar/MLA-1436925521-golf-_JM")).toMatchObject({ kind: "mercadolibre" });
  });

  it("rebuilds the URL for the other Mercado Libre hosts", () => {
    expect(parsePastedLink("https://articulo.mercadolibre.com.ar/MLA-1436925521-golf")).toEqual({
      kind: "mercadolibre", externalId: "MLA1436925521", url: "https://auto.mercadolibre.com.ar/MLA-1436925521-_JM",
    });
  });

  it("never takes a catalog's product id for an ad's", () => {
    expect(parsePastedLink("https://www.mercadolibre.com.ar/volkswagen-golf/p/MLA12345678")).toEqual({ kind: "catalog" });
    expect(parsePastedLink("https://www.mercadolibre.com.ar/golf/up/MLAU123456789")).toEqual({ kind: "catalog" });
    expect(parsePastedLink("https://www.mercadolibre.com.ar/golf/p/MLA12345678?wid=MLA1436925521")).toMatchObject({ externalId: "MLA1436925521" });
    expect(parsePastedLink("https://www.mercadolibre.com.ar/golf/p/MLA12345678#pdp_filters=item_id%3AMLA1436925521")).toMatchObject({ externalId: "MLA1436925521" });
  });

  it("knows a search page or a motorbike isn't a car's ad", () => {
    expect(parsePastedLink("https://autos.mercadolibre.com.ar/volkswagen/golf/").kind).toBe("not_ad");
    expect(parsePastedLink("https://moto.mercadolibre.com.ar/MLA-1436925521-honda").kind).toBe("not_ad");
    expect(parsePastedLink("https://www.kavak.com/").kind).toBe("not_ad");
  });

  it("finds the key of the other sources", () => {
    expect(parsePastedLink("https://m.facebook.com/marketplace/item/123456789/?ref=share")).toMatchObject({ kind: "source", sources: ["facebook"], externalId: "123456789", facebook: true });
    expect(parsePastedLink("https://www.facebook.com/share/abc123/")).toMatchObject({ sources: [], facebook: true });
    expect(parsePastedLink("https://www.instagram.com/p/AbC_1-2/")).toMatchObject({ sources: ["onlycarsusados", "sc_clasificados"], externalId: "AbC_1-2" });
    expect(parsePastedLink("https://www.kavak.com/ar/venta/ford-fiesta-2017/?id=1")).toMatchObject({ sources: ["kavak"], externalId: null, urlKey: "kavak.com/ar/venta/ford-fiesta-2017" });
    expect(parsePastedLink("https://usadossantafe.com.ar/aviso/4512")).toMatchObject({ externalId: "4512" });
    expect(parsePastedLink("https://www.rosariogarage.com/index.php?action=carShow&itmId=998877")).toMatchObject({ externalId: "998877" });
    expect(parsePastedLink("https://autocity.com.ar/?p=55")).toMatchObject({ externalId: "55" });
  });

  it("says when it is another site or no link at all", () => {
    expect(parsePastedLink("https://example.com/auto/1").kind).toBe("other");
    expect(parsePastedLink("https://mercadolibre.com.ar.evil.test/MLA-1436925521").kind).toBe("other");
    expect(parsePastedLink("un golf 2017").kind).toBe("invalid");
    expect(parsePastedLink("").kind).toBe("invalid");
  });
});

describe("a car typed by hand", () => {
  const input = { make: " Volkswagen ", model: "Golf", year: "2017", km: "105.000", price: "USD 14.900", currency: "USD" };

  it("reads numbers as people write them", () => {
    expect(parseManualCar(input, 2026)).toEqual({ car: { make: "Volkswagen", model: "Golf", year: 2017, km: 105000, price: 14900, currency: "USD" } });
    expect(parseManualCar({ ...input, km: "", price: "$ 21.000.000", currency: "ARS" }, 2026)).toMatchObject({ car: { km: null, price: 21000000, currency: "ARS" } });
  });

  it("names the first field it can't read", () => {
    for (const [field, value] of [["make", ""], ["model", "x".repeat(41)], ["year", "17"], ["year", "2030"], ["km", "mucho"], ["price", "14,9 mil"], ["price", "12"]] as const) {
      expect(parseManualCar({ ...input, [field]: value }, 2026), `${field}=${value}`).toEqual({ field });
    }
  });
});

describe("the texts", () => {
  it("never judge a price (§7)", () => {
    const text = JSON.stringify(PRICE_LOOKUP_COPY).toLowerCase();
    for (const word of PRICE_CHECK_FORBIDDEN) expect(text, word).not.toMatch(new RegExp(`(^|[^\\p{L}])${word}([^\\p{L}]|$)`, "u"));
  });

  it("offer the form where it is a way on", () => {
    expect(offersForm("facebook")).toBe(true);
    expect(offersForm("paused")).toBe(true);
    expect(offersForm("gone")).toBe(false);
  });
});
