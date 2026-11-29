"""
Comparison of ONE car against similar listings, ready to paste (E4a of docs/superpowers/specs/2026-11-27-por-que-a-este-precio-design.md).

Juan writes to dealers on WhatsApp. The first message is the comparison of one car of the dealer's stock against
similar listings, and it has to answer «el mío está impecable y esos otros no»: the similar listings that declare
damage or something pending are told apart from the rest.

Prints, in Spanish, a short text and, under it, the list of similar listings used (source, year, km, price, declared
state, url) so Juan can check it. Pieces:

  1  similar listings: the rows of comparable_pool(<id>) and the cascade of the dealers' panel
     (dealer_market_ref): same trim + similar km, else similar km, else the whole model. It always says which;
  2  prices in pesos go to USD at the latest stored blue (fx_rates), never at the price_usd stored with the
     listing, which is frozen on the day it was seen;
  3  declared state of each listing and of the car: damage or details / something pending / no observations
     declared / no description. From description_facts when an LLM read it; with --read, the descriptions not
     read yet are read now (in memory, nothing is stored, description_llm_runs is not touched); otherwise a rough
     reading of the text, marked as approximate;
  4  the car's own listing: photos, km loaded, what its description says about the state;
  5  buyers: dealer_demand() over the car's own location. A count under 3 people is never shown («pocas»).

It never states the state of a car: it says what the listing «declara» or «no menciona».

Usage (from worker/):
    python -m tools.compare_car <id del aviso | url del aviso> [--read] [--max-reads 40] [--json]

Only reads: one READ ONLY transaction on DATABASE_URL, safe against production. It contacts nobody; --read calls
the LLM provider (LLM_PROVIDER) and costs cents.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import re
import sys
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from statistics import median
from typing import Any, Awaitable, Callable, Iterable, Mapping
from urllib.parse import urlsplit, urlunsplit

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import db
from aio import run
from db.repos import fx as fx_repo
from normalization.description_claims import claim, grounded_values
from normalization.description_facts import VERSION, trim_page_noise

# The panel's twin (20270102120000_dealer_market_ref_km.sql, web/lib/dealer-insights.ts).
MIN_N = 5                  # comparables.min_n: under this the cascade widens, and no percentage is given
KM_TOL_PCT = 0.20
KM_TOL_MIN = 15_000
# comparables() (20261215120000): a price under this share of the pool's p75 is not a total (anticipo, filler).
FLOOR_OF_P75 = 0.35
DEMAND_MIN = 3             # people behind a count under this could be identified: «pocas»
DEMAND_DAYS = 90
MIN_DESCRIPTION_CHARS = 15
SHOWN_DETAIL_CHARS = 70
FX_STALE_DAYS = 3

GROUPS = ("damage", "pending", "clean", "none")
GROUP_LABEL = {"damage": "detalles", "pending": "pendiente", "clean": "sin observaciones", "none": "sin descripción"}
BASIS_LABEL = {
    "version_km": "misma versión, año ±1, km parecidos",
    "km": "año ±1, km parecidos, cualquier versión",
    "model": "todo el modelo, año ±1",
}


# ---------------------------------------------------------------------------
# Small pure helpers
# ---------------------------------------------------------------------------

def _num(x: Any) -> float | None:
    if isinstance(x, bool) or x is None:
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def fold(text: str | None) -> str:
    """Lowercase, no accents: what the regexes read."""
    if not text:
        return ""
    s = unicodedata.normalize("NFD", text.casefold())
    return "".join(c for c in s if unicodedata.category(c) not in ("Mn", "Cf"))


def thousands(n: float) -> str:
    return f"{int(round(n)):,}".replace(",", ".")


def usd(n: float | None) -> str:
    return "sin dato" if n is None else f"USD {thousands(n)}"


def peso(n: float) -> str:
    return f"$ {thousands(n)}"


def price_usd_today(price: Any, currency: Any, rate: float | None) -> float | None:
    """The price in USD at today's rate. A USD price is itself; a peso price needs the rate;
    anything else has no USD value (the price_usd stored with the listing is frozen, never used)."""
    p = _num(price)
    if p is None or p <= 0:
        return None
    cur = str(currency or "").upper()
    if cur == "USD":
        return p
    if cur == "ARS" and rate and rate > 0:
        return p / rate
    return None


def median_of(values: Iterable[float]) -> float | None:
    v = sorted(x for x in values if x is not None)
    return float(median(v)) if v else None


def diff_pct(price: float | None, ref: float | None) -> float | None:
    """«N % abajo» is positive (cheaper than the reference), as in intelligence/comparables.py."""
    if price is None or not ref or ref <= 0 or price <= 0:
        return None
    return (1 - price / ref) * 100


def km_band(km: float | None) -> float | None:
    """The km window of the panel: 20 % of the car's km, at least 15.000 (dealer_market_ref)."""
    if km is None or km <= 0:
        return None
    return max(KM_TOL_MIN, round(km * KM_TOL_PCT))


