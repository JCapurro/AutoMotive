import { describe, expect, it } from "vitest";

import { zoneFromHeaders } from "@/lib/model-finder-zone";

const headers = (values: Record<string, string>) => new Headers(values);

describe("zoneFromHeaders", () => {
  it("maps the province to the market region", () => {
    expect(zoneFromHeaders(headers({ "x-vercel-ip-country": "AR", "x-vercel-ip-country-region": "X" }))).toBe("cordoba");
    expect(zoneFromHeaders(headers({ "x-vercel-ip-country": "AR", "x-vercel-ip-country-region": "C" }))).toBe("amba");
    expect(zoneFromHeaders(headers({ "x-vercel-ip-country": "AR", "x-vercel-ip-country-region": "S" }))).toBe("litoral");
    expect(zoneFromHeaders(headers({ "x-vercel-ip-country": "AR", "x-vercel-ip-country-region": "Q" }))).toBe("patagonia");
  });
  it("splits Buenos Aires by the distance to the city", () => {
    const ba = { "x-vercel-ip-country": "AR", "x-vercel-ip-country-region": "B" };
    expect(zoneFromHeaders(headers({ ...ba, "x-vercel-ip-latitude": "-34.66", "x-vercel-ip-longitude": "-58.56" }))).toBe("amba");
    expect(zoneFromHeaders(headers({ ...ba, "x-vercel-ip-latitude": "-38.00", "x-vercel-ip-longitude": "-57.55" }))).toBe("buenos_aires_resto");
    expect(zoneFromHeaders(headers(ba))).toBeNull();
  });
  it("is unknown outside Argentina or without a region", () => {
    expect(zoneFromHeaders(headers({ "x-vercel-ip-country": "UY", "x-vercel-ip-country-region": "MO" }))).toBeNull();
    expect(zoneFromHeaders(headers({ "x-vercel-ip-country": "AR" }))).toBeNull();
  });
});
