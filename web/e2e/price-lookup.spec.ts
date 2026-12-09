import path from "node:path";

import { expect, type Locator, type Page, test } from "@playwright/test";

import { resetAuthBrakes, signUp } from "./support/auth";
import { query, seedPriceCheck } from "./support/db";
import { E2E_EMAIL_DOMAIN } from "./support/env";

/**
 * «¿Está bien de precio?», fase 2 (docs/PLAN_ESTA_BIEN_DE_PRECIO.md §8):
 * /precio takes a pasted link or a car typed by hand. The worker is played by
 * updating its request row (worker/tests/test_price_lookup_postgres.py runs
 * the real one). With E2E_CAPTURE_DIR set, the phone project also saves a
 * screenshot of every state, for Juan to approve the texts.
 */

test.describe.configure({ mode: "serial" });

const run = Date.now().toString(36);
const mlNumber = () => `${Date.now()}`.slice(-10);
let ids: { target: number };
let saved: { key: string; value: unknown }[] = [];
let noPage = "";

async function setSwitches(lookup: Record<string, unknown> = {}, check: Record<string, unknown> = {}) {
  const upsert = `insert into public.app_config (key, value) values ($1, $2::jsonb) on conflict (key) do update set value = excluded.value`;
  await query(upsert, ["price_check", JSON.stringify({ enabled: true, share: false, reads_per_ip_minute: 0, ...check })]);
  await query(upsert, ["price_lookup", JSON.stringify({ enabled: true, per_ip_hour: 1000, per_day: 100000, ml_per_day: 100000, ...lookup })]);
}

async function capture(page: Page, name: string, target?: Locator) {
  const dir = process.env.E2E_CAPTURE_DIR;
  if (!dir || test.info().project.name !== "mobile") return;
  // The consent banner would cover the page. On a phone it waits for a scroll (a later
  // one would bring it up over the screenshot): call it up now and close it.
  await page.evaluate(() => window.dispatchEvent(new Event("scroll")));
  const reject = page.getByRole("button", { name: "Rechazar" });
  if (await reject.waitFor({ timeout: 1000 }).then(() => true, () => false)) await reject.click();
  const file = path.join(dir, `${name}.png`);
  if (target) await target.screenshot({ path: file, animations: "disabled" });
  else await page.screenshot({ path: file, fullPage: true, animations: "disabled" });
}

async function expectNoHorizontalScroll(page: Page) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow, `horizontal overflow on ${page.url()}`).toBeLessThanOrEqual(0);
}

const linkSection = (page: Page) => page.locator('section[aria-labelledby="price-lookup-link"]');
const formSection = (page: Page) => page.locator('section[aria-labelledby="price-lookup-car"]');

async function paste(page: Page, text: string) {
  await page.getByRole("textbox", { name: "Pegá el link del aviso" }).fill(text);
  await page.getByRole("button", { name: "Ver el precio" }).click();
}

async function fillCar(page: Page, car: { make: string; model: string; year: string; km: string; price: string; currency?: string }) {
  await page.getByLabel("Marca").fill(car.make);
  await page.getByLabel("Modelo").fill(car.model);
  await page.getByLabel("Año").fill(car.year);
  await page.getByLabel("Kilómetros (opcional)").fill(car.km);
  await page.getByLabel("Precio publicado").fill(car.price);
  await page.getByLabel("Moneda").selectOption(car.currency ?? "USD");
  await page.getByRole("button", { name: "Comparar" }).click();
}

test.beforeAll(async () => {
  saved = await query<{ key: string; value: unknown }>(`select key, value from public.app_config where key in ('price_check', 'price_lookup')`);
  ids = await seedPriceCheck(`lookup-${run}`);
  noPage = `https://auto.mercadolibre.com.ar/MLA-${mlNumber()}-ford-fiesta-_JM`;
});

test.beforeEach(async () => {
  await resetAuthBrakes();
  await query(`delete from public.auth_throttle where kind like 'price_lookup%'`);
  await setSwitches();
});