def _trim(x: Any) -> str | None:
    t = str(x or "").strip().lower()
    return t or None


# ---------------------------------------------------------------------------
# Similar listings: the pool and the cascade
# ---------------------------------------------------------------------------

@dataclass
class Peer:
    id: int | None
    source: str | None
    url: str | None
    year: int | None
    km: int | None
    price: float | None
    currency: str | None
    usd: float | None                  # at today's rate
    trim: str | None = None
    group: str = "none"                # damage | pending | clean | none
    how: str = "text"                  # llm (stored) | llm_now (read by --read) | text (rough) | none
    detail: str = ""
    in_group: bool = True


def merge_same_car(rows: list[Mapping[str, Any]]) -> tuple[list[Mapping[str, Any]], int]:
    """A dealer publishes the same car on its site and on Mercado Libre: same year, same km (never null) and same
    price in the same currency count once. Keeps the one an LLM read, then the one with a description, then the
    lowest id. Returns the rows (original order) and how many were merged away."""
    def rank(r: Mapping[str, Any]) -> tuple[int, int, int]:
        return (0 if usable_facts(r.get("description_facts")) else 1,
                0 if has_description(r.get("description")) else 1, r.get("id") or 0)

    best: dict[tuple, Mapping[str, Any]] = {}
    for r in rows:
        km, price = _num(r.get("mileage_km")), _num(r.get("price"))
        if km is None or price is None or not r.get("year") or not r.get("currency"):
            continue
        key = (r["year"], km, price, str(r["currency"]).upper())
        if key not in best or rank(r) < rank(best[key]):
            best[key] = r
    keep, merged = [], 0
    for r in rows:
        km, price = _num(r.get("mileage_km")), _num(r.get("price"))
        if km is None or price is None or not r.get("year") or not r.get("currency"):
            keep.append(r)
        elif best[(r["year"], km, price, str(r["currency"]).upper())] is r:
            keep.append(r)
        else:
            merged += 1
    return keep, merged


def pool_filter(rows: Iterable[Mapping[str, Any]], rate: float | None) -> tuple[list[Peer], dict[str, int]]:
    """Rows of comparable_pool() as peers at today's rate. Leaves out what the panel leaves out (`directo`,
    not a vehicle) and what comparables() leaves out (a price under FLOOR_OF_P75 × the pool's p75), and what
    cannot be converted. Returns the peers and why the others were dropped."""
    dropped = {"directo": 0, "no_vehiculo": 0, "mismo_auto": 0, "sin_usd": 0, "precio_bajo": 0}
    peers: list[Peer] = []
    eligible = []
    for r in rows:
        if r.get("source") == "directo":
            dropped["directo"] += 1
            continue
        attrs = r.get("attributes")
        if isinstance(attrs, Mapping) and "_not_vehicle" in attrs:
            dropped["no_vehiculo"] += 1
            continue
        eligible.append(r)
    eligible, dropped["mismo_auto"] = merge_same_car(eligible)
    for r in eligible:
        value = price_usd_today(r.get("price"), r.get("currency"), rate)
        if value is None:
            dropped["sin_usd"] += 1
            continue
        km = _num(r.get("mileage_km"))
        peers.append(Peer(id=r.get("id"), source=r.get("source"), url=r.get("url"), year=r.get("year"),
                          km=int(km) if km is not None else None, price=_num(r.get("price")),
                          currency=r.get("currency"), usd=value, trim=_trim(r.get("trim"))))
    if len(peers) >= 2:
        s = sorted(p.usd for p in peers)
        # percentile_cont(0.75), linear
        pos = 0.75 * (len(s) - 1)
        lo = math.floor(pos)
        p75 = s[lo] + (s[min(lo + 1, len(s) - 1)] - s[lo]) * (pos - lo)
        floor = FLOOR_OF_P75 * p75
        kept = [p for p in peers if p.usd >= floor]
        dropped["precio_bajo"] = len(peers) - len(kept)
        peers = kept
    return peers, dropped


