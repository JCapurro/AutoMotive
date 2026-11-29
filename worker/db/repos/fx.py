"""fx_rates: the day's USD/ARS quote (sección 14).

The quote is stored once a day, on first use. With app_config.fx_restate on, pipeline/fx_restate.py also keeps
today's blue row current through the day (refresh_today), so the ingestion, which reads this row, converts new
listings at the latest value, and converts the stored ones again. Every listing snapshot still keeps the rate it
was converted with (price / price_usd), so a conversion can be reproduced. fx_restate_state holds the last rate
the reconversion applied."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone

from psycopg import AsyncConnection

from normalization.fx import FxQuote, usd_ars_quote


# America/Argentina/Buenos_Aires without depending on tzdata (no DST since 2009).
_AR = timezone(timedelta(hours=-3))


def today_ar() -> date:
    return datetime.now(_AR).date()


async def quote_for_today(cx: AsyncConnection) -> FxQuote:
    """The quote stored for today (blue, else oficial), fetching and storing it
    on first use. The hardcoded fallback is used but never stored, so a later
    call the same day can still freeze the real quote."""
    day = today_ar()
    row = await (await cx.execute(
        "SELECT rate, kind, source FROM fx_rates WHERE date = %s "
        "ORDER BY kind = 'blue' DESC LIMIT 1", (day,))).fetchone()
    if row:
        return FxQuote(float(row["rate"]), row["kind"], row["source"])
    quote = await asyncio.to_thread(usd_ars_quote)
    if quote.kind:
        await cx.execute(
            "INSERT INTO fx_rates (date, kind, rate, source) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (date, kind) DO NOTHING",
            (day, quote.kind, quote.rate, quote.source))
    return quote


async def today_blue(cx: AsyncConnection) -> float | None:
    """Today's stored blue rate (Argentina day), or None. No network and never the oficial one."""
    row = await (await cx.execute(
        "SELECT rate FROM fx_rates WHERE date = %s AND kind = 'blue'", (today_ar(),))).fetchone()
    return float(row["rate"]) if row and row["rate"] and float(row["rate"]) > 0 else None


async def refresh_today(cx: AsyncConnection, quote: FxQuote) -> bool:
    """Today's blue row set to `quote` (rate, source, fetched_at): inserted if missing, updated only when the rate
    changed. True when the row was written. Anything but a blue quote is ignored (the day's oficial fallback must
    not replace a blue)."""
    if quote.kind != "blue" or not quote.rate or quote.rate <= 0:
        return False
    row = await (await cx.execute(
        "INSERT INTO fx_rates (date, kind, rate, source) VALUES (%s, 'blue', %s, %s) "
        "ON CONFLICT (date, kind) DO UPDATE SET rate = EXCLUDED.rate, source = EXCLUDED.source, fetched_at = now() "
        " WHERE fx_rates.rate IS DISTINCT FROM EXCLUDED.rate RETURNING rate",
        (today_ar(), quote.rate, quote.source))).fetchone()
    return row is not None


async def last_applied(cx: AsyncConnection) -> dict | None:
    """The last rate the reconversion applied, {rate, applied_at, rows_updated}, or None (never, or no table yet)."""
    ok = await (await cx.execute("SELECT to_regclass('public.fx_restate_state') IS NOT NULL AS ok")).fetchone()
    if not ok["ok"]:
        return None
    row = await (await cx.execute("SELECT rate, applied_at, rows_updated FROM fx_restate_state WHERE id = 1")).fetchone()
    return ({"rate": float(row["rate"]), "applied_at": row["applied_at"], "rows_updated": row["rows_updated"]}
            if row else None)


async def record_applied(cx: AsyncConnection, rate: float, rows: int) -> None:
    await cx.execute(
        "INSERT INTO fx_restate_state (id, rate, applied_at, rows_updated) VALUES (1, %s, now(), %s) "
        "ON CONFLICT (id) DO UPDATE SET rate = EXCLUDED.rate, applied_at = now(), rows_updated = EXCLUDED.rows_updated",
        (rate, rows))


async def clear_applied(cx: AsyncConnection) -> None:
    await cx.execute("DELETE FROM fx_restate_state WHERE id = 1")


async def latest_stored(cx: AsyncConnection) -> dict | None:
    """PAR-01: the latest stored quote, {rate, kind, date}: the most recent
    blue row, else the most recent oficial one (never "date desc, blue
    first", which lets today's oficial beat yesterday's blue). No network and
    never the hardcoded fallback; the age limit (cost_estimator.fx.max_age_days)
    is cost_estimator.build_input's."""
    for kind in ("blue", "oficial"):
        row = await (await cx.execute(
            "SELECT rate, kind, date FROM fx_rates WHERE kind = %s ORDER BY date DESC LIMIT 1", (kind,))).fetchone()
        if row and row["rate"] and float(row["rate"]) > 0:
            return {"rate": float(row["rate"]), "kind": row["kind"], "date": row["date"].isoformat()}
    return None

