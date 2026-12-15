import { describe, expect, it } from "vitest";

import { parseDealerCard } from "@/lib/dealer-contact";
import { parseReach, funnelSteps, type FunnelCounts } from "@/lib/dealer-funnel";
import { DEFAULT_DEALER_PROGRAM, dealerErrorText, parseDealerProgram } from "@/lib/dealer-program";
import { DealerProgramConfigInput } from "@/lib/admin-config";
import { FORBIDDEN_TERMS, forbiddenTermsIn } from "@/lib/copy";
import {
  addDays, canAnswerVisit, canMarkVisit, isIsoDate, isoWeekday, myVisitText, openDays, parseMyVisit, parseVisitHours,
  todayAr, visitConsentText, visitDayText, visitErrorText, visitHoursPayload, visitHoursText, visitLive,
  VISITS_COPY, visitsSentence, visitWhenText, VISIT_STATUS_AGENCY,
} from "@/lib/dealer-visits";

// 2026-12-15 is a Tuesday.
const TODAY = "2026-12-15";
const HOURS = { 1: ["manana", "tarde"], 6: ["manana"] } as const;

describe("opening hours", () => {
  it("reads dealers.visit_hours tolerantly", () => {
    expect(parseVisitHours({ 1: ["tarde", "manana", "tarde"], 3: [], 6: ["manana", "noche"], 8: ["manana"], x: ["tarde"] }))
      .toEqual({ 1: ["manana", "tarde"], 6: ["manana"] });
    for (const raw of [null, [], "x", 3, { 1: "manana" }]) expect(parseVisitHours(raw)).toEqual({});
  });

  it("sends only open days, slots in order", () => {
    expect(visitHoursPayload({ 1: ["tarde", "manana"], 2: [], 7: ["tarde"] })).toEqual({ 1: ["manana", "tarde"], 7: ["tarde"] });
  });

  it("says the hours in a line", () => {
    expect(visitHoursText({ 1: ["manana", "tarde"], 3: ["manana", "tarde"], 6: ["manana"] }))
      .toBe("Lunes y miércoles, mañana y tarde · Sábado, mañana");
  });
});

describe("the days a buyer can pick", () => {
  it("are the open days from tomorrow to 14 days ahead", () => {
    const days = openDays(parseVisitHours(HOURS), TODAY);
    expect(days.map((d) => d.date)).toEqual(["2026-12-19", "2026-12-21", "2026-12-26", "2026-12-28"]);
    expect(days[0]).toEqual({ date: "2026-12-19", weekday: 6, slots: ["manana"] });
    expect(days.every((d) => d.date > TODAY && d.date <= addDays(TODAY, 14))).toBe(true);
  });

  it("are none without hours or without a valid today", () => {
    expect(openDays({}, TODAY)).toEqual([]);
    expect(openDays(parseVisitHours(HOURS), "15/12/2026")).toEqual([]);
  });

  it("handles dates without time zones", () => {
    expect(isoWeekday("2026-12-15")).toBe(2);
    expect(isoWeekday("2026-12-20")).toBe(7);
    expect(addDays("2026-12-31", 1)).toBe("2027-01-01");
    expect(isIsoDate("2026-02-30")).toBe(false);
    expect(todayAr(new Date("2026-12-16T02:30:00Z"))).toBe("2026-12-15"); // 23:30 in Buenos Aires
    expect(visitDayText("2026-12-22")).toBe("martes 22/12");
    expect(visitWhenText("2026-12-22", "manana")).toBe("el martes 22/12 a la mañana");
  });
});

