import { createHmac } from "node:crypto";

import { expect, type Page, test } from "@playwright/test";

import { signUp } from "./support/auth";
import { query, seedPriceCheck } from "./support/db";
import { E2E_EMAIL_DOMAIN } from "./support/env";

/**
 * «¿Está bien de precio?», fase 1 (docs/PLAN_ESTA_BIEN_DE_PRECIO.md): the
 * public page /precio/<code> without a session, a code that isn't ours (404),
 * a gone listing, a down payment, a doubtful reference, the cap of reads per
 * IP, the switch off (404) and «Mandar por WhatsApp» in the listing page. On desktop and on a 375 px phone.
 */

test.describe.configure({ mode: "serial" });

/** As lib/alert-session.ts priceCheckCode (which is server-only): id-HMAC(v1:p:<id>)[0:9], base64url. */
function code(id: number): string {
  const secret = (process.env.ALERT_LINK_SECRET ?? "").trim();
  if (secret.length < 32) throw new Error("ALERT_LINK_SECRET (32+ characters) must be set for the e2e server and this spec");
  return `${id}-${createHmac("sha256", secret).update(`v1:p:${id}`).digest().subarray(0, 9).toString("base64url")}`;
}

let original: unknown = null;
let ids: { target: number; gone: number; down: number; far: number; noPrice: number };
const run = Date.now().toString(36);

/** reads_per_ip_minute 0 (no cap) unless a test sets it: every test here loads pages from the same IP. */
async function setSwitch(value: { enabled: boolean; share: boolean; reads_per_ip_minute?: number }) {
  await query(
    `insert into public.app_config (key, value) values ('price_check', $1::jsonb) on conflict (key) do update set value = excluded.value`,
    [JSON.stringify({ reads_per_ip_minute: 0, ...value })],
  );
}

async function events(name: string, listingId: number): Promise<number> {
  const rows = await query<{ n: string }>(
    `select count(*) as n from public.events where name = $1 and props->>'listing_id' = $2 and created_at > now() - interval '10 minutes'`,
    [name, String(listingId)],
  );
  return Number(rows[0].n);
}

async function expectNoHorizontalScroll(page: Page) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow, `horizontal overflow on ${page.url()}`).toBeLessThanOrEqual(0);
}

test.beforeAll(async () => {
  const [row] = await query<{ value: unknown }>(`select value from public.app_config where key = 'price_check'`);
  original = row?.value ?? { enabled: false, share: false };
  ids = await seedPriceCheck(run);
});

test.afterAll(async () => {
  await query(`update public.app_config set value = $1::jsonb where key = 'price_check'`, [JSON.stringify(original)]);
});

test("apagado: la página da 404", async ({ page }) => {
  await setSwitch({ enabled: false, share: false });
  const response = await page.goto(`/precio/${code(ids.target)}`);
  expect(response?.status()).toBe(404);
});

test("sin sesión: el precio contra parecidos, los cambios y el botón", async ({ page }) => {
  await setSwitch({ enabled: true, share: false });
  const response = await page.goto(`/precio/${code(ids.target)}`);
  expect(response?.status()).toBe(200);
  await expect(page.getByTestId("price-check-title")).toHaveText("Ford Fiesta Titanium 2017");
  await expect(page.getByText("¿Está bien de precio?").first()).toBeVisible();
  await expect(page.getByTestId("price-gap-line")).toContainText("de lo que suelen pedir por autos parecidos");
  await expect(page.getByTestId("price-basis")).toContainText("Lo comparamos con");
  await expect(page.getByTestId("price-check-age")).toContainText("Publicado hace 20 días");
  await expect(page.getByTestId("price-check-history")).toContainText("Bajó USD 1.500");
  await expect(page.getByTestId("price-check-outbound")).toHaveAttribute("href", /example\.test/);
  // noindex, and nothing of the seller or the description.
  await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/);
  const text = (await page.locator("main").innerText()).toLowerCase();
  expect(text).not.toContain("muy buen estado");
  for (const word of ["caro", "barato", "vale", "tasación", "precio real"]) expect(text).not.toMatch(new RegExp(`(^|[^\\p{L}])${word}([^\\p{L}]|$)`, "u"));
  await expectNoHorizontalScroll(page);
  await expect.poll(() => events("price_check_viewed", ids.target)).toBeGreaterThan(0);

  const form = page.locator("#landing-search");
  await expect(form.getByLabel("¿Qué auto buscás?")).toHaveValue("Busco un Ford Fiesta 2016 a 2018 hasta USD 10.300");
  await form.getByRole("button", { name: "Crear mi búsqueda" }).click();
  await expect(page.getByRole("dialog", { name: "¿A qué email te avisamos?" })).toBeVisible();
  await expect.poll(() => events("price_check_cta_started", ids.target)).toBeGreaterThan(0);
});

