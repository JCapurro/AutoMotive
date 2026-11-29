"""
Measures what «dólar de hoy» would change in the price comparisons (read-only), docs/DOLAR_DE_HOY.md.

listings.price_usd of a listing in pesos stays at the blue of the day its price was seen. This tool takes a
sample of matches of searches with access, rebuilds the price reference twice from the comparables pool of
today (public.comparable_listings, as public.comparables() reads it) and compares:

  1  parity   the cascade rebuilt with the frozen price_usd against matches.price_ref (median, n, level_used,
              diff_pct) and the level rebuilt with the worker's own scoring against matches.level. Under 95 %
              the report says so first: without parity nothing else can be believed;
  2  today    the same cascade with the listing and its comparables converted at the latest stored blue
              (db.repos.fx.latest_stored): the change of diff_pct, the matches that change level, the ones
              that cross the opportunity gate (app_config.opportunity_gate);
  3  models   the 20 models with most active listings: stored median against the median at today's dollar;
  4  alerts   the opportunities sent in the last --since-days that would not be one today (with today's
              comparables, not the ones of that day).

Usage (from worker/):
    python -m tools.fx_report [--sample 2000] [--model "Toyota Corolla"] [--since-days 14] [--seed N]
                              [--json] [--out ARCHIVO]

diff_pct positive = cheaper than the median. It only reads: one READ ONLY transaction on DATABASE_URL, safe
against production; nothing is written, nothing is restated.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import db
from aio import run
from intelligence.comparables import PriceRef
from intelligence.config import IntelligenceConfig, opportunity_gate
from intelligence.engine import assess
from intelligence.fx_today import price_usd_today
from intelligence.levels import ORDER, rank

PARITY_MIN = 0.95
DEFAULT_SAMPLE = 2000
DEFAULT_SINCE_DAYS = 14
TOP_MODELS = 20
DEFAULT_FLOOR = 0.35
EXCLUDED = "excluida"

# What counts as the same reference: public.comparables() rounds the median to 2 decimals and diff_pct too.
MEDIAN_TOL = 0.02
DIFF_TOL = 0.05

_CONFIG_KEYS = ("score_weights", "level_thresholds", "comparables", "score_curves", "red_flags", "risk",
                "score_model_f3", "fair_value", "listing_noise", "trim_soft_cap", "opportunity_gate")


# ---------------------------------------------------------------------------
# Pure pieces: the cascade of public.comparables()
# ---------------------------------------------------------------------------

def _num(x: Any) -> float | None:
    if isinstance(x, bool) or x is None:
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def percentile_cont(values: Sequence[float], q: float) -> float | None:
    """Postgres' percentile_cont: linear interpolation between the closest ranks; None without values."""
    if not values:
        return None
    vs = sorted(values)
    pos = (len(vs) - 1) * q
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(vs) - 1)
    return vs[lo] + (vs[hi] - vs[lo]) * (pos - lo)


def round_half_up(x: float, digits: int = 0) -> float:
    """Postgres' round(numeric, digits): half away from zero (the values here are positive)."""
    k = 10 ** digits
    return math.floor(x * k + 0.5) / k


def _lower(x: Any) -> str | None:
    return x.lower() if isinstance(x, str) else None


@dataclass(frozen=True)
class Comparable:
    """One row of public.comparable_listings(), the columns the cascade reads."""
    price: float | None
    currency: str | None
    price_usd: float | None
    mileage_km: float | None
    trim: str | None
    transmission: str | None
    seller_type: str | None
    dealer_inferred: bool | None

    @classmethod
    def from_row(cls, r: Mapping[str, Any]) -> "Comparable":
        return cls(_num(r.get("price")), r.get("currency"), _num(r.get("price_usd")), _num(r.get("mileage_km")),
                   r.get("trim"), r.get("transmission"), r.get("seller_type"), r.get("dealer_inferred"))

    @property
    def is_dealer(self) -> bool:
        return bool(self.seller_type == "dealer" or self.dealer_inferred)

    @property
    def is_private(self) -> bool:
        return bool(self.seller_type == "private" and not self.dealer_inferred)


