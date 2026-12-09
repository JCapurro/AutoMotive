import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

import { URL_LIKE } from "./copy";
import { MONEY } from "./guides";

/**
 * Safari before 16.4 (every iPhone left on iOS 15) can't parse a regex with a
 * lookbehind: the whole chunk fails, React never starts and no button on the
 * page answers. The browsers we build for are package.json's browserslist;
 * scripts/check-browser-compat.mjs checks the built chunks.
 */
const ROOT = path.resolve(__dirname, "..");
const SHIPPED = ["app", "components", "lib", "proxy.ts"];
const LOOKBEHIND = /\(\?<[=!]/;

function sources(entry: string): string[] {
  const full = path.join(ROOT, entry);
  if (statSync(full).isFile()) return [full];
  return readdirSync(full).flatMap((name) => sources(path.join(entry, name)));
}

describe("browser compatibility", () => {
  it("has no regex lookbehind in code that reaches the browser", () => {
    const offenders = SHIPPED.flatMap(sources)
      .filter((file) => /\.(ts|tsx|js|mjs)$/.test(file) && !/\.test\.tsx?$/.test(file))
      .filter((file) => LOOKBEHIND.test(readFileSync(file, "utf8")))
      .map((file) => path.relative(ROOT, file));
    expect(offenders).toEqual([]);
  });

  // The rules as the worker writes them, with lookbehind (Node reads them fine).
  const WORDS = String.raw`(?:\$|(?<![a-z])(?:u\$s|u\$d|usd|us\$|ars|pesos?|dolares?|lucas|palos))`;
  const NUMBER = String.raw`\d[\d.,]*(?:\s*(?:mil|millones?|k))?`;
  const MONEY_LOOKBEHIND = new RegExp(`${WORDS}\\s*${NUMBER}|${NUMBER}\\s*${WORDS}(?![a-z])`);
  const URL_LOOKBEHIND = /https?:\/\/|(?<![\p{L}\p{N}_-])www\.|(?<![\p{L}\p{N}_-])wa\.me(?![\p{L}\p{N}_])|@|(?<![\p{L}\p{N}_-])[\p{L}\p{N}_-]+\.(?:com|net|org|ar|io|me|app|co|ly|info|link|site|online|store|shop)(?![\p{L}\p{N}_])/u;

  // Deterministic: the same texts on every run.
  function texts(pieces: string[], count: number): string[] {
    let seed = 42;
    const next = () => (seed = (seed * 1103515245 + 12345) % 2 ** 31) / 2 ** 31;
    return Array.from({ length: count }, () =>
      Array.from({ length: 1 + Math.floor(next() * 6) }, () => pieces[Math.floor(next() * pieces.length)]).join(""),
    );
  }

  it("says the same about money as the worker's rule", () => {
    const pieces = ["1", "300", "1.500", "10,5", " ", "  ", "$", "usd", "u$s", "us$", "ars", "peso", "pesos", "dolares", "lucas", "palos",
      "mil", "millones", "k", "a", "x", "km", "unos ", "sale ", "-", "(", "\n"];
    const cases = [
      ...texts(pieces, 20000),
      "el service sale usd 1.500", "unos $ 300.000", "300 mil pesos", "services cada 10.000 km", "1pesos", "300milpesos",
      "300kusd", "300k usd", "300 kusd", "ausd 300", "usd300", "pesosusd 1", "1500 dolares", "$300k", "1.500 $", "300 mil$",
    ];
    for (const text of cases) expect([text, MONEY.test(text)]).toEqual([text, MONEY_LOOKBEHIND.test(text)]);
  });

  it("says the same about links as the worker's rule", () => {
    const pieces = ["www.", "wa.me", "wa.mex", "auto", ".com", ".ar", ".comx", "-", "_", "@", "http://", "https://", " ", "ñ", "1", ".", "x", "\n", "é"];
    const cases = [...texts(pieces, 20000), "www.x", "-www.x", "awww.x", "wa.me/1", "xwa.me", "auto.com.ar", "mi-auto.com", "hola."];
    for (const text of cases) expect([text, URL_LIKE.test(text)]).toEqual([text, URL_LOOKBEHIND.test(text)]);
  });
});
