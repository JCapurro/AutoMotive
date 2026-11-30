"""What a listing's text says that goes with its price, and how much cheaper those listings are published.

Spec docs/superpowers/specs/2026-11-27-por-que-a-este-precio-design.md §5.3 step 1: the daily
fair-value fit already knows how far each listing sits from its model's curve (FairValue.d, positive =
cheaper). `effects()` takes the median of that gap for the listings that declare each signal, minus
the median of all, in points: «los avisos que declaran detalles se publican cerca de N % más baratos».
It is a relation, never a cause, and never what a car should cost (§5.5).

Signals (`signals()`):
  damage   the seller declares damage or details (defects v3, damage_details, damage_mentioned, or the
           words of tools/compare_car's rough reading when there is no AI read);
  pending  something pending or to repair (and no damage);
  urgent   urgency to sell («urgente», «liquido», «me voy del país»);
  gnc      GNC declared;
  service  service history declared (a signal that goes with dearer prices, §4.1);
  none     no description to read.

The same words are read by web/lib/price-why.ts (tests on both sides use the same phrases). Pure: no I/O.
"""
from __future__ import annotations

import re
from statistics import median
from typing import Any, Iterable, Mapping

from normalization.description_claims import claim
from intelligence.description_state import _NEGATOR, classify, fold, hits

SIGNALS = ("damage", "pending", "urgent", "gnc", "service", "none")
MIN_N = 30                   # listings with the signal, per model or overall, before an effect is told
EFFECTS_VERSION = 1

# «liquido» is also the fluid: not before «refrigerante», «de frenos», «hidráulico», «limpiaparabrisas»…
_URGENT = re.compile(r"\b(urgente|urgencia|liquido(?! (?:refrigerante|de |hidraulic\w*|limpia\w*|lava\w*))|"
                     r"me voy del pais|me mudo|por viaje|necesito vender|vendo ya)\b")
_GNC = re.compile(r"\b(gnc|equipo de gas)\b")
_APTO = re.compile(r"\b(apto|preparado)\s+(para\s+)?$")      # «apto (para) GNC» is not GNC
_SERVICE = re.compile(r"\b(services? (oficial\w*|al dia|en concesionari\w*|en agencia)|"
                      r"service oficial|todos los services|historial de services?)\b")


def _reads_gnc(facts: Mapping[str, Any]) -> bool:
    """The AI read has the `gnc` field (description_facts v3 and later)."""
    v = facts.get("v")
    return isinstance(v, int) and v >= 3


def _gnc_words(text: str) -> bool:
    """GNC named and not negated («sin / no tiene / nunca tuvo») nor «apto (para)», as web/lib/price-why.ts."""
    for m in _GNC.finditer(text):
        before = text[max(0, m.start() - 40):m.start()]
        if not _NEGATOR.search(before) and not _APTO.search(before):
            return True
    return False


def signals(facts: Any, title: str | None, description: str | None) -> set[str]:
    """The signals of one listing. With an AI read only its cited claims count (claim()), never the words;
    without one, the rough reading of the words. Same rule as web/lib/price-why.ts declaredSignals()
    (shared cases: tests/fixtures/price_why/signals.json)."""
    facts = facts if isinstance(facts, Mapping) else {}
    group, how, _ = classify(facts, title, description)
    if group == "none":
        return {"none"}
    out: set[str] = {group} if group in ("damage", "pending") else set()
    text = fold("\n".join((title or "", description or "")))
    if how == "llm":
        for field_, signal in (("urgent_sale", "urgent"), ("gnc", "gnc"), ("service_history", "service")):
            if claim(facts, field_) is True:
                out.add(signal)
        # Reads before v3 have no `gnc` field: GNC from the words, as the web.
        if not _reads_gnc(facts) and _gnc_words(text):
            out.add("gnc")
        return out
    if hits(_URGENT, text):
        out.add("urgent")
    if _gnc_words(text):
        out.add("gnc")
    if hits(_SERVICE, text):
        out.add("service")
    return out


def _r(x: float) -> float:
    return round(x, 2)


def _summary(gaps: list[float], all_median: float, min_n: int) -> dict[str, Any]:
    n = len(gaps)
    if n < min_n:
        return {"n": n}
    m = median(gaps)
    return {"n": n, "median": _r(m), "vs_all": _r(m - all_median)}


def effects(rows: Iterable[tuple[set[str], float]], *, min_n: int = MIN_N) -> dict[str, Any]:
    """{"n", "median", "signals": {signal: {"n", "median", "vs_all"}}} from (signals, d) pairs.

    `vs_all` is in points: positive = listings with the signal are published that much cheaper
    against their curve than all of them. A signal under min_n listings keeps only its n."""
    rows = [(s, d) for s, d in rows if d is not None]
    if not rows:
        return {"n": 0, "signals": {}}
    all_median = median(d for _, d in rows)
    by: dict[str, list[float]] = {k: [] for k in SIGNALS}
    for s, d in rows:
        for k in s:
            if k in by:
                by[k].append(d)
    return {"n": len(rows), "median": _r(all_median),
            "signals": {k: _summary(v, all_median, min_n) for k, v in by.items() if v}}


def merge_overall(per_model: Mapping[str, list[tuple[set[str], float]]], *, min_n: int = MIN_N) -> dict[str, Any]:
    """fair_value_runs.stats.effects: overall (every enabled model) and by model ("make|model")."""
    everything = [row for rows in per_model.values() for row in rows]
    return {"v": EFFECTS_VERSION, "min_n": min_n, "general": effects(everything, min_n=min_n),
            "by_model": {k: effects(rows, min_n=min_n) for k, rows in sorted(per_model.items()) if rows}}


__all__ = ["SIGNALS", "MIN_N", "effects", "merge_overall", "signals"]
