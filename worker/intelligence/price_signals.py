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
from tools.compare_car import classify, fold, hits

SIGNALS = ("damage", "pending", "urgent", "gnc", "service", "none")
MIN_N = 30                   # listings with the signal, per model or overall, before an effect is told
EFFECTS_VERSION = 1

_URGENT = re.compile(r"\b(urgente|urgencia|liquido|me voy del pais|me mudo|por viaje|necesito vender|vendo ya)\b")
_GNC = re.compile(r"\b(gnc|equipo de gas)\b")
_NO_GNC = re.compile(r"\b(sin|no tiene|no posee)\s+(equipo\s+(de\s+)?)?(gnc|gas)\b")
_SERVICE = re.compile(r"\b(services? (oficial\w*|al dia|en concesionari\w*|en agencia)|"
                      r"service oficial|todos los services|historial de services?)\b")


def signals(facts: Any, title: str | None, description: str | None) -> set[str]:
    """The signals of one listing. AI claims (with their citation) win over the rough reading."""
    facts = facts if isinstance(facts, Mapping) else {}
    group, how, _ = classify(facts, title, description)
    if group == "none":
        return {"none"}
    out: set[str] = set()
    if group in ("damage", "pending"):
        out.add(group)
    text = fold("\n".join((title or "", description or "")))
    read = how == "llm"
    urgent = claim(facts, "urgent_sale") if read else None
    if urgent is True or (urgent is None and hits(_URGENT, text)):
        out.add("urgent")
    gnc = claim(facts, "gnc") if read else None
    if gnc is True or (gnc is None and (facts.get("gnc") is True or (_GNC.search(text) and not _NO_GNC.search(text)))):
        out.add("gnc")
    service = claim(facts, "service_history") if read else None
    if service is True or (service is None and hits(_SERVICE, text)):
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