test.afterAll(async () => {
  for (const row of saved) await query(`update public.app_config set value = $2::jsonb where key = $1`, [row.key, JSON.stringify(row.value)]);
  await query(`delete from public.price_lookup_requests`);
  await query(`delete from public.events where user_id is null and (name like 'price_lookup%' or name = 'price_check_no_reference')`);
});

// The sitemap is cached for an hour (/admin revalidates it on saving): lib/guides.test.ts covers its entry.
test("apagada: 404; prendida: indexable", async ({ page }) => {
  await setSwitches({ enabled: false });
  expect((await page.goto("/precio"))?.status()).toBe(404);
  await setSwitches({}, { enabled: false });
  expect((await page.goto("/precio"))?.status()).toBe(404);
  await setSwitches();
  expect((await page.goto("/precio"))?.status()).toBe(200);
  await expect(page.locator('meta[name="robots"][content*="noindex"]')).toHaveCount(0);
  await expectNoHorizontalScroll(page);
  await capture(page, "01-inicio");
});

test("un aviso que tenemos lleva a su página", async ({ page }) => {
  const [listing] = await query<{ external_id: string }>(`select external_id from public.listings where id = $1`, [ids.target]);
  await query(`update public.listings set source = 'kavak', url = $2 where id = $1`, [ids.target, `https://www.kavak.com/ar/venta/${listing.external_id}`]);
  try {
    await page.goto("/precio");
    await paste(page, `Mirá https://kavak.com/ar/venta/${listing.external_id}/?utm=1`);
    await expect(page).toHaveURL(new RegExp(`/precio/${ids.target}-`));
    await expect(page.getByTestId("price-gap-line")).toBeVisible();
    await capture(page, "02-aviso-encontrado");
    await expect.poll(async () => (await query(
      `select 1 from public.events where name = 'price_lookup_car' and props->>'how' = 'link'
        and (props->>'listing_id')::bigint = $1 and props->>'source' = 'kavak' and props->>'model' is not null`,
      [ids.target])).length).toBeGreaterThan(0);
  } finally {
    await query(`update public.listings set source = 'mercadolibre', url = $2 where id = $1`, [ids.target, `https://example.test/${listing.external_id}`]);
  }
});

test("los links que no sirven dicen por qué", async ({ page }) => {
  await page.goto("/precio");
  const cases = [
    ["03-link-incompleto", "un golf 2017", "Pegá el link completo del aviso."],
    ["04-link-catalogo", "https://www.mercadolibre.com.ar/volkswagen-golf/p/MLA12345678", "Ese link es del catálogo"],
    ["05-link-no-es-aviso", "https://autos.mercadolibre.com.ar/volkswagen/golf/", "no es el aviso de un auto"],
    ["06-otro-sitio", "https://example.com/auto/1", "No tenemos ese aviso. Cargá los datos"],
    ["07-facebook", "https://www.facebook.com/marketplace/item/999999999999/", "No tenemos ese aviso de Facebook."],
  ];
  for (const [name, text, expected] of cases) {
    await paste(page, text);
    await expect(page.getByTestId("price-lookup-problem")).toContainText(expected);
    await capture(page, name, linkSection(page));
  }
  await expectNoHorizontalScroll(page);
});

test("Mercado Libre que no tenemos: se pide al worker y la web espera", async ({ page }) => {
  await page.goto("/precio");
  // Held, so «Buscando el aviso…» can be seen.
  let release!: () => void;
  const held = new Promise<void>((resolve) => (release = resolve));
  let first = true;
  await page.route("**/precio", async (route) => {
    if (first && route.request().method() === "POST") {
      first = false;
      await held;
    }
    await route.fallback();
  });
  await paste(page, noPage);
  await expect(page.getByTestId("price-lookup-waiting")).toHaveText("Buscando el aviso…");
  await capture(page, "08-buscando", linkSection(page));
  release();
  await expect(page.getByTestId("price-lookup-waiting")).toHaveText("Estamos leyendo el aviso. Puede tardar hasta un minuto.");
  await capture(page, "09-leyendo", linkSection(page));
  const [row] = await query<{ id: string; url: string; status: string }>(`select id, url, status from public.price_lookup_requests order by created_at desc limit 1`);
  expect(row.url).toBe(noPage);
  // The worker's answer: the ad was read into this listing.
  await query(`update public.price_lookup_requests set status = 'done', listing_id = $2 where id = $1`, [row.id, ids.target]);
  await expect(page).toHaveURL(new RegExp(`/precio/${ids.target}-`));
});

