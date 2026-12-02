import { describe, expect, it } from "vitest";

import { AssistedOutput, draftToValues, zoneFromText, zonePlace } from "./assisted";
import { SearchInput, type SearchValues } from "./search-form";

const CABA = "Ciudad de Buenos Aires, CABA";

describe("zonas del alta asistida (2026-12-01)", () => {
  it("«en Capital Federal» es CABA, no Federal (Entre Ríos) — búsqueda 1085", () => {
    expect(zoneFromText("Capital Federal").location?.label).toBe(CABA);
  });

  it("«en San Isidro» es San Isidro (GBA), no todo el país — búsqueda 1086", () => {
    const { location, note } = zoneFromText("San Isidro");
    expect(location?.label).toBe("San Isidro, Buenos Aires");
    expect(location?.lat).toBeCloseTo(-34.47, 1);
    expect(location?.lon).toBeCloseTo(-58.53, 1);
    expect(note).not.toContain("no está en nuestra lista");
  });

  it.each([
    "Capital Federal", "capital federal", "Capital", "CABA", "C.A.B.A.", "Ciudad de Buenos Aires",
    "Ciudad Autónoma de Buenos Aires", "Cap. Fed.", "Capital Federal, Buenos Aires", "Palermo", "Belgrano",
    "Caballito", "Villa Urquiza", "Núñez", "Parque Avellaneda", "Flores", "Barrio Norte", "Puerto Madero",
  ])("%s → CABA", (text) => {
    expect(zonePlace(text)?.label).toBe(CABA);
  });

  it.each([
    ["San Isidro", "San Isidro"], ["Martínez", "Martínez"], ["Olivos", "Olivos"], ["Vicente López", "Vicente López"],
    ["Tigre", "Tigre"], ["Nordelta", "Nordelta"], ["Pilar", "Pilar"], ["San Fernando", "San Fernando"],
    ["San Miguel", "San Miguel"], ["Morón", "Morón"], ["Ramos Mejía", "Ramos Mejía"], ["Haedo", "Haedo"],
    ["Castelar", "Castelar"], ["Ituzaingó", "Ituzaingó"], ["San Justo", "San Justo"], ["Caseros", "Caseros"],
    ["Avellaneda", "Avellaneda"], ["Lanús", "Lanús"], ["Banfield", "Banfield"], ["Lomas de Zamora", "Lomas de Zamora"],
    ["Adrogué", "Adrogué"], ["Quilmes", "Quilmes"], ["Bernal", "Bernal"], ["Canning", "Canning"],
    ["Monte Grande", "Monte Grande"], ["Temperley", "Temperley"], ["La Matanza", "La Matanza"],
    ["Villa Martelli", "Villa Martelli"], ["General Pacheco", "General Pacheco"], ["Ezpeleta", "Ezpeleta"],
    ["Rafael Castillo", "Rafael Castillo"], ["Lanús Oeste", "Lanús"], ["San Martín", "San Martín"],
    ["San Isidro, Buenos Aires", "San Isidro"], ["Pilar, provincia de Buenos Aires", "Pilar"],
  ])("%s → %s (GBA)", (text, city) => {
    const place = zonePlace(text);
    expect(place?.label).toBe(`${city}, Buenos Aires`);
    // Within the AMBA preset's 60 km of CABA.
    expect(Math.abs(place!.lat + 34.6)).toBeLessThan(0.5);
  });

  it("un nombre con provincia elegida sigue siendo esa provincia", () => {
    expect(zonePlace("San Isidro, Catamarca")?.label).toBe("San Isidro, Catamarca");
    expect(zonePlace("Pilar, Córdoba")?.label).toBe("Pilar, Córdoba");
    expect(zonePlace("Villa Urquiza, Entre Ríos")?.label).toBe("Villa Urquiza, Entre Ríos");
    expect(zonePlace("Federal, Entre Ríos")?.label).toBe("Federal, Entre Ríos");
    expect(zonePlace("Federal")?.label).toBe("Federal, Entre Ríos");
  });

  it("los lugares de siempre no cambian", () => {
    expect(zonePlace("Rosario")?.label).toMatch(/^Rosario/);
    expect(zonePlace("zona norte")?.label).toBe("Zona Norte (GBA)");
    expect(zonePlace("Zona Sur de GBA")?.label).toBe("Zona Sur (GBA)");
    expect(zonePlace("AMBA")?.label).toBe("AMBA");
    expect(zonePlace("Córdoba capital")?.label).toMatch(/^Córdoba, Córdoba$/);
    expect(zonePlace("La Plata")?.label).toBe("La Plata, Buenos Aires");
    expect(zonePlace("Villa Constitución")?.label).toMatch(/^Villa Constitución/);
  });

  it.each([
    ["Rosario, Santa Fe", /^Rosario, Santa Fe$/],
    ["Federal, Entre Ríos", /^Federal, Entre Ríos$/],
    ["San Isidro, Buenos Aires", /^San Isidro, Buenos Aires$/],
    ["Córdoba, Córdoba", /^Córdoba, Córdoba$/],
    ["Pilar, provincia de Buenos Aires", /^Pilar, Buenos Aires$/],
    ["Tigre, Bs As", /^Tigre, Buenos Aires$/],
    ["Quilmes, PBA", /^Quilmes, Buenos Aires$/],
    ["Rosario, Santa Fe, Argentina", /^Rosario, Santa Fe$/],
  ])("«%s» es una sola zona", (text, label) => {
    const { location, note } = zoneFromText(text);
    expect(location?.label).toMatch(label);
    expect(note).toBe(`Buscamos en ${location?.label}. Si querés otra zona, cambiala abajo.`);
  });

  it.each([
    ["Santa Fe o Buenos Aires", "Buenos Aires"],
    ["Rosario y Córdoba", "Córdoba"],
    ["Santa Fe, Buenos Aires", "Buenos Aires"],
    ["Rosario, Santa Fe o Córdoba", "Córdoba"],
  ])("«%s» siguen siendo dos zonas", (text, rest) => {
    const { note } = zoneFromText(text);
    expect(note).toContain("cada búsqueda sigue una zona");
    expect(note).toContain(`Para ${rest},`);
  });

  it("un lugar que no conocemos sigue avisando", () => {
    expect(zonePlace("Una zona que no existe")).toBeUndefined();
    const { location, note } = zoneFromText("Una zona que no existe");
    expect(location).toBeNull();
    expect(note).toBe("«Una zona que no existe» no está en nuestra lista de zonas: buscamos en todo el país. Si querés acotarla, cambiala abajo.");
  });
});