def choose_group(trim: str | None, km: float | None, peers: list[Peer], *, min_n: int = MIN_N) -> tuple[str, list[Peer]]:
    """The narrowest group with at least `min_n` listings (dealer_market_ref): same trim + similar km, similar
    km, the whole model. A car without km goes to the whole model. The pool is already year ±1."""
    tol = km_band(km)
    t = _trim(trim)

    def near(p: Peer) -> bool:
        return tol is not None and p.km is not None and km is not None and abs(p.km - km) <= tol

    v_km = [p for p in peers if near(p) and t is not None and p.trim == t]
    if len(v_km) >= min_n:
        return "version_km", v_km
    k = [p for p in peers if near(p)]
    if len(k) >= min_n:
        return "km", k
    return "model", list(peers)


# ---------------------------------------------------------------------------
# Declared state
# ---------------------------------------------------------------------------

_NEGATOR = re.compile(r"\b(sin|no|nunca|ni|ningun[oa]?|libre de|cero)\b[^.;,\n]{0,30}$")
_DAMAGE = re.compile(
    r"\b(choque[sd]?|chocad[oa]s?|colision\w*|golpe[s]?|golpead[oa]s?|abollad\w*|abolladura\w*|raspon\w*|"
    r"rayon(?:es)?|rayad[oa]s?|rayas?|granizo|granizad[oa]s?|repintad[oa]s?|repintur\w*|despintad\w*|"
    r"oxid\w*|rotur\w*|"
    r"detalles? (?:de|en|en la|de la|del?) (?:chapa|pintura|carroceria|parag\w+|estetic\w+)|detalles? estetic\w+|"
    r"chapa y pintura a)\b")
_PENDING = re.compile(
    r"\b(pendientes?|a (?:realizar|cambiar|reparar|arreglar|hacer|renovar|regularizar)|por (?:hacer|cambiar|reparar|arreglar)|"
    r"faltan?|hay que|necesita|requiere|vencid[oa]s?|deudas?)\b")
_STATE_WORDS = re.compile(r"\b(impecable|excelente|buen(?:isimo)? estado|muy buen|perfecto|como nuev[oa]|"
                          r"cuidad[oa]|detalles?|estado)\b")


def hits(pattern: re.Pattern[str], text: str) -> list[str]:
    """Matches of `pattern` in folded `text` that no «sin / no / nunca / ni…» just before negates."""
    out = []
    for m in pattern.finditer(text):
        if _NEGATOR.search(text[max(0, m.start() - 40):m.start()]):
            continue
        out.append(re.split(r"[.;\n]", text[m.start():m.end() + 30], maxsplit=1)[0].strip())   # a bit of context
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
    if isinstance(details, str) and details.strip():
        negated = bool(_NEGATOR.search(fold(details)[:40]) and not hits(_DAMAGE, fold(details)))
        if not negated:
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


# ---------------------------------------------------------------------------
# Reading in the moment (--read): in memory, nothing stored
# ---------------------------------------------------------------------------

def facts_from_answer(answer: Any, title: str | None, description: str | None) -> dict[str, Any]:
    """The LLM answer as the claims layout, grounded in the text (no citation, no claim). Never stored."""
    text = "\n".join((title or "", trim_page_noise(description) or ""))
    values, evidence = grounded_values(answer, text)
    return {"source": "llm", "v": VERSION, "claims": values, "evidence": evidence, "in_memory": True}