test("lo que contesta el worker cuando no hay aviso", async ({ page }) => {
  for (const [status, name, expected] of [
    ["gone", "10-aviso-terminado", "Ese aviso ya no está disponible."],
    ["paused", "11-probar-en-un-rato", "Probá en un rato o cargá el auto a mano."],
    ["not_car", "12-no-es-un-auto", "no es el aviso de un auto"],
  ]) {
    await query(`delete from public.price_lookup_requests`);
    await page.goto("/precio");
    await paste(page, noPage);
    await expect(page.getByTestId("price-lookup-waiting")).toContainText("Estamos leyendo");
    await query(`update public.price_lookup_requests set status = $1`, [status]);
    await expect(page.getByTestId("price-lookup-problem")).toContainText(expected);
    await capture(page, name, linkSection(page));
  }
});

test("el tope de consultas y la falta de conexión", async ({ page }) => {
  await setSwitches({ per_ip_hour: 0 });
  await page.goto("/precio");
  await paste(page, noPage);
  await expect(page.getByTestId("price-lookup-problem")).toContainText("Hiciste muchas consultas seguidas.");
  await capture(page, "13-muchas-consultas", linkSection(page));
  await fillCar(page, { make: "Ford", model: "Fiesta", year: "2017", km: "100000", price: "10300" });
  await expect(page.getByTestId("price-lookup-form-problem")).toContainText("Hiciste muchas consultas seguidas.");
  await capture(page, "14-formulario-muchas-consultas", formSection(page));

  await setSwitches();
  await page.goto("/precio");
  await page.route("**/precio", (route) => (route.request().method() === "POST" ? route.abort() : route.fallback()));
  await paste(page, noPage);
  await expect(page.getByTestId("price-lookup-problem")).toContainText("No pudimos conectarnos.");
  await capture(page, "15-sin-conexion", linkSection(page));
  await fillCar(page, { make: "Ford", model: "Fiesta", year: "2017", km: "100000", price: "10300" });
  await expect(page.getByTestId("price-lookup-form-problem")).toContainText("No pudimos conectarnos.");
});

test("el formulario marca el dato que no entiende", async ({ page }) => {
  await page.goto("/precio");
  const good = { make: "Ford", model: "Fiesta", year: "2017", km: "100000", price: "10300" };
  for (const [name, patch, expected] of [
    ["16-falta-marca", { make: "" }, "Escribí la marca."],
    ["17-falta-modelo", { model: "" }, "Escribí el modelo."],
    ["18-anio", { year: "17" }, "Escribí el año con cuatro números."],
    ["19-kilometros", { km: "mucho" }, "Escribí los kilómetros solo con números."],
    ["20-precio", { price: "a convenir" }, "Escribí el precio publicado, solo con números."],
  ] as const) {
    await fillCar(page, { ...good, ...patch });
    await expect(page.getByRole("alert").filter({ hasText: expected })).toBeVisible();
    await capture(page, name, formSection(page));
  }
});

