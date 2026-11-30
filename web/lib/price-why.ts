/**
 * «¿Por qué a este precio?» (docs/superpowers/specs/2026-11-27-por-que-a-este-precio-design.md §5.3–§5.5).
 *
 * A pure function: the verdict in one line and up to three reasons, each with where it comes from
 * («Según el vendedor», «Datos del aviso», «Dólar»). When the listing is cheaper than its comparables
 * and nothing explains it, the block says so and turns it into questions for the seller.
 *
 * Rules (§5.5): we never state the car's condition; a seller's claim is quoted literally; an effect is
 * told only with enough listings, as «se publican cerca de N % más baratos», never as what it should
 * cost. The block only shows for a listing below its comparables.
 *
 * What the text declares: the AI's reading (description_facts v2/v3, only with its citation) when the
 * listing has one, else the same rough reading of the words as worker/intelligence/price_signals.py
 * (tools/compare_car.py's regexes), quoting the ad's own words.
 */
import type { PriceGap } from "@/lib/price-gap";
import { hasNetDrop, type PriceTrack } from "@/lib/price-track";
import { declaredDefects, readFacts, type DescriptionListing } from "@/lib/description";

export type PriceWhySource = "Según el vendedor" | "Datos del aviso" | "Dólar";
export type PriceWhyReason = { source: PriceWhySource; signal: Signal; text: string; quote: string | null; effect: string | null };
export type PriceWhy = {
  verdict: string;
  reasons: PriceWhyReason[];
  /** No reason found: the block asks the seller instead. */
  unexplained: boolean;
  questions: string[];
  /** The card's and the alert's line: «10 % abajo · el vendedor declara detalles de chapa». */
  line: string;
};
export type Signal = "damage" | "pending" | "urgent" | "gnc" | "dollar" | "drops";
export type SignalEffect = { n: number; median?: number; vs_all?: number };
export type EffectsSet = { n: number; signals?: Record<string, SignalEffect> };
/** fair_value_runs.stats.effects (worker/intelligence/price_signals.py). */
export type PriceWhyEffects = { v?: number; min_n?: number; general?: EffectsSet; by_model?: Record<string, EffectsSet> };

/** app_config.price_why: each piece on only when explicitly true. */
export type PriceWhySwitches = { detail: boolean; card: boolean; email: boolean; effects: boolean; agency: boolean };
export function priceWhySwitches(raw: unknown): PriceWhySwitches {
  const v = record(raw);
  return { detail: v.detail === true, card: v.card === true, email: v.email === true, effects: v.effects === true, agency: v.agency === true };
}

export const MAX_REASONS = 3;
export const MAX_QUESTIONS = 3;
/** Under this many points an effect is not told. */
export const MIN_EFFECT_POINTS = 1;
/** A peso listing whose dollars fell this much with the same peso price. */
export const MIN_DOLLAR_DROP_PCT = 3;

const EFFECT_TEXT: Record<string, string> = {
  damage: "Los avisos que declaran detalles se publican cerca de {n} % más baratos.",
  pending: "Los avisos con algo pendiente se publican cerca de {n} % más baratos.",
  urgent: "Los avisos que declaran urgencia se publican cerca de {n} % más baratos.",
  gnc: "Los avisos con GNC se publican cerca de {n} % más baratos.",
};

// ---------------------------------------------------------------------------
// The words (same regexes as worker/tools/compare_car.py and intelligence/price_signals.py)
// ---------------------------------------------------------------------------

// A negation just before (same clause, up to 30 chars), a lone 0 included («0 gastos pendientes», never «2.0»).
// Twin of worker intelligence/description_state.py _NEGATOR (shared cases: worker/tests/fixtures/price_why/signals.json).
const NEGATOR = /(?:\b(?:sin|no|nunca|jamas|ni|ningun[oa]?|nada|libres?(?: de)?|al dia (?:de|con)|cero)\b|(?:^|[^\d.,])0(?![\d.,]))[^.;,\n]{0,30}$/;   // no lookbehind: Safari < 16.4
const DAMAGE = new RegExp(
  String.raw`\b(choque[sd]?|chocad[oa]s?|colision\w*|golpe[s]?|golpead[oa]s?|abollad\w*|abolladura\w*|raspon\w*|` +
    String.raw`rayon(?:es)?|rayad[oa]s?|rayas?|granizo|granizad[oa]s?|repintad[oa]s?|repintur\w*|despintad\w*|` +
    String.raw`oxid\w*|rotur\w*|` +
    String.raw`detalles? (?:de|en|en la|de la|del?) (?:chapa|pintura|carroceria|parag\w+|estetic\w+)|detalles? estetic\w+|` +
    String.raw`chapa y pintura a)\b`, "g");
