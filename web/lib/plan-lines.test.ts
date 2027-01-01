import { describe, expect, it } from "vitest";

import { dealerLines, includesPlan, planBlock, planComparison, zonesForAllText, zonesText } from "./plan-lines";
import { DEFAULT_PLAN_LIMITS as LIMITS } from "./pro";

describe("planBlock", () => {
  it("says what each plan adds to the one before", () => {
    expect(planBlock(LIMITS, "free")).toEqual({ lead: "Para empezar:", items: [
      "1 búsqueda activa", "Hasta 50 resultados en total durante la prueba", "Hasta 3 avisos inmediatos por día y resumen diario",
      "Varias zonas en cada búsqueda, o todo el país", "Precio comparado con autos parecidos", "Señales para revisar y preguntas para el vendedor",
      "Costo total estimado, con transferencia y patente", "Histórico de precio y favoritos"] });
    expect(planBlock(LIMITS, "pass")).toEqual({ lead: "Todo lo de la prueba, más:", items: [
      "Hasta 3 búsquedas activas", "Todos los resultados disponibles", "Avisos inmediatos sin tope", "Búsqueda por carrocería, sin elegir modelo",
      "Comparador: hasta 4 favoritos lado a lado"] });
    expect(planBlock(LIMITS, "pro")).toEqual({ lead: "Todo lo de Particular, más:", items: [
      "Hasta 20 búsquedas activas", "Avisos inmediatos sin tope; si querés, solo desde el descuento que elijas",
      "Margen estimado de reventa, y avisos desde el margen que elijas", "Filtro estricto: solo particulares",
      "Mensaje listo para el vendedor en el mail de cada oportunidad"] });
  });

  it("lists everything instead of «Todo lo de…» when the plan lacks something of the one before", () => {
    const noCost = { ...LIMITS, pro: { ...LIMITS.pro, totalCost: false } };
    expect(includesPlan(noCost.pro, noCost.pass)).toBe(false);
    const block = planBlock(noCost, "pro");
    expect(block.lead).toBe("Incluye:");
    expect(block.items).toContain("Todos los resultados disponibles");
    expect(block.items).toContain("Búsqueda por carrocería, sin elegir modelo");
    expect(block.items).not.toContain("Costo total estimado, con transferencia y patente");
    // A lower count breaks it too, and a zone cap the previous plan doesn't have.
    expect(planBlock({ ...LIMITS, pass: { ...LIMITS.pass, immediateAlertsPerDay: 1 } }, "pass").lead).toBe("Incluye:");
    expect(planBlock({ ...LIMITS, pass: { ...LIMITS.pass, maxLocations: 3 } }, "pass").lead).toBe("Incluye:");
  });

  it("words a cap on a paid plan's alerts when an admin sets one", () => {
    const capped = { ...LIMITS, pass: { ...LIMITS.pass, immediateAlertsPerDay: 10 }, pro: { ...LIMITS.pro, immediateAlertsPerDay: 50 } };
    expect(planBlock(capped, "pass").items).toContain("Hasta 10 avisos inmediatos por día");
    expect(planBlock(capped, "pro").items).toContain("Hasta 50 avisos inmediatos por día, sin tope para las oportunidades que superan tu umbral");
    // Pro capped under a Particular without a cap is not «todo lo de Particular».
    expect(planBlock({ ...capped, pass: LIMITS.pass }, "pro").lead).toBe("Incluye:");
    expect(planBlock({ ...LIMITS, pro: { ...LIMITS.pro, totalCost: false } }, "pro").items).toContain("Avisos inmediatos sin tope; si querés, solo desde el descuento que elijas");
  });

  it("words a zone cap when an admin sets one, and what the next plan adds", () => {
    const capped = { ...LIMITS, free: { ...LIMITS.free, maxLocations: 3 } };
    expect(planBlock(capped, "free").items).toContain("Hasta tres zonas en cada búsqueda, o todo el país");
    expect(planBlock(capped, "pass").items).toContain("Varias zonas en cada búsqueda, o todo el país");
    expect(zonesText({ ...LIMITS.free, maxLocations: 1 })).toBe("Una zona por búsqueda, o todo el país");
  });
});

describe("zonesForAllText", () => {
  it("is said over the cards while no plan has a cap", () => {
    expect(zonesForAllText(LIMITS)).toBe("En todos los planes podés buscar en varias zonas a la vez, o en todo el país.");
    expect(zonesForAllText({ ...LIMITS, pro: { ...LIMITS.pro, maxLocations: 5 } })).toBeNull();
  });
});

describe("planComparison", () => {
  const row = (label: string, program?: Parameters<typeof planComparison>[1], limits = LIMITS) =>
    planComparison(limits, program).flatMap((g) => g.rows).find((r) => r.label === label)?.cells;

  it("has the zones in every plan, up to what a search takes", () => {
    expect(row("Zonas en cada búsqueda")).toEqual({ free: "Hasta 10", pass: "Hasta 10", pro: "Hasta 10" });
  });
  it("has no cap on the paid plans' immediate alerts", () => {
    expect(row("Avisos inmediatos por día")).toEqual({ free: "Hasta 3", pass: "Sin tope", pro: "Sin tope" });
    expect(row("Al instante, solo desde el descuento que elijas")).toEqual({ free: false, pass: false, pro: true });
  });
  it("follows plan_limits, and leaves out what no plan has", () => {
    expect(row("Búsquedas activas")).toEqual({ free: "1", pass: "3", pro: "20" });
    expect(row("Publicaciones")).toEqual({ free: "50 en total", pass: "Todas", pro: "Todas" });
    expect(row("Costo total estimado")).toEqual({ free: true, pass: true, pro: true });
    expect(row("Margen estimado de reventa")).toEqual({ free: false, pass: false, pro: true });
    const none = { ...LIMITS, pro: { ...LIMITS.pro, dealerMargin: false, contactEmail: false } };
    expect(planComparison(none).map((g) => g.title)).toEqual(["Buscar", "Avisos por mail", "Decidir"]);
  });
  it("has the agencies' rows only while their panel is on", () => {
    expect(row("Tu stock contra el mercado")).toBeUndefined();
    expect(row("Tu stock contra el mercado", { enabled: true, channelEnabled: false })).toEqual({ free: false, pass: false, pro: true });
    // Everything for agencies is in their plan, Pro.
    const agency = planComparison(LIMITS, { enabled: true, channelEnabled: true }).find((g) => g.title === "Si tenés agencia")!;
    for (const r of agency.rows) expect(r.cells, r.label).toEqual({ free: false, pass: false, pro: true });
    expect(row("Tus autos les llegan a los compradores que los buscan", { enabled: true, channelEnabled: false })).toBeUndefined();
    expect(row("Tus autos les llegan a los compradores que los buscan", { enabled: true, channelEnabled: true })).toEqual({ free: false, pass: false, pro: true });
    expect(dealerLines({ enabled: false, channelEnabled: true })).toEqual([]);
    expect(dealerLines({ enabled: true, channelEnabled: true })).toHaveLength(3);
  });
});
