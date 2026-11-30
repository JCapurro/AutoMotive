"""What a listing's text declares about the car's state: damage or details, something pending, or nothing.

Moved here from tools/compare_car.py so the worker (intelligence/price_signals.py) reads it without the
tool's imports. The same words are read by web/lib/price-why.ts. Pure: no I/O.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Mapping

from normalization.description_claims import claim
from normalization.description_facts import trim_page_noise

MIN_DESCRIPTION_CHARS = 15
SHOWN_DETAIL_CHARS = 70


def fold(text: str | None) -> str:
    """Lowercase, no accents: what the regexes read."""
    if not text:
        return ""
    s = unicodedata.normalize("NFD", text.casefold())
    return "".join(c for c in s if unicodedata.category(c) not in ("Mn", "Cf"))


# A negation just before (same clause, up to 30 chars): «sin», «jamás», «nada», «libre(s) de», «al día de/con», a
# lone 0 («0 gastos pendientes», never the 0 of «2.0»). \Z, not $: $ also matches before a final newline, and the
# web (JS) does not. Twin of web/lib/price-why.ts NEGATOR.
_NEGATOR = re.compile(r"(?:\b(?:sin|no|nunca|jamas|ni|ningun[oa]?|nada|libres?(?: de)?|al dia (?:de|con)|cero)\b|"
                      r"(?:^|[^\d.,])0(?![\d.,]))[^.;,\n]{0,30}\Z")
_DAMAGE = re.compile(
    r"\b(choque[sd]?|chocad[oa]s?|colision\w*|golpe[s]?|golpead[oa]s?|abollad\w*|abolladura\w*|raspon\w*|"
    r"rayon(?:es)?|rayad[oa]s?|rayas?|granizo|granizad[oa]s?|repintad[oa]s?|repintur\w*|despintad\w*|"
    r"oxid\w*|rotur\w*|"
    r"detalles? (?:de|en|en la|de la|del?) (?:chapa|pintura|carroceria|parag\w+|estetic\w+)|detalles? estetic\w+|"
    r"chapa y pintura a)\b")
_PENDING = re.compile(
    r"\b(pendientes?|a (?:realizar|cambiar|reparar|arreglar|hacer|renovar|regularizar)|por (?:hacer|cambiar|reparar|arreglar)|"
    r"faltan?|hay que|vencid[oa]s?|deudas?|"
    # «necesita / requiere» only with a repair within two words («quien necesita un vehículo» is not one).
    r"(?:necesita|requiere)\s+(?:\w+\s+){0,2}?(?:cambi\w*|repar\w*|arregl\w*|service|servicio|pintura|chapa|"
    r"embrague|cubiertas?|neumaticos?|bateria|distribucion|frenos?|amortiguador\w*|tren delantero|mantenimiento))\b")
_STATE_WORDS = re.compile(r"\b(impecable|excelente|buen(?:isimo)? estado|muy buen|perfecto|como nuev[oa]|"
                          r"cuidad[oa]|detalles?|estado)\b")


def hits(pattern: re.Pattern[str], text: str) -> list[str]:
    """Matches of `pattern` in folded `text` that no «sin / no / nunca / ni…» just before negates."""
    out = []
    for m in pattern.finditer(text):
        if _NEGATOR.search(text[max(0, m.start() - 40):m.start()]):
            continue
        tail = text[m.start():m.end() + 30]                          # a bit of context, up to the clause's end
        clause = re.split(r"[;\n]|\.(?!\d)", tail, maxsplit=1)[0]   # never the «.» of «84.000»
        cut = clause.rstrip()
        more = len(clause) == len(tail) and m.start() + len(tail) < len(text)   # cut mid-clause: whole words and «…»
        if more and cut.rfind(" ") >= len(m.group(0)):
            cut = cut[:cut.rfind(" ")]
        out.append(cut.strip() + ("…" if more else ""))
    return out


def has_description(description: str | None) -> bool:
    return bool(description and len((trim_page_noise(description) or "").strip()) >= MIN_DESCRIPTION_CHARS)


def usable_facts(facts: Any) -> bool:
    """description_facts read by the LLM with the claims layout (v2 and later)."""
    if not isinstance(facts, Mapping) or facts.get("source") != "llm":
        return False
    v = facts.get("v")
    return isinstance(v, int) and v >= 2


def _short(text: str) -> str:
    t = " ".join(text.split())
    return t if len(t) <= SHOWN_DETAIL_CHARS else t[:SHOWN_DETAIL_CHARS - 1].rstrip() + "…"


def _defects(facts: Mapping[str, Any]) -> list[str]:
    """A future `defects` field (list of {tipo, donde/dónde, cita} or plain strings), read tolerantly."""
    raw = (facts.get("claims") or {}).get("defects") if isinstance(facts.get("claims"), Mapping) else None
    raw = raw if raw is not None else facts.get("defects")
    out: list[str] = []
    if isinstance(raw, list):
        for d in raw:
            if isinstance(d, str) and d.strip():
                out.append(d.strip())
            elif isinstance(d, Mapping):
                cite = d.get("cita") or d.get("quote")
                where = " ".join(str(d[k]) for k in ("tipo", "type", "donde", "dónde", "where") if d.get(k))
                if str(cite or where).strip():
                    out.append(str(cite or where).strip())
    return out


def state_from_facts(facts: Mapping[str, Any]) -> tuple[str, str]:
    """(group, detail) from description_facts read by the LLM. Only what has a citation counts (claim())."""
    defects = _defects(facts)
    if defects:
        return "damage", _short(defects[0])
    details = claim(facts, "damage_details")
    if isinstance(details, str) and details.strip() and hits(_DAMAGE, fold(details)):   # a damage word, not negated (as the web)
        return "damage", _short(details)
    if claim(facts, "damage_mentioned") is True:
        return "damage", "menciona daños o choques"
    for field_, label in (("repairs", "reparaciones"), ("tires_condition", "cubiertas"), ("documentation", "papeles")):
        text = claim(facts, field_)
        if isinstance(text, str) and hits(_PENDING, fold(text)):
            return "pending", _short(text)
    if claim(facts, "vtv_current") is False:
        return "pending", "VTV no vigente"
    return "clean", ""


def state_from_text(title: str | None, description: str | None) -> tuple[str, str]:
    """Rough reading of the words (no LLM): damage words, then pending words, not negated."""
    text = fold("\n".join((title or "", trim_page_noise(description) or "")))
    d = hits(_DAMAGE, text)
    if d:
        return "damage", _short(d[0])
    p = hits(_PENDING, text)
    if p:
        return "pending", _short(p[0])
    return "clean", ""


def classify(facts: Any, title: str | None, description: str | None) -> tuple[str, str, str]:
    """(group, how, detail): `how` is llm (description_facts), text (rough reading) or none (no text)."""
    if usable_facts(facts):
        group, detail = state_from_facts(facts)
        return group, "llm", detail
    if not has_description(description):
        return "none", "none", ""
    group, detail = state_from_text(title, description)
    return group, "text", detail


def says_something_about_state(title: str | None, description: str | None) -> bool:
    return bool(_STATE_WORDS.search(fold("\n".join((title or "", trim_page_noise(description) or "")))))