const PENDING = new RegExp(
  String.raw`\b(pendientes?|a (?:realizar|cambiar|reparar|arreglar|hacer|renovar|regularizar)|por (?:hacer|cambiar|reparar|arreglar)|` +
    String.raw`faltan?|hay que|vencid[oa]s?|deudas?|` +
    // «necesita / requiere» only with a repair within two words («quien necesita un vehículo» is not one).
    String.raw`(?:necesita|requiere)\s+(?:\w+\s+){0,2}?(?:cambi\w*|repar\w*|arregl\w*|service|servicio|pintura|chapa|` +
    String.raw`embrague|cubiertas?|neumaticos?|bateria|distribucion|frenos?|amortiguador\w*|tren delantero|mantenimiento))\b`, "g");
// «liquido» is also the fluid: not before «refrigerante», «de frenos», «hidráulico», «limpiaparabrisas»…
const URGENT = /\b(urgente|urgencia|liquido(?! (?:refrigerante|de |hidraulic\w*|limpia\w*|lava\w*))|me voy del pais|me mudo|por viaje|necesito vender|vendo ya)\b/g;
const GNC = /\b(gnc|equipo de gas)\b/g;
const APTO = /\b(apto|preparado)\s+(para\s+)?$/;   // «apto (para) GNC» is not GNC
const MIN_DESCRIPTION_CHARS = 15;
const SNIPPET_AFTER = 30;
const SNIPPET_MAX = 90;

type Folded = { text: string; index: number[] };

/** Lowercase without accents, with each folded char's index in the original (to quote the ad's own words). */
export function foldWithIndex(original: string): Folded {
  const parts: string[] = [];
  const index: number[] = [];
  for (let i = 0; i < original.length; i++) {
    const code = original.charCodeAt(i);
    if (code < 128) {
      // ASCII: NFD and the accent strip change nothing; most of an ad's text, so no normalize() per char.
      parts.push(code >= 65 && code <= 90 ? String.fromCharCode(code + 32) : original[i]);
      index.push(i);
      continue;
    }
    const f = original[i].normalize("NFD").replace(/\p{Mn}/gu, "").toLowerCase();
    for (const c of f) {
      parts.push(c);
      index.push(i);
    }
  }
  return { text: parts.join(""), index };
}

/** The first match of `pattern` not negated just before, as the ad's own words up to the end of its clause. */
function firstHit(pattern: RegExp, original: string, skip?: RegExp, folded?: Folded): string | null {
  const { text, index } = folded ?? foldWithIndex(original);
  const re = new RegExp(pattern.source, "g");
  for (let m = re.exec(text); m; m = re.exec(text)) {
    const before = text.slice(Math.max(0, m.index - 40), m.index);
    if (NEGATOR.test(before) || skip?.test(before)) continue;
    const tail = text.slice(m.index, m.index + m[0].length + SNIPPET_AFTER);
    const clause = tail.split(/[;\n]|\.(?!\d)/)[0];   // the clause ends at «.», never the one of «84.000»
    let cut = clause.trimEnd();
    // Cut before the clause ends: back to a whole word, and say it goes on.
    const more = clause.length === tail.length && m.index + tail.length < text.length;
    if (more) {
      const space = cut.lastIndexOf(" ");
      if (space >= m[0].length) cut = cut.slice(0, space);
    }
    const start = index[m.index];
    const end = index[Math.min(m.index + cut.length, index.length) - 1] + 1;
    const quote = original.slice(start, end).trim();
    return clip(more ? `${quote}…` : quote);
  }
  return null;
}

function clip(s: string): string {
  const t = s.replace(/\s+/g, " ");
  return t.length <= SNIPPET_MAX ? t : `${t.slice(0, SNIPPET_MAX - 1).trimEnd()}…`;
}

function record(value: unknown): Record<string, unknown> {
  return value != null && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : {};
}