describe("draftToValues usa la misma lectura", () => {
  const BASE: SearchValues = SearchInput.parse({
    make: "x", model: "x", sources: ["mercadolibre"],
    location: { label: "Mi casa", lat: -34.5, lon: -58.5, radius_km: 30 },
    notification_frequency: "daily", notify_min_level: "high",
  });
  const draft = (location: string) => AssistedOutput.parse({ drafts: [{
    resolved: true, notes: [],
    values: {
      make: "Peugeot", model: "208", trim: "Feline", trim_strict: false, year_min: 2020, year_max: null,
      price_max: 22000, price_target: null, currency: "USD", km_max: 80000, km_target: null,
      transmission: "automatic", fuel: "", seller_type: "", location, locations: [location], radius_km: null,
    },
  }] }).drafts[0];

  it("Capital Federal → CABA", () => {
    expect(draftToValues(draft("Capital Federal"), BASE).values.location?.label).toBe(CABA);
  });

  it("San Isidro → San Isidro, Buenos Aires", () => {
    const { values, notes } = draftToValues(draft("San Isidro"), BASE);
    expect(values.location?.label).toBe("San Isidro, Buenos Aires");
    expect(notes).toEqual([]);
  });

  it("«Rosario, Santa Fe» es una zona, sin aviso", () => {
    const { values, notes } = draftToValues(draft("Rosario, Santa Fe"), BASE);
    expect(values.location?.label).toBe("Rosario, Santa Fe");
    expect(values.extra_locations).toEqual([]);
    expect(notes).toEqual([]);
  });

  const drafts = (locations: string[]) => AssistedOutput.parse({ drafts: [{
    ...draft(locations[0]), values: { ...draft(locations[0]).values, location: locations[0], locations },
  }] }).drafts[0];
  const zones = (locations: string[]) => {
    const { values, notes } = draftToValues(drafts(locations), BASE);
    return { labels: [values.location, ...values.extra_locations].filter(Boolean).map((z) => z!.label), notes };
  };

  it.each([
    [["Rosario", "Santa Fe"], "Rosario, Santa Fe"], // job 1236, búsqueda 1121
    [["San Isidro", "Buenos Aires"], "San Isidro, Buenos Aires"],
    [["Federal", "Entre Ríos"], "Federal, Entre Ríos"],
    [["Córdoba", "Córdoba"], "Córdoba, Córdoba"],
    [["Pilar", "provincia de Buenos Aires"], "Pilar, Buenos Aires"],
  ])("el worker separa %j: es una sola zona", (locations, label) => {
    expect(zones(locations)).toEqual({ labels: [label], notes: [] });
  });

  it.each([
    [["Santa Fe", "Buenos Aires"]],
    [["Rosario", "Córdoba"]],
    [["Pilar", "Córdoba"]],
  ])("%j siguen siendo dos zonas", (locations) => {
    expect(zones(locations).labels).toHaveLength(2);
  });

  it("«Santa Fe, Buenos Aires» siguen siendo dos lugares", () => {
    const { values } = draftToValues(draft("Santa Fe, Buenos Aires"), BASE);
    expect([values.location, ...values.extra_locations].filter(Boolean)).toHaveLength(2);
  });
});