def build_ref(pool: Iterable[Comparable], target: Mapping[str, Any], *, min_n: int, floor_of_p75: float,
              rate: float | None = None, today: bool = False) -> PriceRef | None:
    """public.comparables() on an already fetched pool (migrations 20261125120000 and 20261215120000).

    Floor: a comparable under floor_of_p75 × the p75 of the whole pool is left out of every level. Cascade: the
    first of trim+transmission, transmission, model with n >= min_n (the model level always, however small).
    `today`: the target and every comparable at price_usd_today(…, rate) instead of the stored price_usd.
    None when the listing has no make or model (the SQL function returns null)."""
    if not target.get("make") or not target.get("model"):
        return None

    def usd(price, currency, stored) -> float | None:
        return price_usd_today(price, currency, stored, rate) if today else _num(stored)

    raw = [(usd(c.price, c.currency, c.price_usd), c) for c in pool]
    raw = [(p, c) for p, c in raw if p is not None and p > 0]
    p75 = percentile_cont([p for p, _ in raw], 0.75)
    floor = floor_of_p75 * p75 if p75 is not None else None
    kept = [(p, c) for p, c in raw if floor is None or p >= floor]
    t_trim, t_trans = _lower(target.get("trim")), target.get("transmission")

    def same_trim_transmission(c: Comparable) -> bool:
        return t_trim is not None and _lower(c.trim) == t_trim and t_trans is not None and c.transmission == t_trans

    def same_transmission(c: Comparable) -> bool:
        return t_trans is not None and c.transmission == t_trans

    price = usd(target.get("price"), target.get("currency"), target.get("price_usd"))
    for level_rank, (level_used, keep) in enumerate((("trim_transmission", same_trim_transmission),
                                                     ("transmission", same_transmission),
                                                     ("model", lambda c: True)), start=1):
        rows = [(p, c) for p, c in kept if keep(c)]
        if len(rows) < min_n and level_rank < 3:
            continue
        prices = [p for p, _ in rows]
        median = percentile_cont(prices, 0.5)
        km = percentile_cont([c.mileage_km for _, c in rows if c.mileage_km is not None], 0.5)
        dealers = [p for p, c in rows if c.is_dealer]
        privates = [p for p, c in rows if c.is_private]
        dealer_median, private_median = percentile_cont(dealers, 0.5), percentile_cont(privates, 0.5)
        diff = (round_half_up((1 - price / median) * 100, 2)
                if median and median > 0 and price and price > 0 else None)
        return PriceRef(n=len(rows), level_used=level_used,
                        median=round_half_up(median, 2) if median is not None else None,
                        p25=round_half_up(v, 2) if (v := percentile_cont(prices, 0.25)) is not None else None,
                        p75=round_half_up(v, 2) if (v := percentile_cont(prices, 0.75)) is not None else None,
                        median_km=round_half_up(km) if km is not None else None, diff_pct=diff,
                        dealer_median=round_half_up(dealer_median, 2) if dealer_median is not None else None,
                        dealer_n=len(dealers),
                        private_median=round_half_up(private_median, 2) if private_median is not None else None,
                        private_n=len(privates))
    return None  # unreachable: the model level always answers


def same_ref(stored: PriceRef | None, rebuilt: PriceRef | None) -> dict[str, bool]:
    """Field by field: median, n, level_used, diff_pct, and all of them (`all`)."""
    if stored is None or rebuilt is None:
        ok = stored is None and rebuilt is None
        return {"median": ok, "n": ok, "level_used": ok, "diff_pct": ok, "all": ok}

    def close(a: float | None, b: float | None, tol: float) -> bool:
        return a is None and b is None or (a is not None and b is not None and abs(a - b) <= tol)

    out = {"median": close(stored.median, rebuilt.median, MEDIAN_TOL), "n": stored.n == rebuilt.n,
           "level_used": stored.level_used == rebuilt.level_used,
           "diff_pct": close(stored.diff_pct, rebuilt.diff_pct, DIFF_TOL)}
    out["all"] = all(out.values())
    return out


# ---------------------------------------------------------------------------
# Level: the worker's own scoring
# ---------------------------------------------------------------------------

def level_of(listing: Mapping[str, Any], profile: Mapping[str, Any], ref: PriceRef | None,
             cfg: IntelligenceConfig, now: datetime, fx_rate: float | None) -> tuple[str, int | None] | None:
    """(level, score) of intelligence.engine.assess, or (EXCLUDED, None) when it is not a match or is excluded
    (the 65 % guard, a down payment). None when the scoring itself failed."""
    try:
        result, score, _ = assess(listing, profile, price_ref=ref, cfg=cfg, now=now, fx_rate=fx_rate,
                                  timing_belt=listing.get("timing_belt"))
    except Exception:
        return None
    if not result.is_match or score.excluded:
        return EXCLUDED, None
    return score.level, score.score


def credible(ref: PriceRef | None, gate: Mapping[str, Any]) -> bool:
    """Whether a high may be called an opportunity: diff_pct at least min_pct over at least min_n comparables
    (notifications.engine.credible_opportunity, without its «gate off» shortcut)."""
    d = ref.diff_pct if ref is not None else None
    return bool(ref is not None and d is not None and d >= gate["min_pct"] and ref.n >= gate["min_n"])


def is_opportunity(level: str | None, ref: PriceRef | None, gate: Mapping[str, Any]) -> bool:
    return level == "high" and credible(ref, gate)


# ---------------------------------------------------------------------------
# One match, three ways
# ---------------------------------------------------------------------------

@dataclass
class Case:
    match_id: int
    listing_id: int
    currency: str | None
    stored: PriceRef | None
    frozen: PriceRef | None
    today: PriceRef | None
    stored_level: str | None
    level_stored_ref: str | None       # the worker's scoring with the stored price_ref
    level_frozen: str | None           # … with the reference rebuilt on the frozen price_usd
    level_today: str | None            # … with the reference rebuilt at today's dollar
    scored: bool = True                # False: the scoring failed in one of the variants
    sql_ref: PriceRef | None = None    # public.comparables() run now, in the same transaction
    has_sql: bool = False              # whether it was run for this listing
    age_hours: float | None = None     # hours since matches.updated_at (the last score)