async def read_now(extract: Callable[[str, str], Awaitable[Any]],
                   items: list[dict[str, Any]], max_reads: int, *, concurrency: int = 4) -> tuple[dict[Any, dict], int, int]:
    """Reads the first `max_reads` of `items` ({key, title, description}) with `extract` (the provider's
    extract_listing_facts). Returns ({key: facts}, reads made, reads that failed). Stores nothing."""
    todo = items[:max(0, max_reads)]
    sem = asyncio.Semaphore(concurrency)
    facts: dict[Any, dict] = {}
    failed = 0

    async def one(item: dict[str, Any]) -> None:
        nonlocal failed
        async with sem:
            try:
                answer = await extract(item["title"] or "", trim_page_noise(item["description"]) or "")
                facts[item["key"]] = facts_from_answer(answer, item["title"], item["description"])
            except Exception:
                failed += 1

    await asyncio.gather(*(one(i) for i in todo))
    return facts, len(todo), failed


# ---------------------------------------------------------------------------
# The comparison
# ---------------------------------------------------------------------------

@dataclass
class Car:
    id: int
    source: str | None
    url: str | None
    title: str | None
    make: str | None
    model: str | None
    trim: str | None
    year: int | None
    km: int | None
    price: float | None
    currency: str | None
    usd: float | None
    photos: int
    description: str | None = None
    group: str = "none"
    how: str = "none"
    detail: str = ""
    mentions_state: bool = False


@dataclass
class Comparison:
    car: Car
    fx: dict[str, Any] | None
    basis: str = "model"
    n: int = 0
    median_usd: float | None = None
    diff_pct: float | None = None
    counts: dict[str, int] = field(default_factory=dict)             # by group, inside the chosen group
    declaring_n: int = 0
    without_n: int = 0
    without_median: float | None = None
    declaring_median: float | None = None
    pool_n: int = 0
    dropped: dict[str, int] = field(default_factory=dict)
    peers: list[Peer] = field(default_factory=list)
    reads: dict[str, int] = field(default_factory=dict)
    demand: dict[str, Any] | None = None
    notes: list[str] = field(default_factory=list)


def stats(car_usd: float | None, group: list[Peer]) -> dict[str, Any]:
    """Median of the group, where the car stands, and the same without the peers that declare details or
    something pending. Percentages only with at least MIN_N listings."""
    n = len(group)
    med = median_of(p.usd for p in group)
    counts = {g: sum(1 for p in group if p.group == g) for g in GROUPS}
    declaring = [p for p in group if p.group in ("damage", "pending")]
    without = [p for p in group if p.group not in ("damage", "pending")]
    return {
        "n": n, "median": med,
        "diff_pct": diff_pct(car_usd, med) if n >= MIN_N else None,
        "counts": counts,
        "declaring_n": len(declaring), "declaring_median": median_of(p.usd for p in declaring),
        "without_n": len(without), "without_median": median_of(p.usd for p in without),
    }


def build(car: Car, pool_rows: list[Mapping[str, Any]], fx: dict[str, Any] | None, *,
          facts_by_id: Mapping[Any, Mapping[str, Any]] | None = None,
          car_facts: Mapping[str, Any] | None = None, car_facts_now: bool = False,
          reads: dict[str, int] | None = None, demand: dict[str, Any] | None = None) -> Comparison:
    """All the pure steps over what was read from the database. `facts_by_id` are the facts read now (--read);
    stored facts travel in the pool rows and in `car_facts`. The car's title and description are in `car`."""
    rate = fx["rate"] if fx else None
    car.usd = price_usd_today(car.price, car.currency, rate)
    peers, dropped = pool_filter(pool_rows, rate)
    basis, group = choose_group(car.trim, car.km, peers)
    in_group = {id(p) for p in group}
    by_id = {r.get("id"): r for r in pool_rows}
    facts_by_id = facts_by_id or {}
    for p in peers:
        p.in_group = id(p) in in_group
        row = by_id.get(p.id, {})
        if p.id in facts_by_id:
            p.group, p.detail = state_from_facts(facts_by_id[p.id])
            p.how = "llm_now"
        else:
            p.group, p.how, p.detail = classify(row.get("description_facts"), row.get("title"), row.get("description"))
    if car_facts is not None:
        car.group, car.detail = state_from_facts(car_facts)
        car.how = "llm_now" if car_facts_now else "llm"
    else:
        car.group, car.how, car.detail = classify(None, car.title, car.description)
    car.mentions_state = says_something_about_state(car.title, car.description)
    s = stats(car.usd, group)
    return Comparison(car=car, fx=fx, basis=basis, n=s["n"], median_usd=s["median"], diff_pct=s["diff_pct"],
                      counts=s["counts"], declaring_n=s["declaring_n"], without_n=s["without_n"],
                      without_median=s["without_median"], declaring_median=s["declaring_median"],
                      pool_n=len(peers), dropped=dropped, peers=peers, reads=reads or {}, demand=demand)


