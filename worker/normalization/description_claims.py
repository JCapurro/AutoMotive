"""Ground seller statements in the actual text before keeping them. No I/O."""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from typing import Any, Mapping

CLAIM_FIELDS = ("trim", "engine", "equipment", "single_owner", "service_history", "timing_belt_changed",
                "tires_condition", "commercial_use", "repairs", "damage_mentioned", "damage_details",
                "vtv_current", "documentation", "accepts_trade_in", "negotiable", "urgent_sale", "sale_reason",
                "gnc", "defects")
DEFECT_TYPES = ("chapa", "pintura", "mecanica", "interior", "vidrios", "cubiertas", "papeles")


def folded(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def input_hash(title: str | None, description: str | None) -> str:
    return hashlib.sha256(json.dumps([title or "", description or ""], ensure_ascii=False).encode()).hexdigest()


def quote_contexts(quote: str, text: str) -> list[str]:
    """Include preceding clause context so a quote cannot crop off a negation/service label."""
    whole, needle = folded(text), folded(quote)
    out = []
    for match in re.finditer(re.escape(needle), whole):
        prefix = whole[:match.start()]
        boundaries = [m.end() for m in re.finditer(r"[.!?;]\s+", prefix)]
        start = max(boundaries[-1] if boundaries else 0, match.start() - 60)
        out.append(whole[start:match.end()])
    return out


def _negative(text: str) -> bool:
    return bool(re.search(r"\b(no|sin|nunca|vencid[ao]s?|pendiente|falta|fijo|hay que|a realizar)\b", text))


_BOOL_SUBJECT = {
    "single_owner": r"\b(unico|primer|1|un)\s+(dueno|titular)|\bprimera mano\b",
    "service_history": r"\b(service|services|servicio|servicios|mantenimiento|mantenimientos|historial)\b",
    "timing_belt_changed": r"\b(distribucion|correa)\b",
    "accepts_trade_in": r"\b(permut\w*|canje\w*)\b",
    "financing": r"\b(financi\w*|cuotas?|anticipo)\b",
    "damage_mentioned": r"\b(choqu\w*|choc\w*|granizo|golp\w*|dan\w*|detalles?|ray\w*|aboll\w*)\b",
    "commercial_use": r"\b(taxi|remis|uber|cabify|comercial|trabajo)\b",
    "vtv_current": r"\b(vtv|rto|verificacion tecnica)\b",
    "negotiable": r"\b(negocia\w*|conversa\w*|charla\w*|ofertas?|fijo)\b",
    "urgent_sale": r"\b(urgent\w*|urgencia|apuro)\b",
    "gnc": r"\b(gnc|gas|equipo de gas)\b",
}
# A field whose quote is negated by these words only, not by _negative(): «GNC con
# oblea vencida» still declares GNC.
_BOOL_NEGATION = {
    "gnc": r"\b(sin|no tiene|no posee|nunca tuvo|saque|sacamos|se saco)\s+(el\s+)?(equipo\s+(de\s+)?)?(gnc|gas)\b",
}

# A quote that denies a defect («sin detalles», «no tiene choques», «cero rayones»)
# is not one, even if the model lists it. Up to three words may sit between the
# negator and the defect («sin ningún tipo de detalle»).
_DEFECT_DENIED = re.compile(
    r"\b(sin|cero|ningun\w*|nada de|no tiene|no posee|no presenta|libre de|nunca)\s+(\w+\s+){0,3}?"
    r"(detalle|choque|choco|golpe|raya|rayon|rayadura|bollo|abolladura|dano|granizo|oxido|falla|problema|"
    r"marca|toque|reparacion|arreglo)")
# Words before a quote that are read with it, so a quote cannot crop off «sin».
_DEFECT_LEAD_WORDS = 4


def _defect_denied(quote: str, text: str) -> bool:
    plain_text, needle = _plain(text), _plain(quote)
    if _DEFECT_DENIED.search(needle):
        return True
    for match in re.finditer(re.escape(needle), plain_text):
        lead = " ".join(plain_text[:match.start()].split()[-_DEFECT_LEAD_WORDS:])
        # Only a denial that reaches into the quote counts: «sin choques, detalle
        # de pintura» still declares the paint detail.
        if any(m.end() > len(lead) + 1 for m in _DEFECT_DENIED.finditer(f"{lead} {needle}")):
            return True
    return False


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", folded(text)) if unicodedata.category(c) != "Mn")


def _bool_supported(field: str, value: bool, quote: str) -> bool:
    plain = _plain(quote)
    negated = bool(re.search(_BOOL_NEGATION[field], plain)) if field in _BOOL_NEGATION else _negative(plain)
    return negated != value and bool(re.search(_BOOL_SUBJECT.get(field, r"(?!)"), plain))


def grounded_defects(raw: Any, text: str) -> list[dict[str, Any]]:
    """The declared defects whose quote is in the text and does not deny a defect.

    `where` survives only when its words are inside the quote; otherwise it is
    dropped (None), never invented. Same quote and type twice count once.
    """
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    whole = folded(text)
    for d in raw or []:
        d = d.model_dump() if hasattr(d, "model_dump") else d
        if not isinstance(d, dict):
            continue
        kind, quote, where = d.get("type"), d.get("quote"), d.get("where")
        if kind not in DEFECT_TYPES or not isinstance(quote, str) or not quote.strip():
            continue
        quote = quote.strip()
        if folded(quote) not in whole:
            continue
        if _defect_denied(quote, text):
            continue
        if not (isinstance(where, str) and where.strip() and folded(where) in folded(quote)):
            where = None
        key = (kind, folded(quote))
        if key in seen:
            continue
        seen.add(key)
        out.append({"type": kind, "where": where.strip() if where else None, "quote": quote})
    return out


def grounded_values(answer: Any, text: str) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Reject missing/invented citations, invented string values and inverted negations.

    Literal evidence is a provenance check, not independent verification of the car.
    The model handles meaning; these guards reject common contradictory responses.
    """
    data = answer.model_dump() if hasattr(answer, "model_dump") else vars(answer)
    defects = grounded_defects(data.get("defects"), text)
    quotes: dict[str, list[str]] = {}
    for ev in data.get("evidence") or []:
        field, quote = ev.get("field"), ev.get("quote")
        if isinstance(field, str) and isinstance(quote, str) and quote.strip() and folded(quote) in folded(text):
            quotes.setdefault(field, []).append(quote.strip())
    values: dict[str, Any] = {}
    kept: list[dict[str, str]] = []
    for field, snippets in quotes.items():
        value = data.get(field)
        if value is None or value == []:
            continue
        if isinstance(value, bool):
            snippets = [q for q in snippets if _bool_supported(field, value, q)
                        and all(_bool_supported(field, value, c) for c in quote_contexts(q, text))]
        elif isinstance(value, str) and field in CLAIM_FIELDS:
            snippets = [q for q in snippets if folded(value) in folded(q)
                        and _negative(folded(value)) == _negative(folded(q))
                        and all(_negative(folded(q)) == _negative(c) for c in quote_contexts(q, text))]
        elif isinstance(value, list):
            value = list(dict.fromkeys(v for v in value if isinstance(v, str) and v.strip()
                                      and any(folded(v) in folded(q) and not _negative(folded(q))
                                              and all(not _negative(c) for c in quote_contexts(q, text)) for q in snippets)))
            snippets = [q for q in snippets if any(folded(v) in folded(q) for v in value)]
        if snippets and value != []:
            values[field] = value
            kept.extend({"field": field, "quote": q} for q in dict.fromkeys(snippets))
    if defects:
        values["defects"] = defects
        kept.extend({"field": "defects", "quote": q} for q in dict.fromkeys(d["quote"] for d in defects))
    return values, kept


def claim(facts: Mapping[str, Any] | None, field: str) -> Any:
    """Only use new claims accompanied by evidence, including explicit false."""
    facts = facts or {}
    if not any(ev.get("field") == field for ev in facts.get("evidence") or [] if isinstance(ev, dict)):
        return None
    return (facts.get("claims") or {}).get(field)
