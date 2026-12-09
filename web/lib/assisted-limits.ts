/**
 * The assisted search's limits and examples, apart from lib/assisted.ts (which
 * re-exports them): the public pages' form only needs these, and importing
 * lib/assisted.ts there would ship zod and the whole place list to the browser.
 */
export const ASSISTED_MIN_CHARS = 3;
export const ASSISTED_MAX_CHARS = 1000;

export const ASSISTED_EXAMPLES = [
  "Busco Fiesta Titanium manual 2016 a 2018 hasta USD 11.500 y menos de 150.000 km",
  "Fiesta Titanium o Polo Highline, 2017 en adelante, hasta 12 mil dólares",
  "Hilux SRV diésel automática, particular, hasta 35 millones, en zona norte",
];