# ---------------------------------------------------------------------------
# Text
# ---------------------------------------------------------------------------

def _car_name(car: Car) -> str:
    return " ".join(str(x) for x in (car.make, car.model, car.trim, car.year) if x)


def _price_line(car: Car, fx: dict[str, Any] | None) -> str:
    parts = [_car_name(car) or f"Aviso {car.id}"]
    parts.append(f"{thousands(car.km)} km" if car.km else "sin km cargados")
    cur = str(car.currency or "").upper()
    if car.price and cur == "USD":
        parts.append(usd(car.price))
    elif car.price and cur == "ARS":
        shown = peso(car.price)
        parts.append(f"{shown} ({usd(car.usd)} al dólar de hoy)" if car.usd is not None
                     else f"{shown} (sin cotización del dólar para convertir)")
    elif car.price:
        parts.append(f"{thousands(car.price)} {cur}".strip())
    else:
        parts.append("sin precio")
    return " · ".join(parts)


def _compare_line(c: Comparison) -> str:
    if c.n == 0:
        return "Sin parecidos para comparar."
    base = f"{c.n} parecidos ({BASIS_LABEL[c.basis]})"
    if c.basis == "model" and not c.car.km:
        base = f"{c.n} parecidos (todo el modelo, año ±1; el aviso no tiene km)"
    if c.n < MIN_N:
        return f"Pocos comparables ({c.n}; {BASIS_LABEL[c.basis]}) · mediana {usd(c.median_usd)}"
    line = f"{base} · mediana {usd(c.median_usd)}"
    if c.diff_pct is None:
        return line + " · sin precio en dólares para comparar"
    pct = int(round(abs(c.diff_pct)))
    if pct == 0:
        return line + " · está en la mediana"
    return line + f" · está {pct} % {'abajo' if c.diff_pct > 0 else 'arriba'}"


def _state_line(c: Comparison) -> str:
    if c.n == 0:
        return ""
    approx = any(p.how == "text" for p in c.peers if p.in_group)
    declare = c.declaring_n
    if declare == 0:
        line = f"Estado declarado: ninguno de los {c.n} declara detalles o algo pendiente"
    else:
        line = f"Estado declarado: {declare} de {c.n} declaran detalles o algo pendiente"
        if c.without_n >= 3 and c.without_median is not None:
            line += f"; sin ellos la mediana es {usd(c.without_median)} ({c.without_n} avisos)"
        else:
            line += f"; quedan {c.without_n} sin declarar, pocos para comparar"
        if declare >= 3 and c.declaring_median is not None:
            line += f"; los que declaran, {usd(c.declaring_median)}"
    if approx:
        line += " (aproximado por texto en parte de los avisos)"
    return line


def _own_line(car: Car) -> str:
    photos = "sin fotos" if car.photos == 0 else f"{car.photos} {'foto' if car.photos == 1 else 'fotos'}"
    km = "km cargados" if car.km else "sin km cargados"
    if car.group == "none":
        desc = "sin descripción"
    elif car.group == "damage":
        desc = "la descripción declara detalles"
    elif car.group == "pending":
        desc = "la descripción declara algo pendiente"
    elif car.mentions_state:
        desc = "la descripción habla del estado y no declara detalles"
    else:
        desc = "la descripción no menciona el estado"
    return f"Su aviso: {photos} · {km} · {desc}"


