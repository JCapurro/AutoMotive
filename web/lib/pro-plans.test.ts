import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({ config: vi.fn(), waitlist: vi.fn(), access: vi.fn(), founder: vi.fn() }));
vi.mock("@/lib/auth", () => ({ requireUser: vi.fn().mockResolvedValue({ id: "account" }) }));
vi.mock("@/lib/config", () => ({ webConfig: mocks.config }));
vi.mock("@/lib/supabase/server", () => ({
  createClient: vi.fn().mockResolvedValue({
    rpc: async () => ({ data: mocks.access() }),
    from: (table: string) => ({
      select: () => table === "pro_waitlist"
        ? { maybeSingle: mocks.waitlist }
        : { order: () => ({ limit: () => Promise.resolve({ data: [] }) }) },
    }),
  }),
}));
vi.mock("@/app/app/pro/actions", () => ({ joinWaitlist: vi.fn() }));
vi.mock("@/app/app/pro/billing-actions", () => ({ startPayment: vi.fn() }));
vi.mock("@/components/app/billing-status", () => ({ BillingStatus: () => null }));
vi.mock("@/lib/supabase/admin", () => ({ createAdminClient: () => ({ rpc: async (_fn: string, args: { p_code: string }) => ({ data: mocks.founder(args.p_code) }) }) }));
vi.mock("@/lib/meta-pixel", () => ({ pixel: vi.fn() }));
vi.mock("@/lib/google-analytics", () => ({ analyticsEvent: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

import ProPage from "@/app/app/pro/page";
import TermsPage from "@/app/terminos/page";
import { ProPlans } from "@/components/app/pro-plans";
import { PublicPlans } from "@/components/public-plans";
import { DEFAULT_DEALER_PROGRAM } from "@/lib/dealer-program";
import { CUSTOM_PLAN, DEFAULT_PLAN_LIMITS, DEFAULT_PRO_OFFER, planPrice } from "@/lib/pro";

beforeEach(() => {
  vi.clearAllMocks();
  mocks.waitlist.mockResolvedValue({ data: null });
  mocks.access.mockReturnValue(null);
});

it("describes the cumulative trial quota consistently in the terms", async () => {
  mocks.config.mockResolvedValue({ proOffer: DEFAULT_PRO_OFFER, planLimits: DEFAULT_PLAN_LIMITS });
  const html = renderToStaticMarkup(await TermsPage());
  expect(html).toContain("hasta 50 resultados en total durante la prueba");
  expect(html).toContain("no reinicia el plazo ni el cupo de resultados");
  expect(html).not.toContain("resultados por búsqueda");
});

const modes = [
  { automaticPayments: false, commercialPilot: false },
  { automaticPayments: false, commercialPilot: true },
  { automaticPayments: true, commercialPilot: true },
];

it.each(modes)("offers exactly the four paid plans from Planes in mode %j", async (mode) => {
  mocks.config.mockResolvedValue({ proOffer: DEFAULT_PRO_OFFER, planLimits: DEFAULT_PLAN_LIMITS, ...mode });
  const page = await ProPage({ searchParams: Promise.resolve({}), params: Promise.resolve({}) });
  const html = renderToStaticMarkup(page);
  expect(html.match(/type="radio"/g)).toHaveLength(4);
  expect(html).toContain("En todos los planes podés buscar en varias zonas a la vez, o en todo el país.");
  for (const name of ["Particular 7 días", "Particular", "Pro", "Custom"]) expect(html).toContain(`>${name}</span>`);
  expect(html).not.toContain("Agencia");
  expect(html).toContain("A convenir");
  expect(html).not.toContain("Prueba gratis");
  expect(html).not.toContain('value="free"');
});

it.each(modes)("routes a selected Custom plan to a WhatsApp consultation in mode %j", async (mode) => {
  mocks.config.mockResolvedValue({ proOffer: DEFAULT_PRO_OFFER, planLimits: DEFAULT_PLAN_LIMITS, ...mode });
  mocks.waitlist.mockResolvedValue({ data: { plan: "pass_30" } });
  const page = await ProPage({ searchParams: Promise.resolve({ plan: "custom" }), params: Promise.resolve({}) });
  const html = renderToStaticMarkup(page);
  expect(html).toContain('checked="" value="custom"');
  expect(html).toContain('href="https://wa.me/5491133454741?text=Hola');
  expect(html).toContain("Consultar Custom");
  expect(html).not.toContain('type="submit"');
  expect(html).not.toContain("Continuar en Mercado Pago");
  expect(html).not.toContain('data-testid="waitlist-joined"');
});

it("keeps Particular and Pro prices tied to the configured offer", () => {
  const offer = { ...DEFAULT_PRO_OFFER, pass_30: { ...DEFAULT_PRO_OFFER.pass_30, amount: 18000 } };
  const html = renderToStaticMarkup(createElement(ProPlans, { offer, limits: DEFAULT_PLAN_LIMITS, current: null, placement: "plans", automatic: true, recommended: "pro_monthly" }));
  expect(html).toContain(planPrice(18000));
  expect(html).toContain(planPrice(100000));
  expect(html).toContain('checked="" value="pro_monthly"');
  expect(html).toContain("Continuar en Mercado Pago");
});

it("on the landing (compact) shows the cards and what a search is, and sends Custom and the fine print to /planes", () => {
  const html = renderToStaticMarkup(createElement(PublicPlans, { cfg: { proOffer: DEFAULT_PRO_OFFER, planLimits: DEFAULT_PLAN_LIMITS, automaticPayments: true, commercialPilot: true }, signedIn: false, compact: true }));
  expect(html).toContain("Probar gratis");
  expect(html).toContain("Una búsqueda es un modelo, con sus versiones, años, kilómetros, presupuesto y zona.");
  expect(html).toMatch(/<a [^>]*href="\/planes"[^>]*>Ver condiciones y plan Custom<\/a>/);
  expect(html).not.toContain('id="plan-custom"');
  expect(html).not.toContain(CUSTOM_PLAN.href.replaceAll("&", "&amp;"));
  expect(html).not.toContain("En la prueba gratis, los avisos que pasan el tope del día van al resumen.");
  expect(html).not.toContain("Los precios pueden actualizarse.");
  expect(html).not.toContain("Pagás en Mercado Pago.");
});

it("puts Pro's founder price on the Pro card, regular price struck through, button to the founder link", () => {
  const cfg = { proOffer: DEFAULT_PRO_OFFER, planLimits: DEFAULT_PLAN_LIMITS, automaticPayments: true, commercialPilot: true };
  const without = renderToStaticMarkup(createElement(PublicPlans, { cfg, signedIn: false, compact: true }));
  expect(without).not.toContain("line-through");
  expect(without).not.toContain("/fundador/");
  const html = renderToStaticMarkup(createElement(PublicPlans, { cfg, signedIn: false, compact: true, founder: { amount: 50000, months: 3, slots: 10, left: 7, regular: 100000, href: "/fundador/abc123def456" } }));
  expect(html).toContain(`<span data-plan-price="true">${planPrice(50000)}</span>`);
  expect(html).toMatch(new RegExp(`line-through[^>]*>${planPrice(100000).replace(/\$/g, "\\$")}</span>`));
  expect(html).toContain("Precio founder</span>");
  expect(html).toContain("por mes · precio promocional");
  expect(without).not.toContain("Precio founder");
  expect(html).toContain("Quedan 7 de 10 lugares.");
  expect(html).toContain("fijo por 3 meses");
  expect(html).toContain('href="/fundador/abc123def456"');
  expect(html).toContain(">Suscribirme Pro<");
  expect(html).not.toContain("founder-strip");
});

it("describes the same negotiated Custom scope on public and acquisition pages", () => {
  const internal = renderToStaticMarkup(createElement(ProPlans, { offer: DEFAULT_PRO_OFFER, limits: DEFAULT_PLAN_LIMITS, current: null, placement: "plans", recommended: "custom" }));
  const publicHtml = renderToStaticMarkup(createElement(PublicPlans, { cfg: { proOffer: DEFAULT_PRO_OFFER, planLimits: DEFAULT_PLAN_LIMITS, automaticPayments: false, commercialPilot: true }, signedIn: false }));
  for (const html of [internal, publicHtml]) {
    for (const copy of [CUSTOM_PLAN.price, CUSTOM_PLAN.period, CUSTOM_PLAN.terms, ...CUSTOM_PLAN.features]) expect(html).toContain(copy);
  }
});

it("shows the plan cards with the limits and features the backend applies", () => {
  const html = renderToStaticMarkup(createElement(PublicPlans, { cfg: { proOffer: DEFAULT_PRO_OFFER, planLimits: DEFAULT_PLAN_LIMITS, automaticPayments: true, commercialPilot: true }, signedIn: false }));
  for (const copy of [
    "por 3 días · sin tarjeta ni contraseña", "Para empezar:", "1 búsqueda activa", "Hasta 50 resultados en total durante la prueba", "Hasta 3 avisos inmediatos por día y resumen diario",
    "Las 72 horas empiezan al activar tu búsqueda. Solo te pedimos tu email. Una prueba por email, sin cobro automático.",
    "por 30 días · pago único", "Seguí hasta tres opciones a la vez y recibí avisos para encontrar tu próximo auto.",
    "En todos los planes podés buscar en varias zonas a la vez, o en todo el país.", "Varias zonas en cada búsqueda, o todo el país",
    "Todo lo de la prueba, más:", "Hasta 3 búsquedas activas", "Avisos inmediatos sin tope",
    "Sin renovación automática. Si todavía no lo encontraste, extendés 30 días con un clic.",
    ">Pro<", "Para agencias y revendedores que necesitan llegar primero.",
    "Todo lo de Particular, más:", "Hasta 20 búsquedas activas", "Avisos inmediatos sin tope; si querés, solo desde el descuento que elijas",
    "Renovación mensual automática. Cancelás desde Ajustes y conservás el período pagado.",
    "Una búsqueda es un modelo, con sus versiones, años, kilómetros, presupuesto y zona. Si querés seguir varios modelos, cada uno cuenta como una búsqueda.",
    "En la prueba gratis, los avisos que pasan el tope del día van al resumen.",
    "Los precios pueden actualizarse. Si tu plan se renueva solo, te avisamos por mail 30 días antes de un cambio de precio.",
  ]) expect(html).toContain(copy);
  // Each card lists what it adds, so what Pro shares with Particular shows once, and the trial's zones too.
  expect(html.match(/Todos los resultados disponibles/g)).toHaveLength(1);
  expect(html.match(/Varias zonas en cada búsqueda, o todo el país/g)).toHaveLength(1);
  // Pase de 7 días and the guarantee (Juan, 05/11/2026): one card with a 7 | 30 days toggle, 30 first.
  expect(html).toMatch(/aria-pressed="false"[^>]*>7 días<\/button>/);
  expect(html).toMatch(/aria-pressed="true"[^>]*>30 días<\/button>/);
  for (const copy of [planPrice(5000), "por 7 días · pago único", "Si te sirve, seguís con 30 días cuando quieras.", ">Suscribirme 7 días<", ">Suscribirme 30 días<"]) expect(html).toContain(copy);
  expect(html).toContain('href="/login?next=%2Fapp%2Fpro%3Fplan%3Dpass_7"');
  expect(html).toContain('href="/login?next=%2Fapp%2Fpro%3Fplan%3Dpass_30"');
  expect(html.match(/si durante el pase no aparece ningún auto para tus búsquedas, te devolvemos el 100 %/g)).toHaveLength(1);
  expect(html).not.toContain("Particular 7 días");
  expect(html).not.toContain("Pricing");
  expect(html).not.toContain("Agencia");
  expect(html).not.toContain("planilla");
  expect(html).not.toContain("agencia:");
  expect(html).not.toContain("50 avisos");
  expect(html).not.toContain("10 avisos");
  // A cap on Pro without the threshold: the card shows it.
  const plain = { ...DEFAULT_PLAN_LIMITS, pro: { ...DEFAULT_PLAN_LIMITS.pro, immediateAlertsPerDay: 50, thresholdAlerts: false } };
  const without = renderToStaticMarkup(createElement(PublicPlans, { cfg: { proOffer: DEFAULT_PRO_OFFER, planLimits: plain, automaticPayments: true, commercialPilot: true }, signedIn: false }));
  expect(without).toContain("Hasta 50 avisos inmediatos por día y resumen diario</span>");
  expect(without).not.toContain("sin tope para las oportunidades que superan tu umbral");
});

it("follows app_config.plan_limits instead of fixed numbers", () => {
  const planLimits = { ...DEFAULT_PLAN_LIMITS, pro: { ...DEFAULT_PLAN_LIMITS.pro, maxProfiles: 15 }, free: { ...DEFAULT_PLAN_LIMITS.free, immediateAlertsPerDay: 0 } };
  const cfg = { proOffer: DEFAULT_PRO_OFFER, planLimits, automaticPayments: true, commercialPilot: true };
  const html = renderToStaticMarkup(createElement(PublicPlans, { cfg, signedIn: true }));
  expect(html).toContain("Hasta 15 búsquedas activas");
  expect(html).not.toContain("Hasta 20 búsquedas activas");
  expect(html).toContain("Resumen diario de coincidencias");
  const internal = renderToStaticMarkup(createElement(ProPlans, { offer: DEFAULT_PRO_OFFER, limits: planLimits, current: null, placement: "plans" }));
  expect(internal).toContain("Hasta 15 búsquedas activas · una cuenta");
  expect(internal).toContain("Hasta 3 búsquedas activas · una cuenta");
  expect(internal).toContain("Todos los resultados disponibles");
  expect(internal).toContain("Avisos inmediatos sin tope</span>");
  expect(internal).toContain("Avisos inmediatos sin tope; si querés, solo desde el descuento que elijas");
  expect(internal).toContain("Búsqueda por carrocería, sin elegir modelo");
  expect(internal).toContain("Todo lo de Particular, más:");
});

it("offers a running Particular to extend it, with the days adding up to its end", async () => {
  mocks.config.mockResolvedValue({ proOffer: DEFAULT_PRO_OFFER, planLimits: DEFAULT_PLAN_LIMITS, automaticPayments: true, commercialPilot: true });
  mocks.access.mockReturnValue({ plan: "pass", enforced: true, active: true, state: "paid", expires_at: "2026-11-20T15:00:00Z", limits: {} });
  const html = renderToStaticMarkup(await ProPage({ searchParams: Promise.resolve({}), params: Promise.resolve({}) }));
  expect(html).toContain("Si lo extendés, los 30 días se suman a tu vencimiento.");
  expect(html).toContain('checked="" value="pass_30"');
});


it("lists the search by body type where plan_limits gives it (docs/CARROCERIA.md)", () => {
  const cfg = { proOffer: DEFAULT_PRO_OFFER, planLimits: DEFAULT_PLAN_LIMITS, automaticPayments: true, commercialPilot: true };
  const html = renderToStaticMarkup(createElement(PublicPlans, { cfg, signedIn: false }));
  // Particular's card (Pro has it with «Todo lo de Particular») and the table.
  expect(html.match(/Búsqueda por carrocería, sin elegir modelo/g)).toHaveLength(2);
  expect(html).toContain("Con Particular y Pro también podés buscar por carrocería, sin elegir modelo");
  const none = { ...cfg, planLimits: { ...DEFAULT_PLAN_LIMITS, pass: { ...DEFAULT_PLAN_LIMITS.pass, modelLessSearch: false },
    pro: { ...DEFAULT_PLAN_LIMITS.pro, modelLessSearch: false } } };
  const without = renderToStaticMarkup(createElement(PublicPlans, { cfg: none, signedIn: false }));
  expect(without).not.toContain("carrocería");
});


it("shows the founder price only to whoever opens the private link", async () => {
  mocks.config.mockResolvedValue({ proOffer: DEFAULT_PRO_OFFER, planLimits: DEFAULT_PLAN_LIMITS, automaticPayments: true, commercialPilot: true });
  mocks.founder.mockImplementation((code: string) => code === "abc123def456" ? { amount: 50000, months: 3, slots: 10, left: 7, regular: 100000 } : null);
  const open = async (params: Record<string, string>) => renderToStaticMarkup(await ProPage({ searchParams: Promise.resolve(params), params: Promise.resolve({}) }));
  const html = await open({ plan: "pro_monthly", fundador: "abc123def456" });
  expect(html).toContain('data-testid="founder-offer"');
  expect(html).toContain("Quedan 7 de 10 lugares.");
  expect(html).toContain(`Contratar Pro a ${planPrice(50000)}`);
  expect(html).toContain(`>${planPrice(100000)}</span>`);
  expect(await open({ plan: "pro_monthly", fundador: "ffffffffffff" })).toContain("Este link de precio fundador ya no está vigente.");
  const plain = await open({});
  expect(plain).not.toContain("founder-offer");
  expect(plain).not.toContain("precio fundador");
});

it("opens Particular on 30 days, or on the pass a link asks for (/planes?plan=pass_7)", () => {
  const cfg = { proOffer: DEFAULT_PRO_OFFER, planLimits: DEFAULT_PLAN_LIMITS, automaticPayments: true, commercialPilot: true };
  const visiblePrice = (html: string) => [...html.matchAll(/<div( hidden="")?><p class="mt-4 text-3xl font-bold"><span data-plan-price="true">([^<]+)<\/span>/g)].find((m) => !m[1])?.[2];
  const byDefault = renderToStaticMarkup(createElement(PublicPlans, { cfg, signedIn: false }));
  const week = renderToStaticMarkup(createElement(PublicPlans, { cfg, signedIn: false, pass: "pass_7" }));
  expect(visiblePrice(byDefault)).toBe(planPrice(DEFAULT_PRO_OFFER.pass_30.amount));
  expect(visiblePrice(week)).toBe(planPrice(DEFAULT_PRO_OFFER.pass_7.amount));
  expect(week).toMatch(/aria-pressed="true"[^>]*>7 días</);
  expect(byDefault).toMatch(/aria-pressed="true"[^>]*>30 días</);
});

// Notice mode (docs/PRUEBA_COMPLETA.md): Planes says only the limit; Términos adds the random clause with random_stock.
it("tells the trial as its 50 publicaciones in notice mode, and keeps today's text without it", async () => {
  const reserve = { enabled: true, backfillMax: 45, randomStock: true, noticeSince: "2026-11-21T12:00:00Z" };
  const cfg = { proOffer: DEFAULT_PRO_OFFER, planLimits: DEFAULT_PLAN_LIMITS, automaticPayments: true, commercialPilot: true };
  const plans = renderToStaticMarkup(createElement(PublicPlans, { cfg: { ...cfg, trialReserve: reserve }, signedIn: false }));
  expect(plans).toContain("Hasta 50 publicaciones durante la prueba");
  expect(plans).not.toContain("ya publicados");
  const legacyPlans = renderToStaticMarkup(createElement(PublicPlans, { cfg: { ...cfg, trialReserve: { ...reserve, noticeSince: null } }, signedIn: false }));
  expect(legacyPlans).toContain("Hasta 50 resultados en total durante la prueba, hasta 45 ya publicados y el resto, autos nuevos");
  mocks.config.mockResolvedValue({ ...cfg, trialReserve: reserve });
  const terms = renderToStaticMarkup(await TermsPage());
  expect(terms).toContain("hasta 50 resultados en total durante la prueba");
  expect(terms).toContain("De ese cupo, como máximo 45 son publicaciones que ya estaban al activar la búsqueda, elegidas al azar entre las que encuentra la primera revisión; el resto queda para las nuevas.");
  expect(terms).not.toContain("queda completa");
  mocks.config.mockResolvedValue({ ...cfg, trialReserve: { ...reserve, randomStock: false, noticeSince: null, backfillMax: 30 } });
  expect(renderToStaticMarkup(await TermsPage()))
    .toContain("De ese cupo, como máximo 30 son publicaciones que ya estaban al activar la búsqueda; el resto queda para las nuevas.");
});

it("adds the agencies' lines and what Pro gives them only while their panel is on", () => {
  const cfg = { proOffer: DEFAULT_PRO_OFFER, planLimits: DEFAULT_PLAN_LIMITS, automaticPayments: true, commercialPilot: true, dealerProgram: { ...DEFAULT_DEALER_PROGRAM, enabled: true } };
  const html = renderToStaticMarkup(createElement(PublicPlans, { cfg, signedIn: false }));
  expect(html).toContain("Si tenés agencia:");
  expect(html).toContain("Tu stock contra el mercado: precio, días en stock y cuánta gente lo busca");
  expect(html).not.toContain("Tus autos les llegan a los compradores que los buscan");
  // The stock against the market is in the agencies' plan: the button goes to Pro, never «gratis».
  const entry = html.slice(html.indexOf('aria-labelledby="plan-agencias"')).split("</section>")[0];
  expect(entry).toContain("¿Tenés agencia? Con Pro mirás tu stock contra el mercado");
  expect(entry).toMatch(/<a [^>]*href="\/login\?next=%2Fapp%2Fpro%3Fplan%3Dpro_monthly"[^>]*>Suscribirme Pro<\/a>/);
  expect(entry).toMatch(/<a [^>]*href="\/login\?next=%2Fagencia"[^>]*>Ya tengo Pro: subir mi stock<\/a>/);
  expect(entry).not.toMatch(/gratis|les llegan/i);
  const channel = renderToStaticMarkup(createElement(PublicPlans, { cfg: { ...cfg, dealerProgram: { ...cfg.dealerProgram, channelEnabled: true } }, signedIn: true, compact: true }));
  expect(channel).toContain("Tus autos les llegan a los compradores que los buscan");
  // On the landing, one line that goes to /planes instead of the whole entry.
  expect(channel).not.toContain("subir mi stock");
  expect(channel).toContain('href="/planes#plan-agencias"');
});

it("compares every feature by plan under the cards, folded on the landing", () => {
  const cfg = { proOffer: DEFAULT_PRO_OFFER, planLimits: DEFAULT_PLAN_LIMITS, automaticPayments: true, commercialPilot: true };
  const page = renderToStaticMarkup(createElement(PublicPlans, { cfg, signedIn: false }));
  expect(page).toContain("Qué incluye cada plan");
  expect(page).not.toContain("<details");
  expect(page.match(/>Hasta 10</g)).toHaveLength(3);
  expect(renderToStaticMarkup(createElement(PublicPlans, { cfg, signedIn: false, compact: true }))).toMatch(/<details[^>]*>.*Qué incluye cada plan.*<table/);
});
