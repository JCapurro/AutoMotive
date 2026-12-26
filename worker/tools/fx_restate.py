"""
The two safety tools of the dólar-de-hoy reconversion (pipeline/fx_restate.py, docs/DOLAR_DE_HOY.md).

    python -m tools.fx_restate --dry-run              how many listings a reconversion would change now
    python -m tools.fx_restate --restore --dry-run    how many a restore would change
    python -m tools.fx_restate --restore              put every listing in pesos back at the price_usd of its
                                                      last price snapshot (listing_snapshots)

Options: --window-days N (default app_config.fx_restate.window_days, 45): the active listings and the ones seen in
the last N days.

--dry-run only reads: one READ ONLY transaction, today's blue as stored in fx_rates (no network), nothing written.
--restore writes, in batches of ids, and refuses while app_config.fx_restate.enabled is true (the loop would convert
them again): switch it off first. It forgets the last applied rate, so switching it on again reconverts. The source is the
last snapshot with change_kind 'new', 'price' or 'restate' whose price and currency are the listing's: the price_usd of the day
its price was seen. A listing with none is left as it is, and counted.
"""
from __future__ import annotations

import argparse
import sys
from typing import Any

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import db
from aio import run
from db.repos import fx
from intelligence.config import fx_restate as parse_config
from pipeline import fx_restate as job

# Where a listing goes back to: its last snapshot of a price change (change_kind 'new', 'price' or 'restate') whose price and
# currency are the listing's own. That is the price_usd of the day its price was seen, the behavior before the
# reconversion. Snapshots of photos or description also copy the listing's price_usd (so after the reconversion
# they carry the converted one) and are not a source.
SNAPSHOTS = ("WITH snap AS (SELECT DISTINCT ON (s.listing_id) s.listing_id, s.price_usd "
             "  FROM listing_snapshots s JOIN listings x ON x.id = s.listing_id "
             " WHERE s.listing_id = ANY(%(ids)s) AND s.change_kind IN ('new', 'price', 'restate') "
             "   AND s.price_usd IS NOT NULL AND s.price = x.price AND s.currency = x.currency "
             " ORDER BY s.listing_id, s.observed_at DESC, s.id DESC) ")
COUNT = (SNAPSHOTS + "SELECT count(*) FILTER (WHERE snap.listing_id IS NULL) AS no_source, "
         "       count(*) FILTER (WHERE snap.listing_id IS NOT NULL AND l.price_usd IS DISTINCT FROM snap.price_usd) AS changes "
         "  FROM listings l LEFT JOIN snap ON snap.listing_id = l.id WHERE l.id = ANY(%(ids)s) AND l.currency = 'ARS'")
UPDATE = (SNAPSHOTS + "UPDATE listings l SET price_usd = snap.price_usd FROM snap "
          " WHERE snap.listing_id = l.id AND l.id = ANY(%(ids)s) AND l.currency = 'ARS' "
          "   AND l.price_usd IS DISTINCT FROM snap.price_usd")


async def restore(cx, ids: list[int], *, dry_run: bool) -> tuple[int, int]:
    """(listings of the batch put back, or that would be, at their last price snapshot's price_usd; listings with
    no such snapshot to go back to)."""
    row = await (await cx.execute(COUNT, {"ids": ids})).fetchone()
    if dry_run:
        return row["changes"], row["no_source"]
    cur = await cx.execute(UPDATE, {"ids": ids})
    return cur.rowcount, row["no_source"]


async def restore_all(window_days: int, *, dry_run: bool, batch: int = job.BATCH) -> tuple[int, int, int]:
    """(listings in scope, listings restored or that would be, listings without a snapshot to restore from)."""
    async with db.connection() as cx:
        if dry_run:
            await cx.execute("SET TRANSACTION READ ONLY")
        ids = await job.scope_ids(cx, window_days)
    total = missing = 0
    for start in range(0, len(ids), batch):
        async with db.connection() as cx:
            if dry_run:
                await cx.execute("SET TRANSACTION READ ONLY")
            else:
                await cx.execute(f"SET LOCAL lock_timeout = '{job.LOCK_TIMEOUT}'")
            n, no_source = await restore(cx, ids[start:start + batch], dry_run=dry_run)
            total, missing = total + n, missing + no_source
    return len(ids), total, missing


async def dry_run_restate(window_days: int) -> dict[str, Any]:
    async with db.connection() as cx:
        await cx.execute("SET TRANSACTION READ ONLY")
        await cx.execute("SET LOCAL statement_timeout = '120s'")
        rate = await fx.today_blue(cx)
        last = await fx.last_applied(cx)
        in_scope, changes = await job.count_changes(cx, rate, window_days) if rate else (0, 0)
    return {"rate": rate, "last_applied": last, "in_scope": in_scope, "would_change": changes}


def render_restate(r: dict[str, Any], window_days: int) -> str:
    if r["rate"] is None:
        return "No hay blue de hoy en fx_rates: no hay contra qué reconvertir."
    last = r["last_applied"]
    return (f"Blue de hoy: ${r['rate']:,.2f}. Última cotización aplicada: "
            + (f"${last['rate']:,.2f} ({last['applied_at']:%Y-%m-%d %H:%M} UTC)." if last else "ninguna.")
            + f"\nAvisos en pesos activos o vistos en los últimos {window_days} días: {r['in_scope']}."
            + f"\nUna reconversión ahora cambiaría el price_usd de {r['would_change']}. No se escribió nada.")


async def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m tools.fx_restate", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dry-run", action="store_true", help="solo cuenta, no escribe")
    p.add_argument("--restore", action="store_true", help="vuelve cada aviso al price_usd de su último snapshot")
    p.add_argument("--window-days", type=int, help="avisos vistos en los últimos N días (por defecto, la config)")
    args = p.parse_args(argv)
    if not (args.dry_run or args.restore):
        p.error("pasá --dry-run (cuenta lo que cambiaría una reconversión) o --restore (con o sin --dry-run)")
    if args.window_days is not None and args.window_days < 1:
        p.error("--window-days tiene que ser 1 o más")
    await db.open_pool()
    try:
        cfg = parse_config(await db.get_config("fx_restate"))
        days = args.window_days or cfg["window_days"]
        if args.restore:
            if not args.dry_run and cfg["enabled"]:
                print("app_config.fx_restate.enabled está en true: el bucle volvería a reconvertir. Apagalo primero.")
                return 1
            in_scope, n, missing = await restore_all(days, dry_run=args.dry_run)
            nothing = f"{missing} no tienen un snapshot de precio (new o price) de donde restaurarse y quedan como están."
            if args.dry_run:
                print(f"Avisos en pesos activos o vistos en los últimos {days} días: {in_scope}. "
                      f"Una restauración cambiaría el price_usd de {n}; {nothing} No se escribió nada.")
            else:
                async with db.connection() as cx:
                    await fx.clear_applied(cx)
                print(f"Restaurados {n} de {in_scope} avisos al price_usd de su último snapshot de precio; {nothing} "
                      "Se olvidó la última cotización aplicada.")
            return 0
        print(render_restate(await dry_run_restate(days), days))
        return 0
    finally:
        await db.close_pool()


if __name__ == "__main__":
    sys.exit(run(main()))