def case_for(match: Mapping[str, Any], listing: Mapping[str, Any], profile: Mapping[str, Any] | None,
             pool: Sequence[Comparable], cfg: IntelligenceConfig, *, rate: float, floor_of_p75: float,
             sql_refs: Mapping[int, PriceRef | None] | None = None, now_utc: datetime | None = None) -> Case:
    min_n = cfg.min_n
    stored = PriceRef.from_json(match.get("price_ref"))
    frozen = build_ref(pool, listing, min_n=min_n, floor_of_p75=floor_of_p75)
    today = build_ref(pool, listing, min_n=min_n, floor_of_p75=floor_of_p75, rate=rate, today=True)
    now = match.get("updated_at") or datetime.now(timezone.utc)
    levels: list[str | None] = []
    if profile is not None:
        for ref in (stored, frozen, today):
            got = level_of(listing, profile, ref, cfg, now, rate)
            levels.append(got[0] if got else None)
    else:
        levels = [None, None, None]
    return Case(match_id=match["id"], listing_id=listing["id"], currency=listing.get("currency"), stored=stored,
                frozen=frozen, today=today, stored_level=match.get("level"), level_stored_ref=levels[0],
                level_frozen=levels[1], level_today=levels[2], scored=all(v is not None for v in levels),
                sql_ref=(sql_refs or {}).get(listing["id"]), has_sql=listing["id"] in (sql_refs or {}),
                age_hours=((now_utc - match["updated_at"]).total_seconds() / 3600
                           if now_utc and match.get("updated_at") else None))


# ---------------------------------------------------------------------------
# Aggregates
# ---------------------------------------------------------------------------

def _share(k: int, n: int) -> float | None:
    return k / n if n else None


def _ref_json(ref: PriceRef | None) -> dict[str, Any] | None:
    return None if ref is None else {"n": ref.n, "level_used": ref.level_used, "median": ref.median,
                                     "diff_pct": ref.diff_pct}


def _field_shares(pairs: Sequence[tuple[PriceRef | None, PriceRef | None]]) -> tuple[dict, dict]:
    fields = {"median": 0, "n": 0, "level_used": 0, "diff_pct": 0, "all": 0}
    for a, b in pairs:
        for k, ok in same_ref(a, b).items():
            fields[k] += ok
    return {k: _share(v, len(pairs)) for k, v in fields.items()}, fields


def parity(cases: Sequence[Case], examples: int = 5) -> dict[str, Any]:
    """Two comparisons, only the first has a threshold:

    * calc (decides): the cascade rebuilt here, on the frozen price_usd, against public.comparables() run now in
      the same transaction. It should be ~100 %; below PARITY_MIN the report says so first;
    * drift (informative): public.comparables() run now against the stored matches.price_ref, with the hours since
      the last score. How much the set of comparables moved, not an error of this tool."""
    with_sql = [c for c in cases if c.has_sql]
    calc_ref, calc_count = _field_shares([(c.sql_ref, c.frozen) for c in with_sql])
    drift_ref, drift_count = _field_shares([(c.stored, c.sql_ref) for c in with_sql])
    wrong = [c for c in with_sql if not same_ref(c.sql_ref, c.frozen)["all"]][:examples]
    hours = [c.age_hours for c in with_sql if c.age_hours is not None]
    scored = [c for c in cases if c.scored]
    by_ref = sum(c.level_stored_ref == c.stored_level for c in scored)
    n = len(with_sql)
    return {"n": len(cases), "calc": {"n": n, "ref": calc_ref, "ref_count": calc_count},
            "drift": {"n": n, "ref": drift_ref, "ref_count": drift_count, "median_hours": _median(hours)},
            "examples": [{"match_id": c.match_id, "listing_id": c.listing_id, "sql": _ref_json(c.sql_ref),
                          "rebuilt": _ref_json(c.frozen)} for c in wrong],
            "level_n": len(scored), "level_with_stored_ref": _share(by_ref, len(scored)),
            "ok": bool(n) and calc_count["all"] / n >= PARITY_MIN}


def summary(values: Sequence[float]) -> dict[str, Any]:
    """n, mean, median, p10, p90, min, max of a list."""
    if not values:
        return {"n": 0}
    return {"n": len(values), "mean": sum(values) / len(values), "median": percentile_cont(values, 0.5),
            "p10": percentile_cont(values, 0.1), "p90": percentile_cont(values, 0.9),
            "min": min(values), "max": max(values)}


def change_in_diff(cases: Sequence[Case]) -> dict[str, Any]:
    """Distribution of diff_pct today − diff_pct frozen (points; positive = looks cheaper at today's dollar),
    overall and by the currency the listing is published in."""
    def deltas(group: Iterable[Case]) -> list[float]:
        return [c.today.diff_pct - c.frozen.diff_pct for c in group
                if c.frozen and c.today and c.frozen.diff_pct is not None and c.today.diff_pct is not None]

    all_d = deltas(cases)
    out: dict[str, Any] = {"all": summary(all_d), "by_currency": {}}
    for cur in sorted({c.currency or "?" for c in cases}):
        out["by_currency"][cur] = summary(deltas(c for c in cases if (c.currency or "?") == cur))
    out["share_abs_ge"] = {str(t): _share(sum(abs(d) >= t for d in all_d), len(all_d)) for t in (1, 3, 5)}
    ratios = [c.frozen.median / c.today.median - 1 for c in cases
              if c.frozen and c.today and c.frozen.median and c.today.median]
    out["median_ratio_pct"] = {k: (v * 100 if isinstance(v, float) else v) for k, v in summary(ratios).items()}
    return out