describe("the visit", () => {
  const raw = {
    id: 7, created_at: "2026-12-15T13:00:00Z", visit_status: "pedida", visit_date: "2026-12-21", visit_slot: "tarde",
    proposed_date: null, proposed_slot: null, attended: null, address: "Av. Calchaquí 1200", locality: "Quilmes",
  };

  it("parses my_visit", () => {
    expect(parseMyVisit(raw)).toMatchObject({ id: 7, status: "pedida", date: "2026-12-21", slot: "tarde", proposedDate: null });
    expect(parseMyVisit({ ...raw, visit_slot: "noche" })).toBeNull();
    expect(parseMyVisit(null)).toBeNull();
  });

  it("reads the card's visit keys, and nothing with the switch off", () => {
    const card = parseDealerCard({ badge: true, dealer_name: "TT Autos", can_request_visit: true, my_visit: raw, visit_hours: HOURS, visit_hours_note: " 9 a 13 ", visit_today: TODAY });
    expect(card).toMatchObject({ canRequestVisit: true, visitHours: { 1: ["manana", "tarde"], 6: ["manana"] }, visitHoursNote: "9 a 13", visitToday: TODAY });
    expect(card?.myVisit?.id).toBe(7);
    const off = parseDealerCard({ badge: true, dealer_name: "TT Autos" });
    expect(off).toMatchObject({ canRequestVisit: false, myVisit: null, visitHours: {}, visitHoursNote: null, visitToday: null });
  });

  it("tells the buyer where it stands", () => {
    const v = parseMyVisit(raw)!;
    expect(myVisitText(v, "TT Autos").title).toBe("Pediste ir el lunes 21/12 a la tarde. La agencia te va a confirmar por mail.");
    expect(myVisitText({ ...v, status: "confirmada" }, "TT Autos")).toEqual({ title: "TT Autos te espera el lunes 21/12 a la tarde.", detail: "Dirección: Av. Calchaquí 1200, Quilmes." });
    expect(myVisitText({ ...v, status: "propuesta", proposedDate: "2026-12-26", proposedSlot: "manana" }, "TT Autos"))
      .toEqual({ title: "TT Autos te propone ir el sábado 26/12 a la mañana.", detail: "Habías pedido el lunes 21/12 a la tarde." });
  });

  it("is live while asked, proposed or confirmed, unmarked and not past", () => {
    const v = { status: "pedida" as const, date: "2026-12-21", proposedDate: null, attended: null };
    expect(visitLive(v, TODAY)).toBe(true);
    expect(visitLive({ ...v, date: TODAY, status: "confirmada" }, TODAY)).toBe(true);
    expect(visitLive({ ...v, status: "cancelada" }, TODAY)).toBe(false);
    expect(visitLive({ ...v, date: "2026-12-14" }, TODAY)).toBe(false);
    expect(visitLive({ ...v, date: "2026-12-14", status: "confirmada" }, TODAY)).toBe(false);
    expect(visitLive({ ...v, date: TODAY, status: "confirmada", attended: true }, TODAY)).toBe(false);
    expect(visitLive({ ...v, status: "propuesta", date: "2026-12-21", proposedDate: "2026-12-14" }, TODAY)).toBe(false);
    expect(visitLive({ ...v, status: "propuesta", date: "2026-12-14", proposedDate: "2026-12-21" }, TODAY)).toBe(true);
  });

  it("lets the agency answer before the day and mark from the day on", () => {
    expect(canAnswerVisit({ status: "pedida", date: TODAY }, TODAY)).toBe(true);
    expect(canAnswerVisit({ status: "confirmada", date: "2026-12-21" }, TODAY)).toBe(false);
    expect(canAnswerVisit({ status: "pedida", date: "2026-12-14" }, TODAY)).toBe(false);
    expect(canMarkVisit({ status: "confirmada", date: "2026-12-21" }, TODAY)).toBe(false);
    expect(canMarkVisit({ status: "confirmada", date: TODAY }, TODAY)).toBe(true);
    expect(canMarkVisit({ status: "cancelada", date: "2026-12-14" }, TODAY)).toBe(false);
  });

  it("keeps the consent between 20 and 300 letters and names the agency", () => {
    const text = visitConsentText("TT Autos");
    expect(text).toContain("TT Autos");
    expect(text.length).toBeGreaterThanOrEqual(20);
    expect(visitConsentText("x".repeat(400)).length).toBe(300);
  });

  it("says every RPC error in words", () => {
    for (const code of ["visits_off", "invalid_visit:date", "invalid_visit:slot", "invalid_visit:closed", "invalid_visit:same", "visit_not_found", "visit_closed", "visit_past", "visit_not_yet"]) {
      expect(visitErrorText(code)).toBeTruthy();
    }
    expect(visitErrorText("rate_limited")).toBeNull();
    expect(dealerErrorText("visits_off")).toBe("Las visitas todavía no están disponibles.");
  });
});

describe("the switch and the metric", () => {
  it("is off by default and only true turns it on", () => {
    expect(DEFAULT_DEALER_PROGRAM.visitsEnabled).toBe(false);
    expect(parseDealerProgram({ visits_enabled: "true" }).visitsEnabled).toBe(false);
    expect(parseDealerProgram({ visits_enabled: true }).visitsEnabled).toBe(true);
    const base = { enabled: false, channel_enabled: false, manual_confirm_days: 7, demand_min_count: 3 };
    expect(DealerProgramConfigInput.safeParse({ ...base, visits_enabled: true }).success).toBe(true);
    expect(DealerProgramConfigInput.safeParse({ ...base, visits_enabled: "si" }).success).toBe(false);
  });

  it("counts the agency's visits in its month", () => {
    expect(visitsSentence({ requested: 3, confirmed: 2, attended: 1 })).toBe("Este mes: 3 pedidos de visita, 2 confirmados y 1 vino.");
    expect(visitsSentence({ requested: 1, confirmed: 1, attended: 0 })).toBe("Este mes: 1 pedido de visita, 1 confirmado y 0 vinieron.");
    expect(visitsSentence({ requested: 0, confirmed: 0, attended: 0 })).toBeNull();
    expect(visitsSentence(undefined)).toBeNull();
    const reach = parseReach({ since: "2026-12-01", min_count: 3, people: 5, leads: 4, sales_via_ese_auto: 0, pending_sales: [], visits: { requested: 2, confirmed: 1, attended: 1 } });
    expect(reach?.visits).toEqual({ requested: 2, confirmed: 1, attended: 1 });
  });

  it("shows the visit steps in the admin funnel only when the database has them", () => {
    const base: FunnelCounts = { stock: 4, visible: 3, loaded: 1, matched_cars: 2, matched_searches: 2, alerts: 3, alerted_cars: 2, people: 3, leads: 4, contacted: 2, reserved: 1, sold: 1, lost: 0, still_new: 1, sales_via_ese_auto: 0, sales_elsewhere: 0 };
    expect(funnelSteps(base).some((s) => s.key === "visits")).toBe(false);
    const steps = Object.fromEntries(funnelSteps({ ...base, visits_requested: 2, visits_confirmed: 2, visits_attended: 1 }).map((s) => [s.key, s]));
    expect(steps.visits.rate).toBe(50);
    expect(steps.visits_attended.rate).toBe(50);
  });

  it("keeps the copy prudent and short", () => {
    const texts = [...Object.values(VISITS_COPY).map((v) => (typeof v === "function" ? v("X") : v)), ...Object.values(VISIT_STATUS_AGENCY)];
    for (const t of texts) {
      expect(forbiddenTermsIn(t), t).toEqual([]);
      expect(t.length, t).toBeLessThanOrEqual(160);
    }
    expect(FORBIDDEN_TERMS.length).toBeGreaterThan(0);
  });
});
