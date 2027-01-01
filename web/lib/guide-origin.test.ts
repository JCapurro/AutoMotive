import { describe, expect, it } from "vitest";

import { guideCookieValue, parseGuideCookie } from "@/lib/guide-origin";

describe("the guide's cookie", () => {
  it("goes and comes back with the two slugs", () => {
    expect(parseGuideCookie(guideCookieValue("mercedes-benz", "clase-c"))).toEqual({ slugMake: "mercedes-benz", slugModel: "clase-c" });
  });

  it("is nothing when it is not two slugs", () => {
    for (const value of [undefined, "", "ford", "ford.", ".fiesta", "ford.fiesta.x", "Ford.Fiesta", "ford|fiesta", "ford.fie sta", `ford.${"a".repeat(81)}`]) {
      expect(parseGuideCookie(value), String(value)).toBeNull();
    }
  });
});
