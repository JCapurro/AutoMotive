import { describe, expect, it } from "vitest";

import { forbiddenTermsIn } from "./copy";
import { dealerCondition, evenSample, idBatches, type PoolText } from "./dealer-condition";

const ad = (priceUsd: number, description: string | null, photos: number | null = 12): PoolText =>
  ({ title: "VW Gol Trend 2014", description, priceUsd, photos });
const plain = (prices: number[]) => prices.map((p) => ad(p, "Excelente estado, único dueño, papeles al día."));
const own = { title: "VW Gol Trend 2014", description: "Único dueño, service oficial al día, listo para transferir.", priceUsd: 9_500, photos: 6, descriptionKnown: true };

describe("dealerCondition", () => {
  it("counts the look-alikes that declare details or something pending and gives their median without them", () => {
    const pool = [
      ...plain([10_000, 10_200, 10_400, 10_600, 10_800]),
      ad(8_000, "Tiene detalles de chapa en el lateral."),
      ad(8_200, "Hay que cambiar las cubiertas."),
    ];
    const c = dealerCondition(pool, own);
    expect(c.pool).toBe("De 7 parecidos, 2 declaran detalles o algo pendiente; sin esos, la mediana es USD 10.400 (con todos, USD 10.200). Tu precio queda 9 % abajo de esa mediana.");
  });

  it("says when none declares, and keeps quiet with too few look-alikes", () => {
    expect(dealerCondition(plain([1, 2, 3, 4, 5].map((x) => 10_000 + x)), own).pool)
      .toBe("De 5 parecidos, ninguno declara detalles ni algo pendiente.");
    expect(dealerCondition(plain([10_000, 10_100]), own).pool).toBeNull();
  });

  it("without enough clean ones gives no median", () => {
    const pool = [...plain([10_000, 10_100]), ...[1, 2, 3].map((x) => ad(9_000 + x, "Tiene un golpe en la puerta."))];
    expect(dealerCondition(pool, own).pool).toBe("De 5 parecidos, 3 declaran detalles o algo pendiente.");
  });

  it("counts only the look-alikes with a description, and says how many have one", () => {
    const pool = [...plain([10_000, 10_100, 10_200, 10_300]), ad(8_000, "Tiene un golpe en la puerta."), ...[1, 2, 3, 4, 5, 6].map((x) => ad(9_000 + x, null, 1))];
    expect(dealerCondition(pool, own).pool).toBe(
      "De 11 parecidos, 5 tienen descripción y 1 declara detalles o algo pendiente; sin ese, la mediana es USD 9.006 (con todos, USD 9.005). Tu precio queda 5 % arriba de esa mediana.");
    expect(dealerCondition([...plain([10_000, 10_100, 10_200]), ...[1, 2, 3].map((x) => ad(9_000 + x, null, 1))], own).pool).toBeNull();
    expect(dealerCondition([...plain([10_000, 10_100, 10_200, 10_300, 10_400]), ad(9_000, null, 1)], own).pool)
      .toBe("De 6 parecidos, 5 tienen descripción y ninguno declara detalles ni algo pendiente.");
  });

  it("thumbnails only are not a photo count, and an unread description is not «no description»", () => {
    const thumbs = [1, 2, 3, 4, 5].map((x) => ad(9_000 + x, "Excelente estado, papeles al día.", 1));
    expect(dealerCondition(thumbs, own).own[0]).toBe("Tu aviso tiene 6 fotos.");
    expect(dealerCondition(thumbs, { ...own, photos: 1, description: null, descriptionKnown: false }).own).toEqual([]);
  });

  it("tells the agency's own ad: photos against the look-alikes and what its description says", () => {
    const pool = plain([10_000, 10_100, 10_200, 10_300, 10_400]);
    expect(dealerCondition(pool, own).own).toEqual([
      "Tu aviso tiene 6 fotos; los parecidos, 12 de mediana.",
      "Tu descripción no dice nada del estado del auto.",
    ]);
    expect(dealerCondition(pool, { ...own, description: "Tiene un raspón en el paragolpes trasero." }).own[1])
      .toBe("Tu descripción declara «raspón en el paragolpes trasero».");
    expect(dealerCondition(pool, { ...own, description: null, photos: null }).own)
      .toEqual(["Tu aviso no tiene descripción: los compradores no saben qué dice el vendedor del auto."]);
    expect(dealerCondition(pool, { ...own, description: "Impecable, siempre en cochera." }).own[1]).toBe("Tu descripción habla del estado del auto.");
  });

  it("a sample is spread over every price, never the cheapest, and says it is part of the look-alikes", () => {
    const rows = Array.from({ length: 1000 }, (_, i) => i);
    const sample = evenSample(rows, 300);
    expect(sample).toHaveLength(300);
    expect(sample[0]).toBe(0);
    expect(sample[299]).toBeGreaterThan(990);
    expect(evenSample(rows.slice(0, 10), 300)).toHaveLength(10);
    expect(dealerCondition(plain([10_000, 10_100, 10_200, 10_300, 10_400]), own, 480).pool)
      .toBe("De 5 de los 480 parecidos, ninguno declara detalles ni algo pendiente.");
  });

  it("at the market list's cap says nothing about the look-alikes, only about the agency's ad", () => {
    const pool = [...plain([10_000, 10_200, 10_400, 10_600, 10_800]), ad(8_000, "Tiene detalles de chapa.")];
    const c = dealerCondition(pool, own, 500, true);
    expect(c.pool).toBeNull();
    expect(c.own).toEqual(["Tu aviso tiene 6 fotos.", "Tu descripción no dice nada del estado del auto."]);
  });

  it("a bare «detalles» or «estado» is not about the car's state", () => {
    const pool = plain([10_000, 10_100, 10_200, 10_300, 10_400]);
    expect(dealerCondition(pool, { ...own, description: "Consultá más detalles por WhatsApp. Estado de los papeles: al día." }).own[1])
      .toBe("Tu descripción no dice nada del estado del auto.");
  });

  it("an AI read counts only its cited claims, as the buyer's block", () => {
    const read = { ...ad(8_000, "Tiene un choque leve en el frente."), description_facts: { source: "llm", v: 3, claims: {}, evidence: [] } };
    expect(dealerCondition([...plain([10_000, 10_100, 10_200, 10_300]), read], own).pool)
      .toBe("De 5 parecidos, ninguno declara detalles ni algo pendiente.");
  });

  it("passes the copy lint and never states a car's condition", () => {
    const pool = [...plain([10_000, 10_200, 10_400, 10_600, 10_800]), ad(8_000, "Tiene detalles de chapa.")];
    const c = dealerCondition(pool, own);
    const all = [c.pool ?? "", ...c.own].join(" ");
    expect(forbiddenTermsIn(all)).toEqual([]);
    expect(all).not.toMatch(/sin detalles|impecable|buen estado/i);
  });
});

describe("idBatches", () => {
  const ids = (n: number) => Array.from({ length: n }, (_, i) => i + 1);
  it("puts the agency's own ad in a read the look-alikes need anyway", () => {
    expect(idBatches(ids(301), 1, 150).map((b) => b.length)).toEqual([151, 150]);
    expect(idBatches(ids(151), 1, 150).map((b) => b.length)).toEqual([151]);
    expect(idBatches(ids(300), 0, 150).map((b) => b.length)).toEqual([150, 150]);
    expect(idBatches(ids(41), 1, 150).map((b) => b.length)).toEqual([41]);
  });
  it("keeps every id once, in order", () => {
    expect(idBatches(ids(301), 1, 150).flat()).toEqual(ids(301));
  });
  it("no ids, no reads", () => {
    expect(idBatches([], 0, 150)).toEqual([]);
    expect(idBatches([7], 1, 150)).toEqual([[7]]);
  });
});
