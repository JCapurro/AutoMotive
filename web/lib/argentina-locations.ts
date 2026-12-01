import data from "@/lib/data/argentina-locations.json";
import { GBA_LOCALITIES } from "@/lib/data/gba-localities";
import type { Place } from "@/lib/locations";

function fold(text: string): string {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
}

/** Official Georef census localities, bundled so the selectors work offline. */
export const PROVINCES = data.provinces.map(([id, label]) => ({ id, label }));
export type City = Place & { provinceId: string; city: string; department: string };
export const CITIES: City[] = data.cities.filter((row) => row[2] !== "02").map((row) => {
  const [id, city, provinceId, department, lat, lon] = row as [string, string, string, string, number, number];
  const province = PROVINCES.find((p) => p.id === provinceId)!;
  return { id, city, provinceId, department, label: `${city}, ${province.label}`.slice(0, 80), lat, lon, radius: 30 };
});
// CABA is one city. Census communes should not appear as separate cities.
CITIES.push({ id: "caba", city: "Ciudad de Buenos Aires", provinceId: "02", department: "",
  label: "Ciudad de Buenos Aires, CABA", lat: -34.6037, lon: -58.3816, radius: 30 });
// GBA localities the census lacks («Martínez», «Banfield») or has only in other provinces («San Justo»).
for (const [city, lat, lon] of GBA_LOCALITIES) {
  if (CITIES.some((c) => c.provinceId === "06" && fold(c.city) === fold(city))) continue;
  CITIES.push({ id: `gba-${fold(city).replace(/ /g, "-")}`, city, provinceId: "06", department: "",
    label: `${city}, Buenos Aires`, lat, lon, radius: 30 });
}
CITIES.sort((a, b) => a.city.localeCompare(b.city, "es"));

export function cityById(id: string): City | undefined {
  return CITIES.find((city) => city.id === id);
}

export function citiesInProvince(id: string): City[] {
  return CITIES.filter((city) => city.provinceId === id);
}

export function cityByLocation(location: { label: string; lat: number; lon: number }): City | undefined {
  return CITIES.find((city) => city.lat === location.lat && city.lon === location.lon && city.label === location.label);
}


/** A province's capital, for «Chaco» or «en Misiones» (a province alone doesn't name a locality). */
const CAPITALS: Record<string, string> = {
  chaco: "Resistencia", corrientes: "Corrientes", misiones: "Posadas", formosa: "Formosa",
  "entre rios": "Paraná", "santa fe": "Santa Fe", cordoba: "Córdoba", tucuman: "San Miguel de Tucumán",
  salta: "Salta", jujuy: "San Salvador de Jujuy", "santiago del estero": "Santiago del Estero",
  catamarca: "San Fernando del Valle de Catamarca", "la rioja": "La Rioja", "san juan": "San Juan",
  mendoza: "Mendoza", "san luis": "San Luis", "la pampa": "Santa Rosa", neuquen: "Neuquén",
  "rio negro": "Viedma", chubut: "Rawson", "santa cruz": "Río Gallegos", "tierra del fuego": "Ushuaia",
};

/** The capital of the province the text names alone ("Chaco", "provincia de Chaco"); undefined otherwise. */
export function provinceCapital(text: string): City | undefined {
  const name = fold(text).replace(/^(la |el )?(provincia|prov) (de |del )?/, "").replace(/^(la |el )/, "");
  const capital = CAPITALS[name];
  const province = capital ? PROVINCES.find((p) => fold(p.label) === name) : undefined;
  return province ? citiesInProvince(province.id).find((c) => fold(c.city) === fold(capital)) : undefined;
}

/** The province the text names («San Isidro, Catamarca»); undefined if none. */
export function provinceInText(text: string): (typeof PROVINCES)[number] | undefined {
  const query = ` ${fold(text)} `;
  return PROVINCES.find((p) => query.includes(` ${fold(p.label)} `));
}

const CABA_CENTER = { lat: -34.6037, lon: -58.3816 };
/** The AMBA preset's radius (locations.ts): what counts as Gran Buenos Aires. */
const GBA_KM = 60;

function kmFromCaba(city: City): number {
  const rad = Math.PI / 180;
  const dLat = (city.lat - CABA_CENTER.lat) * rad;
  const dLon = (city.lon - CABA_CENTER.lon) * rad * Math.cos(CABA_CENTER.lat * rad);
  return 6371 * Math.hypot(dLat, dLon);
}

/**
 * The locality the text names. A name several provinces share («San Isidro»,
 * «Pilar») is the Gran Buenos Aires one when the text names no province, as
 * most searches are there; otherwise a shared name is not guessed.
 */
export function cityFromText(text: string): City | undefined {
  const query = ` ${fold(text)} `;
  const province = provinceInText(text);
  const named = CITIES.filter((c) => query.includes(` ${fold(c.city)} `));
  // «Pilar, Córdoba»: the province's name is not the locality when another one is named.
  const others = province ? named.filter((c) => fold(c.city) !== fold(province.label)) : named;
  const candidates = others.length ? others : named;
  if (!candidates.length) return undefined;
  const longest = Math.max(...candidates.map((c) => fold(c.city).length));
  const matches = candidates.filter((c) => fold(c.city).length === longest);
  const scoped = province ? matches.filter((c) => c.provinceId === province.id) : matches;
  if (scoped.length === 1) return scoped[0];
  if (province) return undefined;
  const gba = scoped.filter((c) => c.provinceId === "06" && kmFromCaba(c) <= GBA_KM);
  return gba.length === 1 ? gba[0] : undefined;
}