def level_changes(pairs: Iterable[tuple[str | None, str | None]]) -> dict[str, Any]:
    """Transitions frozen → today of the levels (EXCLUDED included) and how many go up or down."""
    moves: Counter[tuple[str, str]] = Counter()
    total = up = down = 0
    for before, after in pairs:
        if before is None or after is None:
            continue
        total += 1
        if before == after:
            continue
        moves[(before, after)] += 1
        if before != EXCLUDED and after != EXCLUDED:
            up += rank(after) > rank(before)
            down += rank(after) < rank(before)
    return {"n": total, "changed": sum(moves.values()), "up": up, "down": down,
            "to_excluded": sum(v for (_, b), v in moves.items() if b == EXCLUDED),
            "from_excluded": sum(v for (a, _), v in moves.items() if a == EXCLUDED),
            "moves": {f"{a}>{b}": v for (a, b), v in sorted(moves.items())}}


def gate_crossings(cases: Sequence[Case], gate: Mapping[str, Any]) -> dict[str, Any]:
    """Matches that pass the opportunity gate (diff_pct >= min_pct over >= min_n) with one reference and not the other."""
    pairs = [(credible(c.frozen, gate), credible(c.today, gate)) for c in cases if c.frozen or c.today]
    return {"n": len(pairs), "min_pct": gate["min_pct"], "min_n": gate["min_n"], "enabled": gate.get("enabled", False),
            "frozen": sum(a for a, _ in pairs), "today": sum(b for _, b in pairs),
            "lose": sum(a and not b for a, b in pairs), "gain": sum(b and not a for a, b in pairs)}


def _median(values: Sequence[float]) -> float | None:
    return percentile_cont(values, 0.5)


def by_model(listings: Iterable[Mapping[str, Any]], rate: float, cases: Sequence[Case],
             case_models: Mapping[int, str], top: int = TOP_MODELS) -> list[dict[str, Any]]:
    """The `top` models with most listings: median of price_usd stored against at today's dollar (all their active
    listings), and the median of the price references of the sampled matches, stored-dollar against today's."""
    groups: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for r in listings:
        if r.get("make") and r.get("model"):
            groups[f"{r['make']} {r['model']}".lower()].append(r)
    refs: dict[str, tuple[list[float], list[float]]] = defaultdict(lambda: ([], []))
    for c in cases:
        key = case_models.get(c.listing_id)
        if key and c.frozen and c.today and c.frozen.median and c.today.median:
            refs[key][0].append(c.frozen.median)
            refs[key][1].append(c.today.median)
    out = []
    for key, rows in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:top]:
        stored = [v for r in rows if (v := _num(r.get("price_usd"))) and v > 0]
        today = [v for r in rows if (v := price_usd_today(r.get("price"), r.get("currency"), r.get("price_usd"), rate))
                 and v > 0]
        ms, mt = _median(stored), _median(today)
        rf, rt = refs.get(key, ([], []))
        rs, rtd = _median(rf), _median(rt)
        out.append({"model": key, "listings": len(rows),
                    "ars_share": _share(sum(str(r.get("currency") or "").upper() == "ARS" for r in rows), len(rows)),
                    "median_stored": ms, "median_today": mt,
                    "gap_pct": (ms / mt - 1) * 100 if ms and mt else None,
                    "refs_n": len(rf), "ref_stored": rs, "ref_today": rtd,
                    "ref_gap_pct": (rs / rtd - 1) * 100 if rs and rtd else None})
    return out


def opportunities(cases: Sequence[Case], gate: Mapping[str, Any], *, notified: int, without_match: int) -> dict[str, Any]:
    """Opportunities sent in the window, judged again with today's comparables: `frozen` is what they are with
    the stored dollar, `today` with today's. «Lose» is the ones that stop being one only because of the dollar."""
    evaluable = [c for c in cases if c.scored]
    frozen = [is_opportunity(c.level_frozen, c.frozen, gate) for c in evaluable]
    today = [is_opportunity(c.level_today, c.today, gate) for c in evaluable]
    lose_level = sum(c.level_frozen == "high" and c.level_today != "high" for c in evaluable)
    lose_gate = sum(credible(c.frozen, gate) and not credible(c.today, gate) for c in evaluable)
    return {"notified": notified, "without_match": without_match, "evaluable": len(evaluable),
            "still_frozen": sum(frozen), "still_today": sum(today),
            "not_today": len(evaluable) - sum(today),
            "lose": sum(f and not t for f, t in zip(frozen, today)),
            "lose_by_level": lose_level, "lose_by_gate": lose_gate,
            "gain": sum(t and not f for f, t in zip(frozen, today)),
            "high_frozen": sum(c.level_frozen == "high" for c in evaluable),
            "high_today": sum(c.level_today == "high" for c in evaluable),
            "gated_frozen": sum(frozen), "gated_today": sum(today),
            "not_high_frozen": sum(c.level_frozen != "high" for c in evaluable)}


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

