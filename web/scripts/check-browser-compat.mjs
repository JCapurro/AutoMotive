#!/usr/bin/env node
// After `next build`: fails when a browser chunk uses syntax that the oldest
// browsers in package.json's browserslist can't parse. One such chunk is enough
// for React to never start, and then no button on the page answers.
//
// What Safari 15.4 / Chrome 92 lack and a build can let through:
// - class static blocks `static { … }` (Safari 16.4, Chrome 94), e.g. from Next's own code
//   when the browserslist is missing;
// - regex lookbehind `(?<=…)` / `(?<!…)` (Safari 16.4): no compiler rewrites it, it has to
//   leave the source (lib/browser-compat.test.ts).
//
// Usage: node scripts/check-browser-compat.mjs [.next]
import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";

import { parse } from "acorn";

const dist = process.argv[2] ?? process.env.NEXT_DIST_DIR ?? ".next";
const root = path.join(dist, "static");
const LOOKBEHIND = /\(\?<[=!]/;

function files(dir) {
  return readdirSync(dir).flatMap((name) => {
    const full = path.join(dir, name);
    return statSync(full).isDirectory() ? files(full) : full.endsWith(".js") ? [full] : [];
  });
}

/** Every problem in one chunk, as «what at offset». */
function problems(code) {
  const found = [];
  let ast;
  try {
    ast = parse(code, { ecmaVersion: "latest", sourceType: "module", allowHashBang: true });
  } catch (error) {
    return [`no se pudo parsear: ${error.message}`];
  }
  const stack = [ast];
  while (stack.length) {
    const node = stack.pop();
    if (node.type === "StaticBlock") found.push(`bloque estático de clase en ${node.start}`);
    if (node.type === "Literal" && node.regex && LOOKBEHIND.test(node.regex.pattern)) found.push(`regex con lookbehind en ${node.start}`);
    if (node.type === "Literal" && typeof node.value === "string" && LOOKBEHIND.test(node.value)) found.push(`texto con lookbehind (¿new RegExp?) en ${node.start}`);
    if (node.type === "TemplateElement" && LOOKBEHIND.test(node.value.raw)) found.push(`template con lookbehind (¿new RegExp?) en ${node.start}`);
    for (const value of Object.values(node)) {
      if (Array.isArray(value)) value.forEach((child) => child && typeof child.type === "string" && stack.push(child));
      else if (value && typeof value.type === "string") stack.push(value);
    }
  }
  return found;
}

const chunks = files(root);
if (!chunks.length) {
  console.error(`No hay chunks en ${root}: corré next build antes.`);
  process.exit(1);
}
let bad = 0;
for (const file of chunks) {
  const found = problems(readFileSync(file, "utf8"));
  if (!found.length) continue;
  bad++;
  console.error(`${path.relative(process.cwd(), file)}\n  ${found.slice(0, 5).join("\n  ")}`);
}
if (bad) {
  console.error(`\n${bad} de ${chunks.length} chunks usan sintaxis que Safari 15.4 / Chrome 92 no entienden.`);
  process.exit(1);
}
console.log(`OK: ${chunks.length} chunks compatibles con el browserslist de package.json.`);
