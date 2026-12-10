import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({ config: vi.fn() }));
vi.mock("@/lib/config", () => ({ webConfig: mocks.config }));

import PrivacyPage from "@/app/privacidad/page";
import { SELL_INTENT_PRIVACY_LINE } from "@/lib/sell-intent";
import { DEALER_CONTACT_PRIVACY_LINE } from "@/lib/dealer-contact";

beforeEach(() => {
  mocks.config.mockResolvedValue({ sellIntent: { ask: true, agenciesContact: false } });
});

it("no longer lists «Tus notas»: the note was removed (Juan 02/11), the date stays newer", async () => {
  const html = renderToStaticMarkup(await PrivacyPage());
  expect(html).not.toContain("Tus notas");
  expect(html).not.toContain("Tu nota");
  expect(html).toContain("10 de diciembre de 2026");
  // The follow-up statuses stay, and so does their mention.
  expect(html).toContain("«compré»");
});

it("PAR-05: the agencies line stays hidden until its flag is on", async () => {
  const off = renderToStaticMarkup(await PrivacyPage());
  expect(off).not.toContain("agencias te contacten");
  mocks.config.mockResolvedValue({ sellIntent: { ask: true, agenciesContact: true } });
  const on = renderToStaticMarkup(await PrivacyPage());
  expect(on).toContain(SELL_INTENT_PRIVACY_LINE);
  expect(on).toContain("No compartimos tus datos con ninguna agencia sin que lo marques");
  // The server events (10/12) are newer than both versions of the agencies line.
  expect(off).toContain("10 de diciembre de 2026");
  expect(on).toContain("10 de diciembre de 2026");
});

it("lists the optional mobile and where to change it", async () => {
  const html = renderToStaticMarkup(await PrivacyPage());
  expect(html).toContain("Tu celular, si nos lo dejás");
  expect(html).toContain("Mis datos");
});

it("agencias: the «Quiero que me contacten» line shows only with the sales channel on", async () => {
  for (const dealerProgram of [undefined, { enabled: false, channelEnabled: true }, { enabled: true, channelEnabled: false }]) {
    mocks.config.mockResolvedValue({ sellIntent: { ask: true, agenciesContact: false }, dealerProgram });
    expect(renderToStaticMarkup(await PrivacyPage())).not.toContain("Quiero que me contacten");
  }
  mocks.config.mockResolvedValue({ sellIntent: { ask: true, agenciesContact: false }, dealerProgram: { enabled: true, channelEnabled: true, manualConfirmDays: 7, demandMinCount: 3 } });
  const on = renderToStaticMarkup(await PrivacyPage());
  expect(on).toContain(DEALER_CONTACT_PRIVACY_LINE.replace(/«/g, "«"));
});

it("names what Meta, X and GA4 get from the server, and that «Rechazar» stops it", async () => {
  const html = renderToStaticMarkup(await PrivacyPage());
  expect(html).toContain("le mandamos tu email y tu celular cifrados con un hash");
  expect(html).not.toContain("sin tu email ni el contenido de tus búsquedas");
  expect(html).not.toContain("No se lo pasamos a nadie sin tu permiso");
  expect(html).toContain("y a Meta cifrado para");
  expect(html).toContain("Sin tu email, tu teléfono ni el contenido de tus búsquedas");
  expect(html).toContain("tampoco le contamos a Meta, X ni Google Analytics lo que hacés desde nuestro servidor");
});