@dataclass
class Data:
    rate: float
    rate_kind: str
    rate_date: str
    cfg: IntelligenceConfig
    gate: dict[str, Any]
    floor_of_p75: float
    matches: list[dict[str, Any]] = field(default_factory=list)
    listings: dict[int, dict[str, Any]] = field(default_factory=dict)
    profiles: dict[int, dict[str, Any]] = field(default_factory=dict)
    pools: dict[int, list[Comparable]] = field(default_factory=dict)
    model_listings: list[dict[str, Any]] = field(default_factory=list)
    opp_matches: list[dict[str, Any]] = field(default_factory=list)
    opp_notified: int = 0
    # Delivered opportunities by status: 'sent' (an email of its own) and 'digest' (inside a summary).
    sql_refs: dict[int, PriceRef | None] = field(default_factory=dict)
    now: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    opp_counts: dict[str, int] = field(default_factory=dict)
    opp_status: dict[int, str] = field(default_factory=dict)      # match id -> status ('sent' wins)
    opp_without_match: int = 0
    sample: int = DEFAULT_SAMPLE
    model: str | None = None
    since_days: int = DEFAULT_SINCE_DAYS


async def read_only(cx) -> None:
    await cx.execute("SET TRANSACTION READ ONLY")
    await cx.execute("SET LOCAL statement_timeout = '300s'")


async def _config(cx) -> dict[str, Any]:
    rows = await (await cx.execute("SELECT key, value FROM app_config WHERE key = ANY(%s)",
                                   (list(_CONFIG_KEYS),))).fetchall()
    return {r["key"]: r["value"] for r in rows}


_SAMPLE_SQL = (
    "WITH live AS MATERIALIZED (SELECT id FROM search_profiles WHERE enabled AND public.search_access_active(id)) "
    "SELECT m.id, m.search_profile_id, m.listing_id, m.score, m.level::text AS level, m.price_ref, m.updated_at "
    "  FROM matches m JOIN live ON live.id = m.search_profile_id JOIN listings l ON l.id = m.listing_id "
    " WHERE l.status = 'active' AND m.price_ref IS NOT NULL "
    "   AND (%(model)s::text IS NULL OR lower(l.make || ' ' || l.model) = lower(%(model)s::text)) "
    " ORDER BY md5(m.id::text || %(seed)s::text) LIMIT %(n)s")

_POOL_SQL = ("SELECT o.price::float8 AS price, o.currency, o.price_usd::float8 AS price_usd, o.mileage_km, o.trim, "
             "       o.transmission, o.seller_type, o.dealer_inferred "
             "  FROM public.comparable_listings(%s, %s, %s, %s) o")

_MODELS_SQL = (
    "SELECT lower(make) AS make, lower(model) AS model, price::float8 AS price, currency, price_usd::float8 AS price_usd "
    "  FROM listings WHERE status = 'active' AND price_usd > 0 AND NOT price_partial AND source <> 'directo' "
    "   AND make IS NOT NULL AND model IS NOT NULL AND last_seen_at >= now() - interval '30 days' "
    "   AND (%(model)s::text IS NULL OR lower(make || ' ' || model) = lower(%(model)s::text))")

_OPPS_SQL = (
    "SELECT n.match_id, n.status::text AS status FROM notifications n "
    " WHERE n.kind = 'opportunity' AND n.status IN ('sent', 'digest') "
    "   AND n.created_at >= now() - make_interval(days => %(days)s) "
    "   AND (%(model)s::text IS NULL OR EXISTS (SELECT 1 FROM listings l WHERE l.id = n.listing_id "
    "        AND lower(l.make || ' ' || l.model) = lower(%(model)s::text))) "
    " ORDER BY n.created_at DESC LIMIT 5000")


async def _load_pools(cx, listing_ids: Iterable[int], listings: Mapping[int, Mapping[str, Any]],
                      cfg: IntelligenceConfig, pools: dict[int, list[Comparable]]) -> None:
    c = cfg.comparables
    for lid in dict.fromkeys(listing_ids):
        row = listings.get(lid)
        if lid in pools or row is None or not row.get("make") or not row.get("model"):
            continue
        rows = await (await cx.execute(_POOL_SQL, (lid, c.get("year_tol"), c.get("km_tol_pct"),
                                                  c.get("max_age_days")))).fetchall()
        pools[lid] = [Comparable.from_row(r) for r in rows]


