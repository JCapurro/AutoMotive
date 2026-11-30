"""The alert's line of «¿Por qué a este precio?» (spec 2026-11-27 §5.4): «10 % abajo de publicaciones comparables · el vendedor
declara detalles de chapa» or «27 % abajo de publicaciones comparables · el aviso no dice por qué».

The same reasons as web/lib/price-why.ts (its `line`, which on the card goes without «de publicaciones comparables»)
for the signals the text declares; the dollar and the drops stay in the web block. Pure: no I/O.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from typing import Any, Mapping

from intelligence.price_signals import signals
from normalization.description_claims import claim

IN_LINE_PCT = 2.5          # under this the web says «en línea» (lib/price-gap.ts): no line

DEFECT_SHORT = {
    "chapa": "detalles de chapa", "pintura": "detalles de pintura", "mecanica": "algo de mecánica",
    "interior": "detalles en el interior", "vidrios": "detalles en los vidrios", "cubiertas": "algo en las cubiertas",
    "papeles": "algo en los papeles",
}
SHORT = {
    "damage": "el vendedor declara detalles",
    "pending": "el vendedor declara algo pendiente",
    "urgent": "el vendedor declara urgencia",
    "gnc": "tiene GNC según el aviso",
}
UNEXPLAINED = "el aviso no dice por qué"


def _defect_short(facts: Mapping[str, Any]) -> str | None:
    defects = claim(facts, "defects")
    if isinstance(defects, list) and defects and isinstance(defects[0], Mapping):
        what = DEFECT_SHORT.get(str(defects[0].get("type")))
        return f"el vendedor declara {what}" if what else None
    return None


def email_line(listing: Mapping[str, Any], diff_pct: float | None) -> str | None:
    """The line, only for a listing below its comparables (diff_pct with enough comparables)."""
    if diff_pct is None or diff_pct < IN_LINE_PCT:
        return None
    facts = listing.get("description_facts") if isinstance(listing.get("description_facts"), Mapping) else {}
    found = signals(facts, listing.get("title"), listing.get("description"))
    short = UNEXPLAINED
    for s in ("damage", "pending", "urgent", "gnc"):
        if s in found:
            short = (_defect_short(facts) if s == "damage" else None) or SHORT[s]
            break
    # Halves up, as the web's Math.round (round() sends 14.5 to 14 and the page would say 15).
    pct = Decimal(str(diff_pct)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return f"{pct} % abajo de publicaciones comparables · {short}"


__all__ = ["email_line"]