/** A claim with its citation (normalization/description_claims.py claim()), and its first quote. */
function claimed(facts: Record<string, unknown>, field: string): { value: unknown; quote: string | null } | null {
  const evidence = Array.isArray(facts.evidence) ? facts.evidence.map(record) : [];
  const quotes = evidence.filter((e) => e.field === field && typeof e.quote === "string" && e.quote.trim());
  if (!quotes.length) return null;
  return { value: record(facts.claims)[field], quote: String(quotes[0].quote).trim() };
}

type Found = { signal: Signal; quote: string | null; short: string };

const DEFECT_SHORT: Record<string, string> = {
  chapa: "detalles de chapa", pintura: "detalles de pintura", mecanica: "algo de mecánica",
  interior: "detalles en el interior", vidrios: "detalles en los vidrios", cubiertas: "algo en las cubiertas",
  papeles: "algo en los papeles",
};

/** What the text declares that goes with a lower price, in the order the block tells it. */
export function declaredSignals(listing: DescriptionListing): Found[] {
  const text = `${listing.title ?? ""}\n${listing.description ?? ""}`;
  const described = (listing.description ?? "").trim().length >= MIN_DESCRIPTION_CHARS;
  const facts = readFacts(listing);
  const out: Found[] = [];
  // The ad's text folded once for all its patterns (each fold walks the whole description).
  let fold: Folded | undefined;
  const folded = () => (fold ??= foldWithIndex(text));
  if (facts) {
    const defects = declaredDefects(listing);
    const details = claimed(facts, "damage_details");
    const mentioned = claimed(facts, "damage_mentioned");
    if (defects.length) {
      out.push({ signal: "damage", quote: clip(defects[0].quote), short: `el vendedor declara ${DEFECT_SHORT[defects[0].type] ?? "detalles"}` });
    } else if (details && typeof details.value === "string" && details.value.trim() && firstHit(DAMAGE, details.value)) {
      out.push({ signal: "damage", quote: clip(details.quote ?? details.value), short: "el vendedor declara detalles" });
    } else if (mentioned?.value === true) {
      out.push({ signal: "damage", quote: mentioned.quote ? clip(mentioned.quote) : null, short: "el vendedor declara detalles" });
    } else {
      for (const field of ["repairs", "tires_condition", "documentation"]) {
        const c = claimed(facts, field);
        if (c && typeof c.value === "string" && firstHit(PENDING, c.value)) {
          out.push({ signal: "pending", quote: clip(c.quote ?? c.value), short: "el vendedor declara algo pendiente" });
          break;
        }
      }
      const vtv = claimed(facts, "vtv_current");
      if (!out.length && vtv?.value === false) out.push({ signal: "pending", quote: vtv.quote ? clip(vtv.quote) : null, short: "el vendedor declara algo pendiente" });
    }
    const urgent = claimed(facts, "urgent_sale");
    if (urgent?.value === true) out.push({ signal: "urgent", quote: urgent.quote ? clip(urgent.quote) : null, short: "el vendedor declara urgencia" });
    if (typeof facts.v === "number" && facts.v >= 3) {
      const gnc = claimed(facts, "gnc");
      if (gnc?.value === true) out.push({ signal: "gnc", quote: gnc.quote ? clip(gnc.quote) : null, short: "tiene GNC según el aviso" });
    } else {
      // Reads before v3 have no `gnc` field: GNC from the words, as the worker.
      const gnc = firstHit(GNC, text, APTO, folded());
      if (gnc) out.push({ signal: "gnc", quote: gnc, short: "tiene GNC según el aviso" });
    }
    return out;
  }
  if (!described) return out;
  const damage = firstHit(DAMAGE, text, undefined, folded());
  const pending = damage ? null : firstHit(PENDING, text, undefined, folded());
  if (damage) out.push({ signal: "damage", quote: damage, short: "el vendedor declara detalles" });
  else if (pending) out.push({ signal: "pending", quote: pending, short: "el vendedor declara algo pendiente" });
  const urgent = firstHit(URGENT, text, undefined, folded());
  if (urgent) out.push({ signal: "urgent", quote: urgent, short: "el vendedor declara urgencia" });
  const gnc = firstHit(GNC, text, APTO, folded());
  if (gnc) out.push({ signal: "gnc", quote: gnc, short: "tiene GNC según el aviso" });
  return out;
}

// ---------------------------------------------------------------------------
// Effects and the dollar
// ---------------------------------------------------------------------------

export function modelKey(make: string | null | undefined, model: string | null | undefined): string | null {
  return make && model ? `${make.toLowerCase()}|${model.toLowerCase()}` : null;
}