test("la vista previa es una imagen", async ({ request }) => {
  await setSwitch({ enabled: true, share: false });
  const response = await request.get(`/precio/${code(ids.target)}/opengraph-image`);
  expect(response.status()).toBe(200);
  expect(response.headers()["content-type"]).toContain("image/png");
});

test("un código que no es nuestro da 404", async ({ page }) => {
  await setSwitch({ enabled: true, share: false });
  const [id, sig] = code(ids.target).split("-");
  for (const bad of [`${id}-${"A".repeat(12)}`, `${ids.gone}-${sig}`, id, "hola"]) {
    expect((await page.goto(`/precio/${bad}`))?.status(), bad).toBe(404);
  }
});

test("terminado: dice «Ya no está disponible» y no compara", async ({ page }) => {
  await setSwitch({ enabled: true, share: false });
  await page.goto(`/precio/${code(ids.gone)}`);
  await expect(page.getByTestId("price-check-gone")).toContainText("Ya no está disponible.");
  await expect(page.getByTestId("price-analysis")).toHaveCount(0);
  await expect(page.getByTestId("price-check-outbound")).toHaveCount(0);
});

test("anticipo: lo dice y no compara", async ({ page }) => {
  await setSwitch({ enabled: true, share: false });
  await page.goto(`/precio/${code(ids.down)}`);
  await expect(page.getByTestId("price-analysis")).toContainText("parece un anticipo o una cuota");
  await expect(page.getByTestId("price-gap-line")).toHaveCount(0);
  await expect(page.locator("#landing-search").getByLabel("¿Qué auto buscás?")).toHaveValue("Busco un Ford Fiesta 2016 a 2018");
});

test("sin precio: lo dice y no compara", async ({ page }) => {
  await setSwitch({ enabled: true, share: false });
  await page.goto(`/precio/${code(ids.noPrice)}`);
  await expect(page.getByTestId("price-analysis")).toContainText("Este aviso no publica el precio");
  await expect(page.getByTestId("price-gap-line")).toHaveCount(0);
});

test("referencia dudosa: más allá de max_gap_pct no compara", async ({ page }) => {
  await setSwitch({ enabled: true, share: false });
  await page.goto(`/precio/${code(ids.far)}`);
  await expect(page.getByTestId("price-check-unreliable")).toHaveText("Todavía no podemos comparar este precio con autos parecidos.");
  await expect(page.getByTestId("price-gap-line")).toHaveCount(0);
});

test("pasado el tope por IP, la página sigue sin la comparación", async ({ page }) => {
  await query(`delete from public.auth_throttle where kind = 'price_check_ip'`);
  await setSwitch({ enabled: true, share: false, reads_per_ip_minute: 1 });
  await page.goto(`/precio/${code(ids.target)}`);
  await expect(page.getByTestId("price-gap-line")).toBeVisible();
  const second = await page.goto(`/precio/${code(ids.target)}`);
  expect(second?.status()).toBe(200);
  await expect(page.getByTestId("price-check-busy")).toHaveText("Probá de nuevo en un minuto para ver cómo está de precio.");
  await expect(page.getByTestId("price-gap-line")).toHaveCount(0);
  await expect(page.getByTestId("price-check-title")).toHaveText("Ford Fiesta Titanium 2017");
  await query(`delete from public.auth_throttle where kind = 'price_check_ip'`);
});

test("la ficha suma «Mandar por WhatsApp» solo con share", async ({ page }) => {
  const email = `price-share-${run}@${E2E_EMAIL_DOMAIN}`;
  await signUp(page, email, "/app");
  await setSwitch({ enabled: true, share: false });
  await page.goto(`/app/listings/${ids.target}`);
  await expect(page.getByTestId("price-analysis")).toBeVisible();
  await expect(page.getByTestId("listing-share")).toHaveCount(0);

  await setSwitch({ enabled: true, share: true });
  await page.goto(`/app/listings/${ids.target}`);
  const share = page.getByTestId("listing-share");
  await expect(share).toBeVisible();
  await expect(share).toContainText("WhatsApp", { useInnerText: true });
  // The phone's fixed bar still fits the screen with the label.
  const view = await page.getByRole("link", { name: "Ver publicación" }).boundingBox();
  expect(view!.x + view!.width).toBeLessThanOrEqual(page.viewportSize()!.width);
  const href = decodeURIComponent((await share.getAttribute("href")) ?? "");
  expect(href).toContain("https://wa.me/?text=Ford Fiesta Titanium 2017, USD 10.300. Mirá cómo está de precio: ");
  expect(href).toContain(`/precio/${code(ids.target)}`);
});