async def load(cx, *, sample: int, model: str | None, since_days: int, seed: str) -> Data | None:
    """Everything the report needs, inside the caller's READ ONLY transaction. None without a stored quote."""
    from db.repos import listings as listings_repo
    from intelligence import comparables as comparables_mod
    from db.repos import profiles as profiles_repo
    from db.repos.fx import latest_stored

    quote = await latest_stored(cx)
    if quote is None:
        return None
    values = await _config(cx)
    cfg = IntelligenceConfig.from_app_config(values)
    floor = _num((cfg.comparables or {}).get("floor_of_p75"))
    data = Data(rate=quote["rate"], rate_kind=quote["kind"], rate_date=quote["date"], cfg=cfg,
                gate=opportunity_gate(values.get("opportunity_gate")),
                floor_of_p75=DEFAULT_FLOOR if floor is None else floor,
                sample=sample, model=model, since_days=since_days)
    data.matches = [dict(r) for r in await (await cx.execute(
        _SAMPLE_SQL, {"model": model, "seed": seed, "n": sample})).fetchall()]
    opp_rows = await (await cx.execute(_OPPS_SQL, {"days": since_days, "model": model})).fetchall()
    opp_ids = [r["match_id"] for r in opp_rows]
    data.opp_counts = dict(Counter(r["status"] for r in opp_rows))
    for r in opp_rows:
        if r["match_id"] is not None and data.opp_status.get(r["match_id"]) != "sent":
            data.opp_status[r["match_id"]] = r["status"]
    data.opp_notified = len(opp_ids)
    data.opp_without_match = sum(i is None for i in opp_ids)
    opp_ids = [i for i in dict.fromkeys(opp_ids) if i is not None]
    if opp_ids:
        data.opp_matches = [dict(r) for r in await (await cx.execute(
            "SELECT m.id, m.search_profile_id, m.listing_id, m.score, m.level::text AS level, m.price_ref, m.updated_at "
            "  FROM matches m WHERE m.id = ANY(%s)", (opp_ids,))).fetchall()]
    data.opp_without_match += len(opp_ids) - len(data.opp_matches)

    all_matches = data.matches + data.opp_matches
    listing_ids = list(dict.fromkeys(m["listing_id"] for m in all_matches))
    data.listings = await listings_repo.rows_for_scoring(cx, listing_ids)
    profile_ids = list(dict.fromkeys(m["search_profile_id"] for m in all_matches))
    if profile_ids:
        rows = await (await cx.execute(profiles_repo._SELECT + " WHERE sp.id = ANY(%s)", (profile_ids,))).fetchall()
        data.profiles = {r["id"]: profiles_repo._to_alert(r)["profile"] for r in rows}
    await _load_pools(cx, listing_ids, data.listings, cfg, data.pools)
    # public.comparables() itself, now, for the sampled listings only (the parity of the calculation).
    sampled = [i for i in dict.fromkeys(m["listing_id"] for m in data.matches) if i in data.pools]
    data.sql_refs = await comparables_mod.fetch_many(cx, sampled, cfg.comparables)
    data.model_listings = [dict(r) for r in await (await cx.execute(_MODELS_SQL, {"model": model})).fetchall()]
    return data


async def read(*, sample: int, model: str | None, since_days: int, seed: str) -> Data | None:
    async with db.connection() as cx:
        await read_only(cx)
        return await load(cx, sample=sample, model=model, since_days=since_days, seed=seed)


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------

def _cases(data: Data, matches: Iterable[Mapping[str, Any]]) -> list[Case]:
    out = []
    for m in matches:
        listing = data.listings.get(m["listing_id"])
        if listing is None or m["listing_id"] not in data.pools:
            continue
        out.append(case_for(m, listing, data.profiles.get(m["search_profile_id"]), data.pools[m["listing_id"]],
                            data.cfg, rate=data.rate, floor_of_p75=data.floor_of_p75,
                            sql_refs=data.sql_refs, now_utc=data.now))
    return out


def analyze(data: Data) -> dict[str, Any]:
    """The whole report as plain data (also the --json output). Pure."""
    cases = _cases(data, data.matches)
    case_models = {lid: f"{r['make']} {r['model']}".lower() for lid, r in data.listings.items()
                   if r.get("make") and r.get("model")}
    opp_cases = _cases(data, data.opp_matches)
    scored = [c for c in cases if c.scored]
    by_status = {}
    for st in ("sent", "digest"):
        group = [c for c in opp_cases if data.opp_status.get(c.match_id) == st]
        by_status[st] = opportunities(group, data.gate, notified=data.opp_counts.get(st, 0),
                                      without_match=max(0, data.opp_counts.get(st, 0) - len(group)))
    return {
        "quote": {"rate": data.rate, "kind": data.rate_kind, "date": data.rate_date},
        "sample": {"asked": data.sample, "matches": len(data.matches), "evaluated": len(cases),
                   "listings": len({c.listing_id for c in cases}), "model": data.model},
        "parity": parity(cases),
        "change": {"diff": change_in_diff(cases),
                   "levels": level_changes((c.level_frozen, c.level_today) for c in scored),
                   "level_scored": len(scored), "gate": gate_crossings(cases, data.gate)},
        "models": by_model(data.model_listings, data.rate, cases, case_models),
        "opportunities": {"since_days": data.since_days,
                          **opportunities(opp_cases, data.gate, notified=data.opp_notified,
                                          without_match=data.opp_without_match),
                          "by_status": by_status,
                          "gate": {"enabled": data.gate.get("enabled", False), "min_pct": data.gate["min_pct"],
                                   "min_n": data.gate["min_n"]}},
    }


# ---------------------------------------------------------------------------
# Rendering (Spanish)
# ---------------------------------------------------------------------------

def _pct(x: float | None, digits: int = 1) -> str:
    return "—" if x is None else f"{100 * x:.{digits}f} %".replace(".", ",")


def _pts(x: float | None, digits: int = 2) -> str:
    return "—" if x is None else f"{x:+.{digits}f}".replace(".", ",")


def _dec(x: float | None, digits: int = 1) -> str:
    return "—" if x is None else f"{x:.{digits}f}".replace(".", ",")