def _count(level: Any, one: str, many: str, none: str) -> str | None:
    """«ninguna», «pocas» or the number, by dealer_demand_level's rule (a count needs DEMAND_MIN people)."""
    if level == 0:
        return none
    if level == "few":
        return one
    if isinstance(level, int):
        return many.format(n=level)
    return None


def demand_line(d: dict[str, Any] | None) -> str | None:
    """«Compradores (últimos 90 días): …». The searches are those of the last 90 days: «activas hoy» is another
    level and is said apart. A count is shown only with DEMAND_MIN people behind it, else «pocas»."""
    if not d:
        return None
    days = d.get("window_days", DEMAND_DAYS)
    head = f"Compradores (últimos {days} días)"
    model = _count(d.get("model"), "pocas búsquedas del modelo", "{n} búsquedas del modelo", "ninguna búsqueda del modelo")
    if d.get("model") == 0:
        return f"{head}: {model}"
    parts = [model] if model else []
    zone = d.get("zone")
    if zone is None:
        fits = _count(d.get("fits"), "a pocas les entra en año, precio y km",
                      "a {n} les entra en año, precio y km", "a ninguna le entra en año, precio y km")
        if fits:
            parts.append(fits)
        parts.append("sin zona: el aviso no tiene ubicación")
    else:
        fit = _count(zone, "a pocas les entra en año, precio y km en la zona del aviso",
                     "a {n} les entra en año, precio y km en la zona del aviso",
                     "a ninguna le entra en año, precio y km en la zona del aviso")
        if fit:
            parts.append(fit)
        active = _count(d.get("active_zone"), "activas hoy en la zona: pocas", "activas hoy en la zona: {n}",
                        "activas hoy en la zona: ninguna")
        if active:
            parts.append(active)
    return f"{head}: " + "; ".join(parts) if parts else None


def paste_text(c: Comparison) -> str:
    """The lines Juan pastes."""
    lines = [_price_line(c.car, c.fx), _compare_line(c)]
    state = _state_line(c)
    if state:
        lines.append(state)
    lines.append(_own_line(c.car))
    buyers = demand_line(c.demand)
    lines.append(buyers or "Compradores: sin dato en esta corrida")
    return "\n".join(lines)


def render(c: Comparison) -> str:
    out = [paste_text(c), "", "—— Para revisar (no pegar) ——"]
    out.extend(_review_lines(c))
    return "\n".join(out)


def _fx_note(fx: dict[str, Any] | None, today: date | None = None) -> str:
    if not fx:
        return "Dólar: no hay cotización guardada; los avisos en pesos quedan afuera de la comparación."
    note = f"Dólar usado: {fx['kind']} {peso(fx['rate'])} del {fx['date']}"
    try:
        age = ((today or datetime.now(timezone.utc).date()) - date.fromisoformat(str(fx["date"]))).days
    except ValueError:
        age = 0
    if age > FX_STALE_DAYS:
        note += f" (hace {age} días: puede estar viejo)"
    if fx["kind"] != "blue":
        note += " (no hay blue guardado)"
    return note


