import { readFileSync } from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

import { forbiddenTermsIn } from "./copy";
import type { PriceGap } from "./price-gap";
import { declaredSignals, dollarDrift, effectPoints, foldWithIndex, priceWhy, type PriceWhyEffects } from "./price-why";

const below = (diff: number): PriceGap => ({ usd: 9000, median: 10000, diff, gap: 1000, inLine: false });
const effects: PriceWhyEffects = {
  general: { n: 20000, signals: { damage: { n: 1000, median: 4.1, vs_all: 3.1 }, urgent: { n: 145, median: 11.3, vs_all: 10.3 },
    gnc: { n: 20, median: 5 } } },
  by_model: { "volkswagen|gol trend": { n: 900, signals: { damage: { n: 40, median: 6, vs_all: 5.4 } } } },
};
const gol = { make: "Volkswagen", model: "Gol Trend", title: "VW Gol Trend 2014" };

describe("priceWhy", () => {
  it("gives the seller's quote, the effect and the line (rough reading, no AI)", () => {
    const listing = { ...gol, description: "Detalles de chapa a la vista. Distribución hecha en mayo." };
    const why = priceWhy({ listing, gap: below(10.2), effects })!;
    expect(why.verdict).toBe("Está 10 % abajo de publicaciones comparables.");
    expect(why.reasons[0]).toMatchObject({
      source: "Según el vendedor", signal: "damage", text: "«Detalles de chapa a la vista».",
      effect: "Los avisos que declaran detalles se publican cerca de 5 % más baratos.",   // the model's, it has enough
    });
    expect(why.line).toBe("10 % abajo · el vendedor declara detalles");
    expect(why.unexplained).toBe(false);
  });

  it("says when the ad doesn't explain it and asks the seller", () => {
    const why = priceWhy({ listing: { ...gol, description: "Excelente estado, único dueño, papeles al día." }, gap: below(27),
      questions: ["¿Por qué lo vendés?", "¿Tiene algún detalle?", "¿Hace cuánto hizo el service?", "¿Acepta revisión?"] })!;
    expect(why.verdict).toBe("Está 27 % abajo de publicaciones comparables y el aviso no dice por qué.");
    expect(why.reasons).toEqual([]);
    expect(why.questions).toHaveLength(3);
    expect(why.line).toBe("27 % abajo · el aviso no dice por qué");
  });

  it("without a description is also unexplained", () => {
    expect(priceWhy({ listing: { ...gol, description: null }, gap: below(15) })!.unexplained).toBe(true);
  });

  it("doesn't show for a listing in line, above, partial or without comparables", () => {
    const listing = { ...gol, description: "Tiene un choque" };
    expect(priceWhy({ listing, gap: null })).toBeNull();
    expect(priceWhy({ listing, gap: { ...below(1), inLine: true } })).toBeNull();
    expect(priceWhy({ listing, gap: below(-8) })).toBeNull();
  });

  it("keeps negations out and takes at most three reasons", () => {
    expect(declaredSignals({ description: "Sin choques, nunca chocado, sin GNC, no es urgente." })).toEqual([]);
    const why = priceWhy({ listing: { ...gol, description: "Tiene un golpe en la puerta. Urgente, me voy del país. Tiene GNC 5ta." },
      gap: below(20), effects, dollar: { firstUsd: 10000, nowUsd: 9000 } })!;
    expect(why.reasons.map((r) => r.signal)).toEqual(["damage", "urgent", "gnc"]);
    expect(why.reasons[2].effect).toBeNull();                   // GNC under the minimum: no effect told
  });

  it("quotes the ad's own words, accents included", () => {
    expect(declaredSignals({ description: "Único dueño. Tiene un pequeño raspón en el paragolpes trasero." })[0].quote)
      .toBe("raspón en el paragolpes trasero");
    expect(foldWithIndex("Ñandú").text).toBe("nandu");
  });

  it("reads the AI's v3 defects first, with their citation", () => {
    const listing = { ...gol, description: "Único detalle de chapa en el lateral derecho, sin reparar. Vendo urgente.",
      description_facts: { source: "llm", v: 3,
        claims: { defects: [{ type: "chapa", where: "lateral derecho", quote: "detalle de chapa en el lateral derecho" }], urgent_sale: true },
        evidence: [{ field: "defects", quote: "detalle de chapa en el lateral derecho" }, { field: "urgent_sale", quote: "Vendo urgente" }] } };
    const why = priceWhy({ listing, gap: below(12), effects })!;
    expect(why.reasons.map((r) => [r.signal, r.quote])).toEqual([
      ["damage", "detalle de chapa en el lateral derecho"], ["urgent", "Vendo urgente"]]);
    expect(why.line).toBe("12 % abajo · el vendedor declara detalles de chapa");
  });

  it("an AI read without claims says nothing, even if the words would", () => {
    const listing = { ...gol, description: "Tiene un choque leve", description_facts: { source: "llm", v: 2, claims: {}, evidence: [] } };
    expect(declaredSignals(listing)).toEqual([]);
  });

  it("a quote cut before its clause ends stops at a whole word and says it goes on", () => {
    expect(declaredSignals({ description: "Tiene detalles estéticos menores (pequeños rayones en la puerta trasera derecha y el capot)." })[0].quote)
      .toBe("detalles estéticos menores (pequeños rayones…");
    expect(declaredSignals({ description: "Peugeot 208, con GNC 2016 - 84.000 km. Papeles al día." })[0].quote)
      .toBe("GNC 2016 - 84.000 km");
  });

  it("tells the dollar drift of an untouched peso price", () => {
    expect(dollarDrift({ currency: "ARS", price: 17_000_000, price_usd: 10_000 },
      [{ price: 17_000_000, currency: "ARS", price_usd: 10_968 }])).toEqual({ firstUsd: 10_968, nowUsd: 10_000 });
    expect(dollarDrift({ currency: "ARS", price: 17_000_000, price_usd: 10_000 },
      [{ price: 18_000_000, currency: "ARS", price_usd: 11_000 }])).toBeNull();
    const why = priceWhy({ listing: { ...gol, description: "Muy cuidado." }, gap: below(9), dollar: { firstUsd: 10_968, nowUsd: 10_000 } })!;
    expect(why.reasons[0]).toMatchObject({ source: "Dólar", text: "En dólares bajó 9 % desde que lo vimos, sin cambiar el precio en pesos." });
  });

  it("effects: the model's when present, else the overall one; under a point none", () => {
    expect(effectPoints(effects, "volkswagen|gol trend", "damage")).toBe(5);
    expect(effectPoints(effects, "ford|ka", "damage")).toBe(3);
    expect(effectPoints({ general: { n: 1, signals: { damage: { n: 40, vs_all: 0.4 } } } }, null, "damage")).toBeNull();
    expect(effectPoints(null, null, "damage")).toBeNull();
  });

  it("passes the copy lint and never states the car's condition", () => {
    const why = priceWhy({ listing: { ...gol, description: "Tiene un golpe. Urgente." }, gap: below(20), effects })!;
    const all = [why.verdict, why.line, ...why.reasons.flatMap((r) => [r.text, r.effect ?? ""])].join(" ");
    expect(forbiddenTermsIn(all)).toEqual([]);
    expect(all).not.toMatch(/sin detalles|impecable|buen estado/i);
  });
});

// The same cases the worker reads (worker/tests/test_price_signals.py): one rule on both sides.
const SHARED = JSON.parse(readFileSync(path.resolve(__dirname, "../../worker/tests/fixtures/price_why/signals.json"), "utf-8")) as {
  cases: { name: string; description: string; facts?: unknown; signals: string[] }[];
};

describe("declaredSignals, shared cases with the worker", () => {
  it.each(SHARED.cases.map((c) => [c.name, c] as const))("%s", (_, c) => {
    const got = declaredSignals({ title: "", description: c.description, description_facts: c.facts ?? null }).map((f) => f.signal);
    expect([...got].sort()).toEqual([...c.signals].sort());
  });
});
