import { expect, type Page, test } from "@playwright/test";

import { signUp } from "./support/auth";
import { query } from "./support/db";
import { E2E_EMAIL_DOMAIN } from "./support/env";
import { clearGuidePrices, seedGuidePrices, setGuidePrices } from "./support/guide-prices";

/**
 * «Precios publicados» in the guides (20270127120000_guide_prices):
 *   * with app_config.guide_prices off, the guide is as before (no block);
 *   * switched on from /admin/config, the guide shows it at once (the save
 *     revalidates the ISR pages): title, rows newest first, the older years
 *     folded, the note and the link to the page's single form;
 *   * a model with too few listings per year shows no block.
 * On desktop and on a 375 px phone (the `mobile` project), with no horizontal scroll.
 */

test.describe.configure({ mode: "serial" });

async function expectNoHorizontalScroll(page: Page) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow, `horizontal overflow on ${page.url()}`).toBeLessThanOrEqual(0);
}

/** Saves app_config.guide_prices from /admin/config, as Juan would. */
async function saveSwitch(page: Page, enabled: boolean) {
  await page.goto("/admin/config#guide_prices");
  const card = page.locator("li#guide_prices");
  const save = card.getByRole("button", { name: "Guardar cambios" });
  // Typed before hydration, the text would be lost: retry until the form sees the change.
  await expect(async () => {
    await card.getByLabel("guide_prices", { exact: true }).fill(JSON.stringify({ enabled, min_n: 8, min_years: 2 }, null, 2));
    await expect(save).toBeEnabled({ timeout: 1_000 });
  }).toPass();
  await save.click();
  await expect(page.getByText("Configuración guardada")).toBeVisible();
}

test.beforeAll(async () => {
  await seedGuidePrices();
  // The opposite of the first save below, so that save changes something and revalidates.
  await setGuidePrices(true);
});

test.afterAll(async () => {
  await setGuidePrices(false);
  await clearGuidePrices();
});

test("Guías: precios publicados detrás de guide_prices", async ({ page }, testInfo) => {
  const email = `guide-prices-${testInfo.project.name}-${Date.now()}@${E2E_EMAIL_DOMAIN}`;
  await signUp(page, email);
  await query(`update public.profiles set role = 'admin' where email = $1`, [email]);

  await test.step("apagado: la guía queda como antes", async () => {
    await saveSwitch(page, false);
    const response = await page.goto("/guias/fiat/palio");
    expect(response?.status()).toBe(200);
    await expect(page.getByRole("heading", { level: 1, name: "Fiat Palio usado: guía orientativa para revisarlo" })).toBeVisible();
    await expect(page.getByTestId("guide-summary")).toBeVisible();
    await expect(page.getByTestId("guide-notice")).toBeVisible();
    await expect(page.getByTestId("guide-prices")).toHaveCount(0);
    expect(await page.content()).not.toContain("¿Cuánto piden");
  });

  await test.step("prendido: tabla, años anteriores plegados, nota y link", async () => {
    await saveSwitch(page, true);
    await page.goto("/guias/fiat/palio");
    const block = page.getByTestId("guide-prices");
    await expect(block.getByRole("heading", { level: 2, name: "¿Cuánto piden por un Fiat Palio?" })).toBeVisible();
    await expect(block.getByTestId("guide-prices-meta")).toHaveText(/^\d[\d.]* avisos publicados · actualizado el \d+ de \w+$/);
    // A four-digit count and the date fit one line, at 375 px too.
    await expect(block.getByTestId("guide-prices-meta")).toHaveText(/^1\.140 avisos/);
    expect(await block.getByTestId("guide-prices-meta").evaluate((el) => el.getBoundingClientRect().height / parseFloat(getComputedStyle(el).lineHeight))).toBeLessThan(1.5);
    // Right after «En resumen», before the notice.
    expect(await page.evaluate(() => {
      const summary = document.querySelector('[data-testid="guide-summary"]');
      const prices = document.querySelector('[data-testid="guide-prices"]');
      const notice = document.querySelector('[data-testid="guide-notice"]');
      return Boolean(summary && prices && notice
        && summary.compareDocumentPosition(prices) & Node.DOCUMENT_POSITION_FOLLOWING
        && prices.compareDocumentPosition(notice) & Node.DOCUMENT_POSITION_FOLLOWING);
    })).toBe(true);
    for (const name of ["Año", "Piden", "La mitad pide entre", "Km"]) {
      await expect(block.getByRole("columnheader", { name }).first()).toBeVisible();
    }
    // 15 years: 8 in sight, newest first, the other 7 folded but in the HTML.
    const rows = block.getByTestId("guide-prices-row");
    await expect(rows).toHaveCount(15);
    await expect(rows.first().getByRole("rowheader")).toHaveText("2017");
    const older = block.getByTestId("guide-prices-older");
    await expect(older.getByTestId("guide-prices-row")).toHaveCount(7);
    await expect(older.getByTestId("guide-prices-row").first()).toBeHidden();
    await older.getByText("Ver los años anteriores").click();
    await expect(older.getByTestId("guide-prices-row").last().getByRole("rowheader")).toHaveText("2003");
    await expect(rows.first()).toContainText(/USD \d{1,2}\.\d00/);
    await expect(block.getByTestId("guide-prices-note")).toHaveText(/^Son precios publicados en Mercado Libre y otros sitios, en dólares/);
    await expectNoHorizontalScroll(page);
    const link = block.getByTestId("guide-prices-cta");
    await expect(link).toHaveText("Avisame cuando aparezca uno");
    await expect(link).toHaveAttribute("href", "#crear-busqueda");
    await link.click();
    await expect(page).toHaveURL(/#crear-busqueda$/);
    await expect.poll(async () => (await query(
      `select 1 from public.events where name = 'guide_prices_cta_clicked' and props->>'model' = 'Palio' and created_at > now() - interval '10 minutes'`,
    )).length).toBeGreaterThan(0);
  });

  await test.step("dos años: sin plegar, el nuevo en 0 km", async () => {
    await page.goto("/guias/kia/k3");
    const block = page.getByTestId("guide-prices");
    await expect(block.getByRole("heading", { name: "¿Cuánto piden por un Kia K3?" })).toBeVisible();
    await expect(block.getByTestId("guide-prices-row")).toHaveCount(2);
    await expect(block.getByTestId("guide-prices-older")).toHaveCount(0);
    const newest = block.getByTestId("guide-prices-row").first();
    await expect(newest.getByRole("rowheader")).toHaveText("2026");
    await expect(newest).toContainText("USD 28.500");
    await expect(newest).toContainText("28.000 y 29.000");
    await expect(newest).toContainText("0 km");
    await expectNoHorizontalScroll(page);
  });

  await test.step("sin datos suficientes: sin bloque", async () => {
    const response = await page.goto("/guias/suzuki/grand-vitara");
    expect(response?.status()).toBe(200);
    await expect(page.getByTestId("guide-summary")).toBeVisible();
    await expect(page.getByTestId("guide-prices")).toHaveCount(0);
  });
});
