"""A listing's price in USD «at today's dollar» (docs/DOLAR_DE_HOY.md). Pure.

listings.price_usd of a listing published in pesos stays at the blue of the day its price was seen and
pipeline/ingest.py keeps it while the price in pesos does not change. This is what that price would be if
it were converted with today's quote: only a measurement (tools/fx_report.py), nothing reads it to score.
"""
from __future__ import annotations

import math
from typing import Any


def _number(x: Any) -> float | None:
    if isinstance(x, bool) or x is None:
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def price_usd_today(price: Any, currency: Any, price_usd: Any, rate: Any) -> float | None:
    """The price in USD with `rate` (pesos per dollar).

    * pesos (currency ARS): price / rate;
    * USD, or any other currency: the stored price_usd, as it is;
    * no quote (missing, zero or negative), or no price: the stored price_usd.
    Without a stored price_usd and nothing to convert it returns None.
    """
    stored = _number(price_usd)
    quote, amount = _number(rate), _number(price)
    if (str(currency or "").upper() != "ARS" or quote is None or quote <= 0
            or amount is None or amount <= 0):
        return stored
    return amount / quote