def _review_lines(c: Comparison) -> list[str]:
    out = [_fx_note(c.fx)]
    r = c.reads
    if r:
        out.append("Lecturas: {made} hechas ahora con IA ({failed} fallaron); {stored} ya leídas; {text} por texto "
                   "aproximado; {none} sin descripción.".format(**{k: r.get(k, 0) for k in
                                                                    ("made", "failed", "stored", "text", "none")}))
    if c.dropped and any(c.dropped.values()):
        why = {"directo": "carga directa", "no_vehiculo": "no es un vehículo", "mismo_auto": "mismo auto en otra fuente", "sin_usd": "sin precio convertible",
               "precio_bajo": "precio muy bajo (probable anticipo)"}
        out.append("Dejados afuera: " + ", ".join(f"{v} ({why[k]})" for k, v in c.dropped.items() if v))
    out.append(f"El auto: {c.car.source or '?'} · estado declarado: {GROUP_LABEL[c.car.group]}"
               f"{' (aproximado)' if c.car.how == 'text' else ''}"
               f"{' · ' + c.car.detail if c.car.detail else ''} · {c.car.url or ''}")
    out.append("")
    out.append(f"Parecidos usados ({sum(1 for p in c.peers if p.in_group)}; el resto del pool, {sum(1 for p in c.peers if not p.in_group)}, no entró):")
    for p in sorted((p for p in c.peers if p.in_group), key=lambda p: (p.usd, p.id or 0)):
        mark = {"llm": "", "llm_now": " (leído ahora)", "text": " (aprox.)", "none": ""}[p.how]
        orig = "" if str(p.currency).upper() == "USD" else f" ({peso(p.price)})" if p.price else ""
        out.append(f"- {p.source or '?'} · {p.year or '?'} · {thousands(p.km) + ' km' if p.km is not None else 'sin km'} · "
                   f"{usd(p.usd)}{orig} · {GROUP_LABEL[p.group]}{mark}"
                   f"{': ' + p.detail if p.detail else ''} · {p.url or ''}")
    return out


def as_json(c: Comparison) -> dict[str, Any]:
    d = asdict(c)
    d["car"].pop("description", None)
    d["text"] = paste_text(c)
    d["basis_label"] = BASIS_LABEL[c.basis]
    return d


# ---------------------------------------------------------------------------
# Database (read only)
# ---------------------------------------------------------------------------

_CAR_COLUMNS = ("id, source, url, title, description, description_facts, images, make, model, trim, year, "
                "mileage_km, price, currency, price_usd, lat, lon, seller_type")
_POOL_COLUMNS = ("id, source, url, title, description, description_facts, trim, year, mileage_km, price, currency, "
                 "attributes")


async def read_only(cx) -> None:
    await cx.execute("SET TRANSACTION READ ONLY")
    await cx.execute("SET LOCAL statement_timeout = '60s'")


def url_variants(url: str) -> list[str]:
    """The URL as typed, without query and fragment, and without the trailing slash."""
    url = url.strip()
    parts = urlsplit(url)
    bare = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    return list(dict.fromkeys(u for u in (url, bare, bare.rstrip("/"), bare.rstrip("/") + "/") if u))


async def find_car(cx, ref: str) -> dict[str, Any] | None:
    ref = ref.strip()
    if ref.isdigit():
        return await (await cx.execute(f"SELECT {_CAR_COLUMNS} FROM listings WHERE id = %s", (int(ref),))).fetchone()
    return await (await cx.execute(
        f"SELECT {_CAR_COLUMNS} FROM listings WHERE url = ANY(%s) ORDER BY last_seen_at DESC LIMIT 1",
        (url_variants(ref),))).fetchone()


async def load_pool(cx, listing_id: int) -> list[dict[str, Any]]:
    """comparable_pool() with a km window wide enough to leave the whole model to the cascade."""
    rows = await (await cx.execute(
        f"SELECT {_POOL_COLUMNS} FROM public.comparable_pool(%s, NULL, 10000, NULL)", (listing_id,))).fetchall()
    return [dict(r) for r in rows]


def _level(x: Any) -> Any:
    """dealer_demand_level: 0, the number of searches when DEMAND_MIN people are behind them, else «few»."""
    if not isinstance(x, Mapping):
        return None
    searches, people = int(x.get("searches") or 0), int(x.get("people") or 0)
    if searches == 0:
        return 0
    return searches if people >= DEMAND_MIN else "few"


