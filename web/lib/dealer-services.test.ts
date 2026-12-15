import { readFileSync } from "node:fs";
import path from "node:path";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { DealerServices } from "@/components/app/dealer-services";
import { forbiddenTermsIn } from "@/lib/copy";
import { leadErrorText, parseDealerCard } from "@/lib/dealer-contact";
import { DEFAULT_DEALER_PROGRAM, dealerErrorText, parseDealerProgram } from "@/lib/dealer-program";
import {
  DEALER_SERVICE_CODES, dealerServices, INTEREST_AGENCY_LABEL, INTEREST_LABEL, interestsText, SERVICE_AGENCY_LABEL, SERVICE_LABEL, serviceNote, SERVICES_COPY,
} from "@/lib/dealer-services";

const flat = (v: unknown): string[] =>
  typeof v === "string" ? [v] : typeof v === "function" ? [String((v as (s: string) => string)("La agencia"))] : v && typeof v === "object" ? Object.values(v).flatMap(flat) : [];

describe("AG-01: the agency's services", () => {
  it("is the closed list of public.dealer_service_codes(), in its order", () => {
    const sql = readFileSync(path.resolve(__dirname, "../../supabase/migrations/20270209120000_dealer_services.sql"), "utf-8");
    const codes = /array\[('financiacion'[^\]]*)\]::text\[\]/.exec(sql)?.[1].split(",").map((s) => s.trim().replace(/'/g, ""));
    expect(codes).toEqual([...DEALER_SERVICE_CODES]);
    const worker = readFileSync(path.resolve(__dirname, "../../worker/intelligence/copy.py"), "utf-8");
    for (const code of DEALER_SERVICE_CODES) expect(worker).toContain(`"${code}": "${SERVICE_LABEL[code]}"`);
  });

  it("has every label, short, prudent and with no rate or amount (Ese Auto only repeats what the agency says)", () => {
    const texts = [SERVICE_LABEL, SERVICE_AGENCY_LABEL, INTEREST_LABEL, INTEREST_AGENCY_LABEL, SERVICES_COPY].flatMap(flat);
    for (const map of [SERVICE_LABEL, SERVICE_AGENCY_LABEL, INTEREST_LABEL, INTEREST_AGENCY_LABEL]) expect(Object.keys(map)).toEqual([...DEALER_SERVICE_CODES]);
    for (const text of texts) {
      expect(forbiddenTermsIn(text), text).toEqual([]);
      expect(text, text).not.toMatch(/\d\s*%|\$|tasa|garantizad|aprobad|te damos|gratis/i);
      expect(text, text).not.toMatch(/\p{Extended_Pictographic}/u);
    }
    for (const label of Object.values(SERVICE_LABEL)) expect(label.length).toBeLessThanOrEqual(32);
  });

  it("keeps known codes once each, in the list's order", () => {
    expect(dealerServices(["garantia", "leasing", "financiacion", "garantia", 3])).toEqual(["financiacion", "garantia"]);
    expect(dealerServices(null)).toEqual([]);
    expect(dealerServices("garantia")).toEqual([]);
    expect(serviceNote("  Hasta la mitad financiada  ")).toBe("Hasta la mitad financiada");
    expect(serviceNote("   ")).toBeNull();
    expect(serviceNote(4)).toBeNull();
  });

  it("tells the agency what the buyer wants, in one sentence", () => {
    expect(interestsText(["garantia", "toma_usado"])).toBe("Le interesa: entregar su usado y la garantía.");
    expect(interestsText(["financiacion", "toma_usado", "cuotas_sin_interes"])).toBe("Le interesa: financiar una parte, entregar su usado y cuotas sin interés.");
    expect(interestsText(["financiacion"])).toBe("Le interesa: financiar una parte.");
    expect(interestsText([])).toBeNull();
    expect(interestsText(undefined)).toBeNull();
  });

  it("reads the card's services, and none when the switch is off (keys absent)", () => {
    const base = { dealer_id: 3, dealer_name: "TT Autos", badge: true, can_request: true };
    const on = parseDealerCard({ ...base, services: ["garantia", "financiacion", "x"], services_note: " Hasta 50 % financiado " });
    expect(on?.services).toEqual(["financiacion", "garantia"]);
    expect(on?.servicesNote).toBe("Hasta 50 % financiado");
    const off = parseDealerCard(base);
    expect([off?.services, off?.servicesNote]).toEqual([[], null]);
  });

  it("has the switch off by default, on only with true", () => {
    expect(DEFAULT_DEALER_PROGRAM.servicesEnabled).toBe(false);
    expect(parseDealerProgram({}).servicesEnabled).toBe(false);
    expect(parseDealerProgram({ services_enabled: "true" }).servicesEnabled).toBe(false);
    expect(parseDealerProgram({ services_enabled: true }).servicesEnabled).toBe(true);
  });

  it("puts the new RPC codes in words", () => {
    expect(leadErrorText("invalid_contact:interests")).toBe("Elegí entre lo que ofrece la agencia.");
    expect(dealerErrorText("services_off")).toBe("Los servicios todavía no están disponibles.");
    expect(dealerErrorText("invalid_dealer:services")).toBe("Revisá los servicios.");
    expect(dealerErrorText("invalid_dealer:services_note")).toBe("Revisá la aclaración (de 2 a 120 letras).");
  });

  it("shows on the listing page what the agency offers, its note in its own words", () => {
    const html = renderToStaticMarkup(createElement(DealerServices, { dealerName: "TT Autos", services: ["financiacion", "toma_usado"], note: "Hasta la mitad" }));
    expect(html).toContain("TT Autos ofrece");
    expect(html).toContain("Financiación propia");
    expect(html).toContain("Toma tu usado");
    expect(html).not.toContain("Garantía");
    expect(html).toContain("«Hasta la mitad»");
    expect(renderToStaticMarkup(createElement(DealerServices, { dealerName: "TT Autos", services: [], note: "Hasta la mitad" }))).toBe("");
  });
});
