/**
 * «¿Está bien de precio?», fase 2 (docs/PLAN_ESTA_BIEN_DE_PRECIO.md §8):
 * /precio takes a pasted link or a car typed by hand. Pure: the page, its
 * actions and the tests share it. The page's rules are lib/price-check.ts's.
 */

export type PriceLookupConfig = {
  /** /precio answers (only with price_check.enabled too, since it sends to /precio/<code>); off: 404. */
  enabled: boolean;
  /** Lookups (links and forms) per IP and hour. */
  perIpHour: number;
  /** Lookups per day, everybody together. */
  perDay: number;
};

/** app_config.price_lookup; off without the row or when it couldn't be read. ml_per_day is the database's (price_lookup_request). */
export function priceLookupConfig(raw: unknown): PriceLookupConfig {
  const v = raw && typeof raw === "object" ? (raw as Record<string, unknown>) : {};
  const count = (key: string, fallback: number) => {
    const n = Number(v[key] ?? fallback);
    return Number.isInteger(n) && n >= 0 ? n : fallback;
  };
  return { enabled: v.enabled === true, perIpHour: count("per_ip_hour", 20), perDay: count("per_day", 1000) };
}

/** The web asks this long for a link the worker is reading. */
export const LOOKUP_WAIT_MS = 60_000;
export const LOOKUP_POLL_MS = 2_000;

export type PastedLink =
  /** A car's ad on Mercado Libre: read on demand when the base doesn't have it. */
  | { kind: "mercadolibre"; externalId: string; url: string }
  /** Another site we read: found in the base or not at all. */
  | { kind: "source"; sources: string[]; externalId: string | null; urlKey: string; facebook: boolean }
  /** A catalog page: it carries a product's id, not an ad's. */
  | { kind: "catalog" }
  /** Mercado Libre or a site we read, but not an ad's page. */
  | { kind: "not_ad" }
  | { kind: "other" }
  | { kind: "invalid" };

/** Sites read by collectors, by domain, and where the stored external_id is in the URL (null: the URL itself is the key). */
const SITES: Record<string, { sources: string[]; id: (url: URL) => string | null | undefined }> = {
  "kavak.com": { sources: ["kavak"], id: () => null },
  "autocosmos.com.ar": { sources: ["autocosmos"], id: () => null },
  "v6.com.ar": { sources: ["v6"], id: () => null },
  "carone.com.ar": { sources: ["carone"], id: () => null },
  "gruporandazzo.com": { sources: ["gruporandazzo"], id: () => null },
  "mardelusados.com": { sources: ["mardelusados"], id: () => null },
  "autocity.com.ar": { sources: ["autocity"], id: (u) => digits(u.searchParams.get("p")) ?? null },
  "deruedas.com.ar": { sources: ["deruedas"], id: (u) => digits(u.searchParams.get("cod")) },
  "rosariogarage.com": { sources: ["rosariogarage"], id: (u) => digits(u.searchParams.get("itmId")) },
  "usadossantafe.com.ar": { sources: ["usadossantafe"], id: (u) => /^\/aviso\/(\d+)\/?$/.exec(u.pathname)?.[1] },
};

const INSTAGRAM = ["onlycarsusados", "sc_clasificados"];

/** undefined: this URL isn't an ad's. */
function digits(value: string | null): string | undefined {
  return value && /^\d+$/.test(value) ? value : undefined;
}