/** Points cheaper the listings with `signal` are published: the model's when it has enough, else the overall one. */
export function effectPoints(effects: PriceWhyEffects | null | undefined, key: string | null, signal: string): number | null {
  if (!effects) return null;
  const pick = (set: EffectsSet | undefined) => {
    const e = set?.signals?.[signal];
    return e && typeof e.vs_all === "number" && Number.isFinite(e.vs_all) ? e.vs_all : null;
  };
  const points = (key ? pick(effects.by_model?.[key]) : null) ?? pick(effects.general);
  if (points == null) return null;
  const n = Math.round(points);
  return n >= MIN_EFFECT_POINTS ? n : null;
}

export type DollarDrift = { firstUsd: number; nowUsd: number };

/** A peso listing whose peso price never changed since we first saw it, with its dollars then and now. */
export function dollarDrift(
  listing: { currency?: string | null; price?: number | null; price_usd?: number | null },
  snapshots: { price: number | null; currency: string | null; price_usd: number | null }[],
): DollarDrift | null {
  if (listing.currency !== "ARS" || !listing.price || !listing.price_usd || !snapshots.length) return null;
  if (snapshots.some((s) => s.currency !== "ARS" || Number(s.price) !== Number(listing.price))) return null;
  const firstUsd = Number(snapshots[0].price_usd);
  return firstUsd > 0 ? { firstUsd, nowUsd: Number(listing.price_usd) } : null;
}

// ---------------------------------------------------------------------------
// The block
// ---------------------------------------------------------------------------

function fill(template: string, n: number): string {
  return template.replace("{n}", String(n));
}

/** Null when the listing is not below its comparables (or nothing can be compared): the block doesn't show. */
export function priceWhy(input: {
  listing: DescriptionListing & { make?: string | null; model?: string | null };
  gap: PriceGap | null;
  effects?: PriceWhyEffects | null;
  questions?: string[] | null;
  dollar?: DollarDrift | null;
  track?: PriceTrack | null;
}): PriceWhy | null {
  const { listing, gap } = input;
  if (!gap || gap.inLine || gap.diff <= 0) return null;
  const pct = Math.round(gap.diff);
  const key = modelKey(listing.make, listing.model);
  const reasons: PriceWhyReason[] = [];
  let short: string | null = null;
  for (const f of declaredSignals(listing)) {
    const points = effectPoints(input.effects, key, f.signal);
    const effect = points != null && EFFECT_TEXT[f.signal] ? fill(EFFECT_TEXT[f.signal], points) : null;
    const text = f.quote ? `«${f.quote}».` : f.short.replace(/^el vendedor /, "").replace(/^./, (c) => c.toUpperCase()) + ".";
    reasons.push({ source: "Según el vendedor", signal: f.signal, text, quote: f.quote, effect });
    short ??= f.short;
  }
  const d = input.dollar;
  if (d && d.firstUsd > d.nowUsd) {
    const drop = Math.round((1 - d.nowUsd / d.firstUsd) * 100);
    if (drop >= MIN_DOLLAR_DROP_PCT) {
      reasons.push({ source: "Dólar", signal: "dollar", quote: null, effect: null,
        text: `En dólares bajó ${drop} % desde que lo vimos, sin cambiar el precio en pesos.` });
      short ??= `en dólares bajó ${drop} %`;
    }
  }
  const t = input.track;
  if (hasNetDrop(t) && !d) {
    const drop = Math.round(Number(t.cum_pct));
    if (drop >= 1) {
      reasons.push({ source: "Datos del aviso", signal: "drops", quote: null, effect: null,
        text: `Bajó ${drop} % desde que lo vimos.` });
      short ??= `bajó ${drop} % desde que lo vimos`;
    }
  }
  const kept = reasons.slice(0, MAX_REASONS);
  const unexplained = kept.length === 0;
  const verdict = unexplained
    ? `Está ${pct} % abajo de publicaciones comparables y el aviso no dice por qué.`
    : `Está ${pct} % abajo de publicaciones comparables.`;
  const questions = unexplained ? (input.questions ?? []).filter((q) => q.trim()).slice(0, MAX_QUESTIONS) : [];
  return { verdict, reasons: kept, unexplained, questions, line: `${pct} % abajo · ${short ?? "el aviso no dice por qué"}` };
}
