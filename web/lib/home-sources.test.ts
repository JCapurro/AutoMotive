import { describe, expect, it } from "vitest";

import { SOURCES_NAMED, sourcesCopy } from "./home-sources";

const ELEVEN = [
  "MercadoLibre", "Kavak", "V6", "Facebook Marketplace", "Autocosmos", "Mardel Usados",
  "Rosario Garage", "Usados Santa Fe", "Autocity", "Car One", "Grupo Randazzo",
];

describe("the sources the home names", () => {
  it("names a short list whole", () => {
    expect(sourcesCopy(["MercadoLibre", "Kavak", "V6"])).toEqual({
      chips: ["MercadoLibre", "Kavak", "V6"],
      answer: "De las publicaciones de MercadoLibre, Kavak y V6. Cada cuánto revisamos cada portal depende del portal.",
    });
    expect(sourcesCopy(ELEVEN.slice(0, SOURCES_NAMED + 1)).chips).toHaveLength(SOURCES_NAMED + 1);
    expect(sourcesCopy(["MercadoLibre"]).answer).toBe("De las publicaciones de MercadoLibre. Cada cuánto revisamos cada portal depende del portal.");
  });

  it("names the first ones of a long list and counts the rest, so a regional site is never left out of the sentence", () => {
    const copy = sourcesCopy(ELEVEN);
    expect(copy.chips).toEqual(["MercadoLibre", "Kavak", "V6", "Facebook Marketplace", "Autocosmos", "y 6 más"]);
    expect(copy.answer).toBe("De las publicaciones de MercadoLibre, Kavak, V6, Facebook Marketplace, Autocosmos y 6 sitios más. Cada cuánto revisamos cada portal depende del portal.");
  });

  it("names none when they can't be read, rather than a list that may be wrong", () => {
    for (const names of [null, [], ["  "]]) {
      const copy = sourcesCopy(names);
      expect(copy.chips).toEqual([]);
      expect(copy.answer).toBe("De las publicaciones de portales y sitios de autos usados. Cada cuánto revisamos cada portal depende del portal.");
    }
  });

  it("counts a name once", () => {
    expect(sourcesCopy(["Kavak", "Kavak ", "V6"]).chips).toEqual(["Kavak", "V6"]);
  });
});