const KNOWN_HOSTS = /^(?:[a-z0-9-]+\.)*(?:mercadolibre\.com\.ar|facebook\.com|fb\.com|fb\.me|instagram\.com|kavak\.com|autocosmos\.com\.ar|v6\.com\.ar|carone\.com\.ar|gruporandazzo\.com|mardelusados\.com|autocity\.com\.ar|deruedas\.com\.ar|rosariogarage\.com|usadossantafe\.com\.ar)(?=[/?#]|$)/i;

/** The first link of a pasted text («Mirá este https://…»), with or without https://. */
function firstUrl(text: string): URL | null {
  for (const word of text.slice(0, 2000).split(/\s+/)) {
    const candidate = /^https?:\/\//i.test(word) ? word : KNOWN_HOSTS.test(word) ? `https://${word}` : null;
    if (!candidate) continue;
    try {
      return new URL(candidate);
    } catch {
      return null;
    }
  }
  return null;
}

function onDomain(host: string, domain: string): boolean {
  return host === domain || host.endsWith(`.${domain}`);
}

export function parsePastedLink(text: string): PastedLink {
  const url = firstUrl(text.trim());
  if (!url) return { kind: "invalid" };
  const host = url.hostname.toLowerCase().replace(/^www\./, "");
  const path = url.pathname;

  if (onDomain(host, "mercadolibre.com.ar")) return mercadoLibre(url, host);
  if (onDomain(host, "facebook.com") || host === "fb.com" || host === "fb.me") {
    const id = /\/marketplace\/(?:[^/]+\/)?item\/(\d+)/.exec(path)?.[1];
    // A shared short link (/share/…) hides the ad's id: the form is the way.
    return { kind: "source", sources: id ? ["facebook"] : [], externalId: id ?? null, urlKey: "", facebook: true };
  }
  if (host === "instagram.com") {
    const m = /^\/(?:([A-Za-z0-9_.]+)\/)?(?:p|reel)\/([A-Za-z0-9_-]+)/.exec(path);
    return m ? { kind: "source", sources: INSTAGRAM, externalId: m[2], urlKey: "", facebook: false } : { kind: "not_ad" };
  }
  const domain = Object.keys(SITES).find((d) => onDomain(host, d));
  if (!domain) return { kind: "other" };
  const site = SITES[domain];
  const externalId = site.id(url);
  const urlKey = `${host}${path.replace(/\/+$/, "")}`.toLowerCase();
  if (externalId === undefined || (externalId === null && urlKey === host)) return { kind: "not_ad" };
  return { kind: "source", sources: site.sources, externalId, urlKey, facebook: false };
}

function mercadoLibre(url: URL, host: string): PastedLink {
  // Motorbikes, property: not cars.
  if (!/^(?:(?:auto|autos|articulo|vehiculos?)\.)?mercadolibre\.com\.ar$/.test(host)) return { kind: "not_ad" };
  const catalog = /\/(?:p|up)\/MLAU?\d+/i.test(url.pathname);
  let number: string | undefined;
  if (catalog) {
    // A catalog page says which ad it shows only in these parameters.
    const params = `${url.search}&${url.hash.replace(/^#/, "")}`;
    number = /(?:[?&#]wid=|item_id(?::|%3A))MLA-?(\d{7,15})(?!\d)/i.exec(params)?.[1];
    if (!number) return { kind: "catalog" };
  } else {
    number = /^\/MLA-?(\d{7,15})(?!\d)/i.exec(url.pathname)?.[1];
    if (!number) return { kind: "not_ad" };
  }
  const own = !catalog && host === "auto.mercadolibre.com.ar" && url.pathname.length <= 300;
  return {
    kind: "mercadolibre",
    externalId: `MLA${number}`,
    url: own ? `https://auto.mercadolibre.com.ar${url.pathname}` : `https://auto.mercadolibre.com.ar/MLA-${number}-_JM`,
  };
}

export type ManualCar = { make: string; model: string; year: number; km: number | null; price: number; currency: "USD" | "ARS" };
export type ManualField = "make" | "model" | "year" | "km" | "price";

/** «85.000», «85000 km», «USD 12.500» → 85000, 12500; null for anything that isn't a whole number. */
function wholeNumber(raw: string): number | null {
  const clean = raw.trim().replace(/^(?:u\$s|us\$|usd|ars|\$)\s*/i, "").replace(/\s*km$/i, "").replace(/[.\s]/g, "");
  return /^\d{1,12}$/.test(clean) ? Number(clean) : null;
}

/** The car itself, without a price: what the seller's page asks (lib/seller-price.ts). */
export type TypedCar = Pick<ManualCar, "make" | "model" | "year" | "km">;
export type CarField = Exclude<ManualField, "price">;
export const CAR_FIELDS: CarField[] = ["make", "model", "year", "km"];

export function parseTypedCar(input: Record<CarField, string>, thisYear = new Date().getFullYear()): { car: TypedCar } | { field: CarField } {
  const make = input.make.trim().replace(/\s+/g, " ");
  if (!make || make.length > 40) return { field: "make" };
  const model = input.model.trim().replace(/\s+/g, " ");
  if (!model || model.length > 40) return { field: "model" };
  const year = wholeNumber(input.year);
  if (year == null || year < 1950 || year > thisYear + 1) return { field: "year" };
  const km = input.km.trim() ? wholeNumber(input.km) : null;
  if (input.km.trim() && (km == null || km > 2_000_000)) return { field: "km" };
  return { car: { make, model, year, km } };
}

export function parseManualCar(
  input: Record<ManualField | "currency", string>,
  thisYear = new Date().getFullYear(),
): { car: ManualCar } | { field: ManualField } {
  const typed = parseTypedCar(input, thisYear);
  if ("field" in typed) return typed;
  const currency = input.currency === "ARS" ? "ARS" : "USD";
  const price = wholeNumber(input.price);
  if (price == null || price < (currency === "USD" ? 500 : 500_000)) return { field: "price" };
  return { car: { ...typed.car, price, currency } };
}

/** Why a link got no page. */
export type LookupProblem = "invalid" | "catalog" | "not_ad" | "other" | "facebook" | "gone" | "paused" | "not_car" | "limit";

/** Whether the form below is offered as the way on. */
export function offersForm(problem: LookupProblem): boolean {
  return problem === "catalog" || problem === "other" || problem === "facebook" || problem === "paused";
}

/** The page's texts. Juan approves them on the PR's screenshots. */
export const PRICE_LOOKUP_COPY = {
  title: "¿Está bien de precio?",
  intro: "Pegá el link de un auto usado y mirá su precio contra autos parecidos publicados.",
  metaDescription: "Pegá el link del aviso de un auto usado y mirá su precio contra autos parecidos publicados en Argentina.",
  linkLabel: "Pegá el link del aviso",
  linkPlaceholder: "https://auto.mercadolibre.com.ar/…",
  linkButton: "Ver el precio",
  searching: "Buscando el aviso…",
  reading: "Estamos leyendo el aviso. Puede tardar hasta un minuto.",
  offline: "No pudimos conectarnos. Revisá tu conexión y probá de nuevo.",
  problems: {
    invalid: "Pegá el link completo del aviso.",
    catalog: "Ese link es del catálogo, no de un aviso. Abrí la publicación y pegá su link, o cargá el auto a mano.",
    not_ad: "Ese link no es el aviso de un auto. Abrí el auto y pegá su link.",
    other: "No tenemos ese aviso. Cargá los datos del auto acá abajo.",
    facebook: "No tenemos ese aviso de Facebook. Cargá los datos del auto acá abajo.",
    gone: "Ese aviso ya no está disponible.",
    paused: "No pudimos leer el aviso ahora. Probá en un rato o cargá el auto a mano.",
    not_car: "Ese link no es el aviso de un auto. Abrí el auto y pegá su link.",
    limit: "Hiciste muchas consultas seguidas. Probá en un rato.",
  } satisfies Record<LookupProblem, string>,
  formTitle: "¿No tenés link? Cargá el auto",
  make: "Marca",
  model: "Modelo",
  year: "Año",
  km: "Kilómetros (opcional)",
  price: "Precio publicado",
  currency: "Moneda",
  usd: "Dólares",
  ars: "Pesos",
  formButton: "Comparar",
  comparing: "Comparando…",
  fieldErrors: {
    make: "Escribí la marca.",
    model: "Escribí el modelo.",
    year: "Escribí el año con cuatro números.",
    km: "Escribí los kilómetros solo con números.",
    price: "Escribí el precio publicado, solo con números.",
  } satisfies Record<ManualField, string>,
  notEnough: "Todavía no tenemos suficientes autos parecidos.",
  notEnoughCount: "Encontramos {n} y hacen falta {min} para comparar el precio publicado.",
  noRate: "Todavía no pudimos pasar el precio a dólares. Probá con el precio en dólares.",
  noKm: "Sin kilómetros, comparamos con autos de cualquier kilometraje.",
} as const;
