/**
 * The visitor's market zone for /elegir (app_config.market_zones' regions),
 * from the place Vercel estimates for the request: no question, no lookup,
 * nothing stored. Unknown → null, and the page uses the whole country.
 */

/** ISO 3166-2:AR subdivision (x-vercel-ip-country-region) → market region. */
const REGION_BY_ISO: Record<string, string> = {
  C: "amba",
  X: "cordoba",
  S: "litoral", E: "litoral",
  W: "nea", N: "nea", H: "nea", P: "nea",
  M: "cuyo", J: "cuyo", D: "cuyo",
  A: "noa", T: "noa", Y: "noa", G: "noa", K: "noa", F: "noa",
  Q: "patagonia", R: "patagonia", U: "patagonia", Z: "patagonia", V: "patagonia", L: "patagonia",
};

const CABA = { lat: -34.6037, lon: -58.3816 };
/** The conurbano's 24 partidos lie within this of the Obelisco. */
const AMBA_KM = 50;

function km(a: { lat: number; lon: number }, b: { lat: number; lon: number }): number {
  const rad = Math.PI / 180;
  const dLat = (b.lat - a.lat) * rad;
  const dLon = (b.lon - a.lon) * rad;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLon / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(h));
}

export function zoneFromHeaders(headers: Pick<Headers, "get">): string | null {
  if (headers.get("x-vercel-ip-country") !== "AR") return null;
  const iso = (headers.get("x-vercel-ip-country-region") ?? "").trim().toUpperCase().replace(/^AR-/, "");
  if (iso === "B") {
    const latText = headers.get("x-vercel-ip-latitude")?.trim();
    const lonText = headers.get("x-vercel-ip-longitude")?.trim();
    if (!latText || !lonText) return null;
    const lat = Number(latText);
    const lon = Number(lonText);
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null;
    return km(CABA, { lat, lon }) <= AMBA_KM ? "amba" : "buenos_aires_resto";
  }
  return REGION_BY_ISO[iso] ?? null;
}