def _usd(x: float | None) -> str:
    return "—" if x is None else f"USD {int(round(x)):,}".replace(",", ".")


def _gap(x: float | None) -> str:
    return "—" if x is None else f"{x:+.1f} %".replace(".", ",")


def render(a: Mapping[str, Any]) -> str:
    q, s, p = a["quote"], a["sample"], a["parity"]
    lines: list[str] = []
    if not p["n"]:
        lines += ["**Sin muestra: no hay coincidencias de búsquedas con acceso vigente que medir.**", ""]
    elif not p["ok"]:
        lines += [f"**SIN PARIDAD: el cálculo rearmado coincide con `public.comparables()` en solo {_pct(p['calc']['ref']['all'])} "
                  f"de {p['calc']['n']} avisos (el mínimo es {_pct(PARITY_MIN, 0)}). Sin paridad, lo demás no se puede "
                  "creer: no usar estos números.**", ""]
    lines += ["# Dólar de hoy · informe de medición", "",
              f"Cotización de hoy: blue ${q['rate']:,.0f} ({q['date']}).".replace(",", ".")
              if q["kind"] == "blue" else f"Cotización de hoy: {q['kind']} ${q['rate']:,.0f} ({q['date']}).".replace(",", "."),
              f"Muestra: {s['evaluated']} coincidencias de {s['listings']} avisos (pedidas {s['asked']})"
              + (f", solo {s['model']}" if s["model"] else "")
              + ". Solo lectura: no se escribe ni se reexpresa nada. `diff_pct` positivo = más barato que la mediana.", ""]

    c, dr = p["calc"], p["drift"]
    lines += ["## 1. Paridad", "",
              "### Del cálculo (la que manda)", "",
              "Se rearma la referencia con la base de hoy y el `price_usd` guardado, y se compara con `public.comparables()` "
              f"ejecutada ahora, en la misma transacción, para cada aviso de la muestra ({c['n']} avisos). Tiene que dar cerca de 100 %; "
              f"debajo de {_pct(PARITY_MIN, 0)} el informe no vale.", "",
              "| campo | coincide |", "|---|---|"]
    for key, label in (("median", "mediana"), ("n", "n"), ("level_used", "level_used"), ("diff_pct", "diff_pct"),
                       ("all", "los cuatro")):
        lines.append(f"| {label} | {_pct(c['ref'][key])} |")
    if p["examples"]:
        lines += ["", "Diferencias (hasta 5), `comparables()` contra lo rearmado:", ""]
        for e in p["examples"]:
            lines.append(f"- coincidencia {e['match_id']} (aviso {e['listing_id']}): SQL {e['sql']} · rearmado {e['rebuilt']}")
    lines += ["", "### Deriva (informativa, sin umbral)", "",
              "`public.comparables()` de ahora contra el `price_ref` guardado: cuánto se movió el conjunto de parecidos desde el último puntaje "
              f"(mediana de {_dec(dr['median_hours'], 1)} horas). No invalida el informe.", "",
              "| campo | coincide |", "|---|---|"]
    for key, label in (("median", "mediana"), ("n", "n"), ("level_used", "level_used"), ("diff_pct", "diff_pct"),
                       ("all", "los cuatro")):
        lines.append(f"| {label} | {_pct(dr['ref'][key])} |")
    lines += ["", f"Nivel recalculado con el puntaje del worker y la referencia guardada contra `matches.level` ({p['level_n']} puntuadas): "
                 f"{_pct(p['level_with_stored_ref'])} (fidelidad del puntaje).",
              "El instante del puntaje es `matches.updated_at`; los niveles de la sección 2 comparan dos recálculos con el mismo instante.", ""]

    ch, d = a["change"], a["change"]["diff"]["all"]
    lines += ["## 2. Con el dólar de hoy", "", "### Cambio de `diff_pct` (hoy − guardado, en puntos)", ""]
    if d["n"]:
        lines += ["| n | media | mediana | p10 | p90 | mín | máx |", "|---|---|---|---|---|---|---|",
                  f"| {d['n']} | {_pts(d['mean'])} | {_pts(d['median'])} | {_pts(d['p10'])} | {_pts(d['p90'])} | "
                  f"{_pts(d['min'])} | {_pts(d['max'])} |", ""]
        sh = ch["diff"]["share_abs_ge"]
        lines.append(f"Cambian 1 punto o más: {_pct(sh['1'])}; 3 o más: {_pct(sh['3'])}; 5 o más: {_pct(sh['5'])}.")
        for cur, sm in ch["diff"]["by_currency"].items():
            if sm["n"]:
                lines.append(f"- Publicados en {cur}: {sm['n']} · media {_pts(sm['mean'])} · mediana {_pts(sm['median'])} puntos.")
        mr = ch["diff"]["median_ratio_pct"]
        if mr["n"]:
            lines.append(f"- Mediana guardada sobre mediana de hoy: {_gap(mr['median'])} (media {_gap(mr['mean'])}).")
    else:
        lines.append("Sin datos.")
    lines += ["", "### Cambio de nivel", ""]
    lv = ch["levels"]
    lines.append(f"{lv['changed']} de {lv['n']} coincidencias cambian de nivel: {lv['up']} suben, {lv['down']} bajan, "
                 f"{lv['to_excluded']} pasan a excluidas (guarda del 65 %), {lv['from_excluded']} dejan de estarlo.")
    if lv["moves"]:
        lines += ["", "| de | a | coincidencias |", "|---|---|---|"]
        for key, n in sorted(lv["moves"].items(), key=lambda kv: -kv[1]):
            before, after = key.split(">")
            lines.append(f"| {before} | {after} | {n} |")
    g = ch["gate"]
    lines += ["", "### Umbral de oportunidad", "",
              f"`app_config.opportunity_gate`: {g['min_pct']} % de descuento sobre al menos {g['min_n']} parecidos "
              f"(hoy {'prendido' if g['enabled'] else 'apagado'}; acá se aplica igual para medir). "
              f"Lo cumplen {g['frozen']} de {g['n']} con el dólar guardado y {g['today']} con el de hoy: "
              f"{g['lose']} lo dejan de cumplir, {g['gain']} lo empiezan a cumplir.", ""]

    lines += ["## 3. Por modelo", "",
              f"Los {TOP_MODELS} con más avisos activos vistos en 30 días. «Avisos» usa todos los avisos del modelo; "
              "«referencias» usa la mediana de las referencias de la muestra.", "",
              "| modelo | avisos | en pesos | mediana guardada | mediana hoy | dif. | referencias (n) | ref. guardada | ref. hoy | dif. |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for m in a["models"]:
        lines.append(f"| {m['model']} | {m['listings']} | {_pct(m['ars_share'], 0)} | {_usd(m['median_stored'])} | "
                     f"{_usd(m['median_today'])} | {_gap(m['gap_pct'])} | {m['refs_n']} | {_usd(m['ref_stored'])} | "
                     f"{_usd(m['ref_today'])} | {_gap(m['ref_gap_pct'])} |")
    if not a["models"]:
        lines.append("| sin datos | | | | | | | | | |")

    o = a["opportunities"]
    lines += ["", f"## 4. Oportunidades avisadas en los últimos {o['since_days']} días", "",
              "Se juzgan de nuevo con los parecidos de hoy, no con los de aquel día: el nivel y el umbral son los de ahora, "
              "así que mide lo que cambia el dólar, no lo que pasó entonces.", "",
              f"Avisadas (tipo oportunidad), enviadas solas: {o['by_status']['sent']['notified']}, "
              f"enviadas en un resumen: {o['by_status']['digest']['notified']}, total: {o['notified']} "
              f"(sin las `skipped` ni `failed`); sin coincidencia que recalcular: {o['without_match']}; "
              f"recalculadas: {o['evaluable']}.", "",
              f"Hoy el umbral de oportunidad está {'prendido' if o['gate']['enabled'] else 'apagado'}: una oportunidad es nivel `high`"
              f"{' y además cumple el umbral' if o['gate']['enabled'] else ' a secas'}; la segunda fila de la tabla mide qué pasaría con el umbral "
              f"({o['gate']['min_pct']} % sobre {o['gate']['min_n']}).", "",
              "| avisadas | | dólar guardado, parecidos de hoy | dólar de hoy |", "|---|---|---|---|"]
    for key, label in (("sent", "solas"), ("digest", "en un resumen"), (None, "total")):
        g = o if key is None else o["by_status"][key]
        lines.append(f"| {label} ({g['evaluable']} recalculadas) | siguen en nivel `high` (lo que hoy se avisa) | "
                     f"{g['high_frozen']} | {g['high_today']} |")
        lines.append(f"| | `high` y además cumplen el umbral | {g['gated_frozen']} | {g['gated_today']} |")
    lines += ["", f"De las {o['evaluable']} recalculadas, {o['not_high_frozen']} ya no son `high` ni siquiera con el dólar guardado: "
                  "eso es deriva de los parecidos (hoy son otros que el día del aviso), no efecto del dólar.", ""]
    return "\n".join(lines)


def to_json(a: Mapping[str, Any]) -> str:
    return json.dumps(a, ensure_ascii=False, indent=2, default=str)


async def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m tools.fx_report", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--sample", type=int, default=DEFAULT_SAMPLE, help="coincidencias a medir (al azar, con --seed)")
    p.add_argument("--model", help='solo este modelo, por ejemplo "Toyota Corolla"')
    p.add_argument("--since-days", type=int, default=DEFAULT_SINCE_DAYS, help="días hacia atrás de las oportunidades avisadas")
    p.add_argument("--seed", default="1", help="semilla de la muestra")
    p.add_argument("--json", action="store_true", help="salida en JSON")
    p.add_argument("--out", type=Path, help="escribir el informe en este archivo")
    args = p.parse_args(argv)
    if args.sample < 1 or args.since_days < 1:
        p.error("--sample y --since-days tienen que ser 1 o más")
    await db.open_pool()
    try:
        data = await read(sample=args.sample, model=args.model, since_days=args.since_days, seed=args.seed)
    finally:
        await db.close_pool()
    if data is None:
        print("No hay ninguna cotización guardada en fx_rates: no hay dólar de hoy contra el que medir.")
        return 1
    result = analyze(data)
    text = to_json(result) if args.json else render(result)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(run(main()))