async def load_demand(cx, car: Mapping[str, Any]) -> dict[str, Any] | None:
    """dealer_demand() over the car's own location (a dealer's car: its zone). None when it cannot be read."""
    if not car.get("make") or not car.get("model"):
        return None
    try:
        async with cx.transaction():           # a savepoint: a failure must not abort the read-only transaction
            row = await (await cx.execute(
                "SELECT public.dealer_demand(%s, %s, %s, %s, %s, %s, %s, %s, '{}'::uuid[], %s) AS d",
                (car["make"], car["model"], car.get("year"), car.get("price"), car.get("currency"),
                 car.get("mileage_km"), car.get("lat"), car.get("lon"), car.get("source")))).fetchone()
    except Exception:
        return None
    raw = (row or {}).get("d")
    if not isinstance(raw, Mapping):
        return None
    return {"model": _level(raw.get("model")), "fits": _level(raw.get("fits")), "zone": _level(raw.get("zone")),
            "active_zone": _level(raw.get("active_zone")),
            "window_days": DEMAND_DAYS, "zone_known": raw.get("zone") is not None}


async def compare(ref: str, *, read: bool, max_reads: int, provider: Any = None) -> Comparison | None:
    async with db.connection() as cx:
        await read_only(cx)
        row = await find_car(cx, ref)
        if row is None:
            return None
        pool = await load_pool(cx, row["id"])
        fx = await fx_repo.latest_stored(cx)
        demand = await load_demand(cx, row)
    photos = len(row["images"]) if isinstance(row.get("images"), list) else 0
    rate = fx["rate"] if fx else None
    car = Car(id=row["id"], source=row.get("source"), url=row.get("url"), title=row.get("title"),
              make=row.get("make"), model=row.get("model"), trim=row.get("trim"), year=row.get("year"),
              km=row.get("mileage_km"), price=_num(row.get("price")), currency=row.get("currency"),
              usd=price_usd_today(row.get("price"), row.get("currency"), rate), photos=photos,
              description=row.get("description"))
    facts_now: dict[Any, dict] = {}
    counters = {"made": 0, "failed": 0}
    car_facts = row["description_facts"] if usable_facts(row.get("description_facts")) else None
    car_now = False
    if read:
        # Which peers will be used decides what is read: the car first, then the used group.
        peers, _ = pool_filter(pool, rate)
        _, group = choose_group(car.trim, car.km, peers)
        used = {p.id for p in group}
        by_id = {r["id"]: r for r in pool}
        todo = []
        if car_facts is None and has_description(row.get("description")):
            todo.append({"key": "car", "title": row.get("title"), "description": row.get("description")})
        for pid in sorted(used):
            r = by_id[pid]
            if not usable_facts(r.get("description_facts")) and has_description(r.get("description")):
                todo.append({"key": pid, "title": r.get("title"), "description": r.get("description")})
        facts_now, made, failed = await read_now(provider.extract_listing_facts, todo, max_reads)
        counters = {"made": made, "failed": failed}
        if "car" in facts_now:
            car_facts, car_now = facts_now.pop("car"), True
    result = build(car, pool, fx, facts_by_id=facts_now, car_facts=car_facts, car_facts_now=car_now, demand=demand)
    used_peers = [p for p in result.peers if p.in_group]
    result.reads = {**counters,
                    "stored": sum(1 for p in used_peers if p.how == "llm"),
                    "text": sum(1 for p in used_peers if p.how == "text"),
                    "none": sum(1 for p in used_peers if p.how == "none")}
    return result


async def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("aviso", help="id del aviso o su url")
    p.add_argument("--read", action="store_true",
                   help="leer ahora con el proveedor de IA las descripciones no leídas (en memoria, sin guardar)")
    p.add_argument("--max-reads", type=int, default=40, help="tope de lecturas con --read (por defecto 40)")
    p.add_argument("--json", action="store_true", help="la misma comparación como JSON")
    args = p.parse_args(argv)
    provider = None
    if args.read:
        from llm.provider import build_provider
        provider = build_provider()
    await db.open_pool()
    try:
        result = await compare(args.aviso, read=args.read, max_reads=args.max_reads, provider=provider)
    finally:
        await db.close_pool()
    if result is None:
        print(f"No encontré el aviso {args.aviso!r}.", file=sys.stderr)
        return 1
    print(json.dumps(as_json(result), ensure_ascii=False, indent=2, default=str) if args.json else render(result))
    return 0


if __name__ == "__main__":
    sys.exit(run(main()))
