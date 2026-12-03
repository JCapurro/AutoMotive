"""Detect listings whose advertised price isn't the real total.

In AR auto classifieds it's very common to publish:
  - the down payment ("anticipo")
  - a monthly installment ("cuota")
  - a savings plan slot ("plan adjudicado", "plan rombo", "círculo cerrado")
  - permuta-only listings (trade only, not for sale)

These poison the median and trigger fake "opportunities". We filter them
both at scrape time (keyword check on title) and at scoring time
(statistical sanity vs comparables).
"""
from __future__ import annotations
import re
import unicodedata


# Substrings (case-insensitive, accents stripped) that almost always indicate
# a partial / non-real price. Conservative on purpose — false positives hide
# real listings, false negatives only delay an opportunity.
_KEYWORD_PATTERNS = [
    r"\banticipo\b",
    r"\banticip\w*",                     # anticipos, anticipa
    r"\bcuota[s]?\b",
    r"\b\d+\s*cuota",                    # "12 cuotas"
    r"\b\d+\s*x\s*\$",                   # "12 x $50.000"
    r"/mes\b",
    r"\bx\s*mes\b",
    r"\bplan\s+(adjudicad|oficial|rombo|ovalo|fiat|peugeot|chevrolet|vw|ford|gm|nacional|de\s+ahorro)",
    r"\bplan\s+\w+",                     # generic "plan algo" — caught after specifics so it's broader
    r"\badjudicad",                      # "adjudicado", "adjudicada"
    r"\bcirculo\s+cerrado",
    r"\bsuscripcion\b",
    r"\bsuscribirse\b",
    r"\bahorro\s+previo",
    r"\bsolo\s+permuta\b",
    r"\bpermuto\s+por\b",
    r"\bsenia\b",                        # "seña" with seña/senia variations
    r"\bsen[ñn]a\b",
    r"\bentrega\s+inmediata\s+\$\s*\d",  # "Entrega inmediata $5.000.000" pattern
    r"\bentrega\s+y\s+cuotas",
    r"\bsin\s+entrega",
    r"\bfinanci\w+\s+(100|total)",
    r"\bplanes?\s+de\s+ahorro",
    r"\bcredito\s+\w*\s*aprobado",
    # «Doy a pagar!!! Volkswagen Taos!!!» at ARS 3.737.373: the car comes with
    # its loan and the price is what you pay to take it over (571 active on
    # Facebook on 2026-12-03, median USD 2.258).
    r"\bdoy\s+a\s+pagar\b",
    # «Peugeot 208 0 km | remate de stock … ingresá con aprox. $2.000.000».
    # An amount after it, not «ingresá con tu usado» (a trade-in).
    r"\bingresa\s+con\s+(?:aprox\w*\.?\s*)?(?:u\$[sd]|us\$|\$|\d)",
]

_KW_RE = re.compile("|".join(_KEYWORD_PATTERNS), re.IGNORECASE)


def _strip_accents(s: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", s)
        if unicodedata.category(c) != "Mn"
    )


# Descriptions mention «cuotas», «anticipo» or «plan» even when the published
# number is the total, so the title's keywords would hide real prices there.
# Only phrasings that say the published number can't be the total count:
#   «LLEVATE este Polo (2024) por . Solo $6.000.000» — an Autocosmos dealer's
#   template whose total is left blank; the «Solo» amount is the anticipo
#   (181 ads on 2026-11-13, a 2024 Amarok «Solo $4.999.999»).
_DESC_PATTERNS = [
    r"\bpor\s*\.\s*solo\s*(?:u\$[sd]|us\$|\$)",
]

BLANK_TOTAL_REASON = "keyword: precio total en blanco"

_DESC_RE = re.compile("|".join(_DESC_PATTERNS), re.IGNORECASE)

# «FIAT ARGO 1.3 drive titular $10.500.000» (23 copies on Facebook,
# 2026-11-15) says in its description «CON $10.500.000 TE LO LLEVAS /
# FINANCIO SOLO CON DNI»: that amount takes the car away, the rest is financed.
# Only with financing in the text: «con $12.000.000 te lo llevás» alone may be
# the total (25 active descriptions say it on 2026-12-03, all with financing).
_FINANCED_RE = re.compile(r"\bfinanci\w*|\bcuotas?\b", re.IGNORECASE)
_TAKE_AWAY_RE = re.compile(
    r"\bcon\s*(?:u\$[sd]|us\$|\$)\s*[\d.,]+\s*(?:millones\s*)?(?:te\s*lo|lo)\s*llev\w*", re.IGNORECASE)
# «no financio», «sin cuotas», «no se financia»: a negated mention is not an offer.
_NEGATED_RE = re.compile(r"\b(?:no|sin)\s+(?:\w+\s+)?$", re.IGNORECASE)


def _offers_financing(text: str) -> bool:
    return any(not _NEGATED_RE.search(text[max(0, m.start() - 20):m.start()])
               for m in _FINANCED_RE.finditer(text))


def keyword_partial(title: str | None, description: str | None = None) -> str | None:
    """Return a reason string if the title looks like an anticipo/plan, or the
    description says the published number isn't the total, else None."""
    if title and (m := _KW_RE.search(_strip_accents(title).lower())):
        return f"keyword: {m.group(0).strip()}"
    if description and _DESC_RE.search(_strip_accents(description).lower()):
        return BLANK_TOTAL_REASON
    text = _strip_accents(description or "").lower()
    if (m := _TAKE_AWAY_RE.search(text)) and _offers_financing(text):
        return f"keyword: {m.group(0).strip()}"
    return None


# Statistical thresholds (used at scoring time, not scrape time)
SUSPICIOUS_BELOW_MEDIAN_PCT = 50.0   # below this, flag as suspicious unless explicitly priced
ALMOST_CERTAIN_BELOW_MEDIAN_PCT = 65.0  # below this, virtually never a real total price


def statistical_partial(price_usd: float, median_usd: float) -> str | None:
    """Return a reason if the price is implausibly low relative to median."""
    if not price_usd or not median_usd or median_usd <= 0:
        return None
    discount = (1 - price_usd / median_usd) * 100
    if discount >= ALMOST_CERTAIN_BELOW_MEDIAN_PCT:
        return f"precio {discount:.0f}% bajo mediana — casi seguro anticipo/plan"
    return None


def is_suspicious_discount(price_usd: float, median_usd: float) -> str | None:
    """Discount > SUSPICIOUS but < ALMOST_CERTAIN — worth flagging in the
    notification but not auto-hiding."""
    if not price_usd or not median_usd or median_usd <= 0:
        return None
    discount = (1 - price_usd / median_usd) * 100
    if SUSPICIOUS_BELOW_MEDIAN_PCT <= discount < ALMOST_CERTAIN_BELOW_MEDIAN_PCT:
        return f"descuento {discount:.0f}% es alto — verificar que no sea anticipo"
    return None
