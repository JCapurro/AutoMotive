"""Dólar de hoy: the quote kept current through the day and price_usd of the listings in pesos converted with it
(docs/DOLAR_DE_HOY.md).

Off unless app_config.fx_restate.enabled is true. Each pass (every refresh_minutes, beside color_vision's loop):

  1. asks dolarapi.com for the blue and, if it moved, updates today's fx_rates row (db.repos.fx.refresh_today):
     the ingestion reads that row, so new listings come out at the latest value. The API failing leaves the row;
  2. when today's rate moved at least min_change_pct from the last one applied (fx_restate_state) and at least
     min_hours went by since then, or moved urgent_change_pct without waiting (a reconversion rewrites almost every
     listing in pesos, ~200 MB of rows and as much WAL, and the matches are re-scored once a day: more often only
     costs disk), one UPDATE per batch of ids sets price_usd = round(price / rate, 2) for the listings in pesos that
     are active or were seen in the last window_days (comparables() reads 30 days, ended ones included), only
     where the value changes.

It is a plain UPDATE: no snapshot, no event, no notification, and no re-score (the 04:00 one reads the new values;
the matches of new listings already do). The price in pesos does not change, so price_drop_pct, which compares in
the listing's own currency, sees nothing; the ingestion keeps the stored price_usd while the price in pesos is the
same (pipeline/ingest.merge), so it keeps the converted one.
Rollback: switch it off and `python -m tools.fx_restate --restore`.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Callable

import db
from db.repos import fx
from intelligence.config import fx_restate as parse_config
from normalization.fx import FxQuote, fresh_blue_quote

log = logging.getLogger("fx_restate")

BATCH = 2000
LOCK_TIMEOUT = "5s"

# Same as pipeline/ingest._to_usd: round(price / rate, 2). Postgres rounds the numeric half away from zero, Python
# the float to the closest; they only differ for a quotient within 1e-15 of a tie.
NEW_VALUE = "round((l.price::float8 / %(rate)s::float8)::numeric, 2)"
SCOPE = ("l.currency = 'ARS' AND l.price > 0 "
         "AND (l.status = 'active' OR l.last_seen_at >= now() - make_interval(days => %(days)s))")
CHANGES = "l.price_usd IS DISTINCT FROM " + NEW_VALUE


async def scope_ids(cx, window_days: int) -> list[int]:
    rows = await (await cx.execute(
        f"SELECT l.id FROM listings l WHERE {SCOPE} ORDER BY l.id", {"days": window_days})).fetchall()
    return [r["id"] for r in rows]


async def count_changes(cx, rate: float, window_days: int) -> tuple[int, int]:
    """(listings in scope, listings whose price_usd a reconversion at `rate` would change). Reads only."""
    row = await (await cx.execute(
        f"SELECT count(*) AS scope, count(*) FILTER (WHERE {CHANGES}) AS changes FROM listings l WHERE {SCOPE}",
        {"rate": rate, "days": window_days})).fetchone()
    return row["scope"], row["changes"]


async def restate(rate: float, window_days: int, *, batch: int = BATCH) -> int:
    """price_usd of the listings in pesos converted at `rate`; the rows updated. One transaction per batch of ids,
    each with a lock timeout, so the ingestion is never held up for long (a timeout ends the pass: it runs again)."""
    async with db.connection() as cx:
        ids = await scope_ids(cx, window_days)
    total = 0
    for start in range(0, len(ids), batch):
        async with db.connection() as cx:
            await cx.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
            cur = await cx.execute(
                f"UPDATE listings l SET price_usd = {NEW_VALUE} WHERE l.id = ANY(%(ids)s) AND {SCOPE} AND {CHANGES}",
                {"ids": ids[start:start + batch], "rate": rate, "days": window_days})
            total += cur.rowcount
    return total


def moved(rate: float, last: float | None, min_change_pct: float) -> bool:
    """Whether `rate` is at least min_change_pct away from the last applied one (always, when none was)."""
    if last is None or last <= 0:
        return True
    return abs(rate / last - 1) * 100 >= min_change_pct


def due(rate: float, last: dict[str, Any] | None, cfg: dict[str, Any], now: datetime | None = None) -> bool:
    """Whether to reconvert now: the first time; or the rate moved urgent_change_pct; or it moved min_change_pct and
    min_hours went by since the last application."""
    if last is None or not last.get("rate") or last["rate"] <= 0:
        return True
    if moved(rate, last["rate"], cfg["urgent_change_pct"]):
        return True
    applied = last.get("applied_at")
    hours = ((now or datetime.now(timezone.utc)) - applied).total_seconds() / 3600 if applied else float("inf")
    return moved(rate, last["rate"], cfg["min_change_pct"]) and hours >= cfg["min_hours"]


async def run_pass(fetch: Callable[[], FxQuote | None] = fresh_blue_quote) -> dict[str, Any]:
    """One pass: what it did, as data. The caller logs what it raises."""
    cfg = parse_config(await db.get_config("fx_restate"))
    if not cfg["enabled"]:
        return {"enabled": False}
    out: dict[str, Any] = {"enabled": True, "refreshed": False, "restated": None}
    quote = await asyncio.to_thread(fetch)
    async with db.connection() as cx:
        if quote is not None:
            out["refreshed"] = await fx.refresh_today(cx, quote)
        rate = await fx.today_blue(cx)
        last = await fx.last_applied(cx)
    out["rate"] = rate
    if rate is None or not due(rate, last, cfg):
        return out
    rows = await restate(rate, cfg["window_days"])
    async with db.connection() as cx:
        await fx.record_applied(cx, rate, rows)
    out["restated"] = rows
    log.info("fx_restate: blue %.2f, %d listings reconverted (last applied %s)", rate, rows,
             last["rate"] if last else None)
    return out


async def run_loop(stop: asyncio.Event) -> None:
    """run_pass now and every refresh_minutes until stopped (started by scheduler.run_loop). Off in app_config,
    each round is one config read."""
    while not stop.is_set():
        minutes = parse_config(None)["refresh_minutes"]
        try:
            minutes = parse_config(await db.get_config("fx_restate"))["refresh_minutes"]
            await run_pass()
        except Exception:
            log.exception("fx restate pass failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=minutes * 60)
        except asyncio.TimeoutError:
            pass