test("a mano: compara, ofrece la búsqueda; sin km, en pesos y fuera de rango", async ({ page }) => {
  await page.goto("/precio");
  let release!: () => void;
  const held = new Promise<void>((resolve) => (release = resolve));
  let first = true;
  await page.route("**/precio", async (route) => {
    // The page view's event is a POST too: hold only the comparison.
    if (first && route.request().method() === "POST" && route.request().postData()?.includes("currency")) {
      first = false;
      await held;
    }
    await route.fallback();
  });
  await fillCar(page, { make: "ford", model: "fiesta", year: "2017", km: "100.000", price: "10.300" });
  await expect(page.getByRole("button", { name: "Comparando…" })).toBeVisible();
  await capture(page, "21-comparando", formSection(page));
  release();
  const result = page.getByTestId("price-lookup-result");
  await expect(result.getByTestId("price-gap-line")).toContainText("de lo que suelen pedir por autos parecidos");
  await expect(result.getByTestId("price-basis")).toContainText("Ford Fiesta");
  await expect(result.getByLabel("¿Qué auto buscás?")).toHaveValue("Busco un Ford Fiesta 2016 a 2018 hasta USD 10.300");
  await expectNoHorizontalScroll(page);
  await capture(page, "22-a-mano-resultado");

  await fillCar(page, { make: "Ford", model: "Fiesta", year: "2017", km: "", price: "12000000", currency: "ARS" });
  await expect(result.getByText("Sin kilómetros, comparamos con autos de cualquier kilometraje.")).toBeVisible();
  await capture(page, "23-a-mano-sin-km-en-pesos", result);

  await fillCar(page, { make: "Ford", model: "Fiesta", year: "2017", km: "100000", price: "40000" });
  await expect(result.getByTestId("price-check-unreliable")).toBeVisible();
  await capture(page, "24-a-mano-no-comparable", result);

  const rates = await query<{ date: string; kind: string; rate: string; source: string | null; fetched_at: string }>(
    `delete from public.fx_rates where kind = 'blue' returning date::text, kind, rate, source, fetched_at::text`);
  try {
    await fillCar(page, { make: "Ford", model: "Fiesta", year: "2017", km: "100000", price: "12000000", currency: "ARS" });
    await expect(result).toContainText("Todavía no pudimos pasar el precio a dólares.");
    await capture(page, "25-a-mano-sin-cotizacion", result);
  } finally {
    for (const r of rates) {
      await query(`insert into public.fx_rates (date, kind, rate, source, fetched_at) values ($1, $2, $3, $4, $5)`, [r.date, r.kind, r.rate, r.source, r.fetched_at]);
    }
  }
});

test("modelo con pocos parecidos: lo dice, ofrece la búsqueda y anota la demanda", async ({ page }) => {
  await page.goto("/precio");
  await fillCar(page, { make: "Lada", model: "Niva", year: "1995", km: "150000", price: "5000" });
  await expect(page.getByTestId("price-lookup-few")).toContainText("Todavía no tenemos suficientes autos parecidos.");
  await expect(page.getByTestId("price-lookup-few")).toContainText("Encontramos 0 y hacen falta 5");
  await expect(page.getByTestId("price-lookup-result").getByLabel("¿Qué auto buscás?")).toHaveValue("Busco un Lada Niva 1994 a 1996 hasta USD 5.000");
  await capture(page, "26-pocos-parecidos");
  await expect.poll(async () => (await query(
    `select 1 from public.events where name = 'price_check_no_reference' and props->>'model' = 'Niva'`)).length).toBeGreaterThan(0);
  await expect.poll(async () => (await query(
    `select 1 from public.events where name = 'price_lookup_car' and user_id is null and props->>'how' = 'manual'
      and props->>'model' = 'Niva' and props->>'year' = '1995' and props->>'km' = '150000'
      and props->>'price_usd' = '5000' and props->>'enough' = 'false'`)).length).toBeGreaterThan(0);
});

test("/admin/config muestra el interruptor", async ({ page }) => {
  const email = `price-lookup-admin-${run}@${E2E_EMAIL_DOMAIN}`;
  await signUp(page, email, "/app");
  await query(`update public.profiles set role = 'admin' where email = $1`, [email]);
  await page.goto("/admin/config");
  const heading = page.getByText("price_lookup", { exact: true }).first();
  await expect(heading).toBeVisible();
  await capture(page, "27-admin-config", page.locator("section, article, form, li, div").filter({ has: heading }).filter({ hasText: "pegar un link" }).last());
});
