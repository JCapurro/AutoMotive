"""Dólar de hoy, the reconversion (pipeline/fx_restate.py, tools/fx_restate.py, db/repos/fx.py). Offline: the
database is mocked; what the SQL does is checked by reading it and by the compatibility tests of the ingestion."""
from __future__ import annotations

import io
import random
import unittest
from contextlib import asynccontextmanager, redirect_stdout
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from unittest.mock import AsyncMock, MagicMock, patch

from collectors.base import Listing
from db.repos import fx
from intelligence.config import DEFAULT_FX_RESTATE, fx_restate
from normalization.fx import FxQuote
from normalization.listing import normalize_listing
from pipeline import fx_restate as job
from pipeline.ingest import _to_usd, merge, price_drop_pct, published_view
from tools import fx_restate as tool

BLUE = FxQuote(1_700.0, "blue", "dolarapi")


class ConfigTests(unittest.TestCase):
    def test_default_is_off(self):
        self.assertEqual(fx_restate(None), DEFAULT_FX_RESTATE)
        self.assertEqual(DEFAULT_FX_RESTATE, {"enabled": False, "refresh_minutes": 60, "min_change_pct": 0.5,
                                              "min_hours": 20, "urgent_change_pct": 2, "window_days": 45})

    def test_only_a_real_true_turns_it_on(self):
        for raw in ("true", 1, "yes", {"enabled": "true"}, {"enabled": 1}, {}, []):
            self.assertFalse(fx_restate(raw)["enabled"], raw)
        self.assertTrue(fx_restate({"enabled": True})["enabled"])

    def test_bad_numbers_take_their_default(self):
        out = fx_restate({"enabled": True, "refresh_minutes": 0, "min_change_pct": 80, "window_days": 2.5})
        self.assertEqual((out["refresh_minutes"], out["min_change_pct"], out["window_days"]), (60, 0.5, 45))
        out = fx_restate({"enabled": True, "refresh_minutes": 5, "min_change_pct": 0, "window_days": 30})
        self.assertEqual((out["refresh_minutes"], out["min_change_pct"], out["window_days"]), (5, 0, 30))
        out = fx_restate({"enabled": True, "min_hours": -1, "urgent_change_pct": 51})
        self.assertEqual((out["min_hours"], out["urgent_change_pct"]), (20, 2))
        out = fx_restate({"enabled": True, "min_hours": 0, "urgent_change_pct": 5.5})
        self.assertEqual((out["min_hours"], out["urgent_change_pct"]), (0, 5.5))


class MovedTests(unittest.TestCase):
    def test_threshold(self):
        self.assertTrue(job.moved(1_700.0, None, 0.5))
        self.assertFalse(job.moved(1_700.0, 1_695.0, 0.5))          # 0,29 %
        self.assertTrue(job.moved(1_700.0, 1_690.0, 0.5))           # 0,59 %
        self.assertTrue(job.moved(1_650.0, 1_700.0, 0.5))           # down too
        self.assertTrue(job.moved(1_700.0, 1_700.0, 0))             # min_change_pct 0: always

    def test_due_waits_min_hours_unless_the_move_is_urgent(self):
        cfg = fx_restate({"enabled": True})
        now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)

        def last(rate, hours_ago):
            return {"rate": rate, "applied_at": now - timedelta(hours=hours_ago)}

        self.assertTrue(job.due(1_700.0, None, cfg, now))                       # the first time
        self.assertFalse(job.due(1_700.0, last(1_695.0, 48), cfg, now))        # 0,29 %: under min_change_pct
        self.assertFalse(job.due(1_700.0, last(1_690.0, 5), cfg, now))         # 0,59 % but only 5 h ago
        self.assertTrue(job.due(1_700.0, last(1_690.0, 20), cfg, now))         # 0,59 % and 20 h
        self.assertFalse(job.due(1_700.0, last(1_690.0, 19.9), cfg, now))
        self.assertTrue(job.due(1_700.0, last(1_660.0, 1), cfg, now))          # 2,4 %: urgent, no waiting
        self.assertFalse(job.due(1_700.0, last(1_670.0, 1), cfg, now))         # 1,8 %: not urgent, 1 h
        self.assertTrue(job.due(1_650.0, last(1_700.0, 1), cfg, now))          # down too
        self.assertTrue(job.due(1_700.0, {"rate": 1_690.0, "applied_at": None}, cfg, now))   # unknown age: waited

    def test_rounding_is_the_ingestions(self):
        """SQL round(numeric, 2) over the float quotient against Python's round(price / rate, 2)."""
        rng = random.Random(7)
        diffs = 0
        for _ in range(20_000):
            price, rate = float(rng.randrange(1_000_000, 80_000_000, 50_000)), rng.uniform(1_000, 2_000)
            sql = Decimal(repr(price / rate)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            diffs += float(sql) != _to_usd(price, "ARS", rate)
        self.assertLessEqual(diffs, 1)
        self.assertIn("round((l.price::float8 / %(rate)s::float8)::numeric, 2)", job.NEW_VALUE)


def cx_returning(*rows):
    cx = MagicMock()
    cursor = MagicMock()
    cursor.fetchone = AsyncMock(side_effect=list(rows))
    cx.execute = AsyncMock(return_value=cursor)
    return cx


class FxRepoTests(unittest.IsolatedAsyncioTestCase):
    async def test_refresh_today_writes_only_a_blue(self):
        cx = cx_returning({"rate": 1_700})
        self.assertTrue(await fx.refresh_today(cx, BLUE))
        sql, params = cx.execute.await_args.args
        self.assertIn("ON CONFLICT (date, kind) DO UPDATE", sql)
        self.assertIn("IS DISTINCT FROM", sql)          # no write when the rate is the same
        self.assertEqual(params[1:], (1_700.0, "dolarapi"))
        for quote in (FxQuote(1_500.0, "oficial", "dolarapi"), FxQuote(1_100.0, None, None), FxQuote(0, "blue", "x")):
            cx = cx_returning({"rate": 1})
            self.assertFalse(await fx.refresh_today(cx, quote))
            cx.execute.assert_not_awaited()

    async def test_refresh_today_false_when_unchanged(self):
        self.assertFalse(await fx.refresh_today(cx_returning(None), BLUE))

    async def test_last_applied(self):
        self.assertIsNone(await fx.last_applied(cx_returning({"ok": False})))
        self.assertIsNone(await fx.last_applied(cx_returning({"ok": True}, None)))
        got = await fx.last_applied(cx_returning({"ok": True}, {"rate": 1_700, "applied_at": "t", "rows_updated": 5}))
        self.assertEqual((got["rate"], got["rows_updated"]), (1_700.0, 5))

    async def test_today_blue_never_the_oficial(self):
        cx = cx_returning({"rate": 1_700})
        self.assertEqual(await fx.today_blue(cx), 1_700.0)
        self.assertIn("kind = 'blue'", cx.execute.await_args.args[0])
        self.assertIsNone(await fx.today_blue(cx_returning(None)))


class FreshQuoteTests(unittest.TestCase):
    def test_only_a_blue_counts(self):
        from normalization import fx as nfx
        with patch.object(nfx, "_fetch_quote", return_value=BLUE):
            self.assertEqual(nfx.fresh_blue_quote(), BLUE)
        with patch.object(nfx, "_fetch_quote", return_value=FxQuote(1_500.0, "oficial", "dolarapi")):
            self.assertIsNone(nfx.fresh_blue_quote())
        with patch.object(nfx, "_fetch_quote", return_value=None):
            self.assertIsNone(nfx.fresh_blue_quote())


@asynccontextmanager
async def fake_connection():
    cx = MagicMock()
    cx.execute = AsyncMock()
    yield cx


class RunPassTests(unittest.IsolatedAsyncioTestCase):
    def patches(self, *, config, rate=1_700.0, last=None, refreshed=True, rows=7):
        return (patch.object(job.db, "get_config", AsyncMock(return_value=config)),
                patch.object(job.db, "connection", fake_connection),
                patch.object(job.fx, "refresh_today", AsyncMock(return_value=refreshed)),
                patch.object(job.fx, "today_blue", AsyncMock(return_value=rate)),
                patch.object(job.fx, "last_applied", AsyncMock(return_value=last)),
                patch.object(job.fx, "record_applied", AsyncMock()),
                patch.object(job, "restate", AsyncMock(return_value=rows)))

    async def run_pass(self, fetch=lambda: BLUE, **kw):
        ps = self.patches(**kw)
        for p in ps:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in ps])
        return await job.run_pass(fetch), ps

    async def test_off_does_nothing(self):
        out, _ = await self.run_pass(config={"enabled": False})
        self.assertEqual(out, {"enabled": False})
        job.restate.assert_not_awaited()
        job.fx.refresh_today.assert_not_awaited()

    async def test_missing_config_is_off(self):
        out, _ = await self.run_pass(config=None)
        self.assertEqual(out, {"enabled": False})

    async def test_first_pass_reconverts_and_records(self):
        out, _ = await self.run_pass(config={"enabled": True})
        self.assertEqual((out["refreshed"], out["restated"], out["rate"]), (True, 7, 1_700.0))
        job.restate.assert_awaited_once_with(1_700.0, 45)
        job.fx.record_applied.assert_awaited_once()
        self.assertEqual(job.fx.record_applied.await_args.args[1:], (1_700.0, 7))

    async def test_small_move_does_not_reconvert(self):
        out, _ = await self.run_pass(config={"enabled": True}, last={"rate": 1_695.0})
        self.assertIsNone(out["restated"])
        job.restate.assert_not_awaited()
        job.fx.record_applied.assert_not_awaited()

    async def test_a_recent_application_waits_unless_the_move_is_urgent(self):
        recent = datetime.now(timezone.utc) - timedelta(hours=3)
        out, _ = await self.run_pass(config={"enabled": True}, last={"rate": 1_690.0, "applied_at": recent})
        self.assertIsNone(out["restated"])                                      # 0,59 % three hours after
        out, _ = await self.run_pass(config={"enabled": True}, last={"rate": 1_650.0, "applied_at": recent})
        self.assertEqual(out["restated"], 7)                                    # 3 %: urgent

    async def test_move_reconverts_with_the_configured_window(self):
        out, _ = await self.run_pass(config={"enabled": True, "window_days": 30, "min_change_pct": 1},
                                     last={"rate": 1_650.0})
        self.assertEqual(out["restated"], 7)
        job.restate.assert_awaited_once_with(1_700.0, 30)

    async def test_api_failure_keeps_the_stored_rate(self):
        out, _ = await self.run_pass(fetch=lambda: None, config={"enabled": True}, last={"rate": 1_500.0})
        self.assertFalse(out["refreshed"])
        job.fx.refresh_today.assert_not_awaited()
        self.assertEqual(out["restated"], 7)                  # reconverts at the row that was there

    async def test_no_blue_today_does_nothing(self):
        out, _ = await self.run_pass(config={"enabled": True}, rate=None)
        self.assertIsNone(out["restated"])
        job.restate.assert_not_awaited()


class RestateBatchesTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_update_per_batch_of_ids(self):
        cxs = []

        @asynccontextmanager
        async def connection():
            cx = MagicMock()
            cx.execute = AsyncMock(return_value=MagicMock(rowcount=3))
            cxs.append(cx)
            yield cx

        with patch.object(job.db, "connection", connection), \
                patch.object(job, "scope_ids", AsyncMock(return_value=list(range(1, 11)))):
            total = await job.restate(1_700.0, 45, batch=4)
        self.assertEqual(total, 9)                              # 3 batches of ids: 4, 4, 2
        updates = [c for cx in cxs[1:] for c in cx.execute.await_args_list if c.args[0].startswith("UPDATE")]
        self.assertEqual([len(c.args[1]["ids"]) for c in updates], [4, 4, 2])
        for cx in cxs[1:]:
            self.assertIn("lock_timeout", cx.execute.await_args_list[0].args[0])

    def test_the_update_only_touches_what_changes_and_nothing_else(self):
        self.assertIn("IS DISTINCT FROM", job.CHANGES)
        self.assertIn("l.currency = 'ARS' AND l.price > 0", job.SCOPE)
        # The active ones always (they are still shown and scored), the rest while they are in comparables().
        self.assertIn("(l.status = 'active' OR l.last_seen_at >= now() - make_interval(days => %(days)s))", job.SCOPE)
        # price_usd only: no last_seen_at, no snapshot, no notification, no re-score.
        import inspect
        source = inspect.getsource(job.restate)
        self.assertIn("SET price_usd =", source)
        self.assertNotIn("insert_snapshot", inspect.getsource(job))
        self.assertNotIn("INSERT", inspect.getsource(job.restate).upper().replace("RESTATE", ""))


# --- compatibility with the ingestion -------------------------------------------------------------------------

def stored_ars(price=17_000_000.0, usd=11_000.0, **kw) -> dict:
    row = {"id": 1, "source": "mercadolibre", "external_id": "MLA1", "url": "https://example.test/MLA1",
           "title": "Volkswagen Gol Trend", "description": None, "make": "Volkswagen", "model": "Gol", "trim": None,
           "year": 2018, "price": price, "currency": "ARS", "price_usd": usd, "mileage_km": 50_000,
           "transmission": None, "fuel": None, "body_type": None, "color": None, "location_text": None, "lat": None,
           "lon": None, "seller_name": None, "seller_type": None, "images": [], "attributes": {},
           "published_at": None, "price_partial": False, "price_partial_reason": None,
           "normalization_confidence": 0.9, "enriched_at": None, "probable_repost_of": None}
    row.update(kw)
    return row


def incoming(price: float, rate: float) -> dict:
    return normalize_listing(Listing("mercadolibre", "MLA1", "Volkswagen Gol Trend", "https://example.test/MLA1",
                                     precio=price, moneda="ARS", anio=2018, km=50_000), catalog=[],
                             fx=FxQuote(rate, "blue", "dolarapi"))


class IngestionCompatibilityTests(unittest.TestCase):
    def test_same_price_in_pesos_keeps_the_reconverted_price_usd(self):
        old = stored_ars(usd=_to_usd(17_000_000.0, "ARS", 1_700.0))        # reconverted: 10.000
        values, changes = merge(old, incoming(17_000_000.0, 1_550.0), detail=False)   # a stale quote comes in
        self.assertEqual(values["price_usd"], 10_000.0)
        self.assertNotIn("price", changes)

    def test_reconversion_alone_is_no_price_change_and_no_drop(self):
        before = stored_ars(usd=_to_usd(17_000_000.0, "ARS", 1_550.0))     # frozen at 1.550: 10.967,74
        after = {**before, "price_usd": _to_usd(17_000_000.0, "ARS", 1_700.0)}       # reconverted
        self.assertLess(after["price_usd"], before["price_usd"])
        # The price in pesos is what snapshots and drops read, in the listing's own currency.
        self.assertIsNone(price_drop_pct(published_view(before), published_view(after)))
        self.assertIsNone(price_drop_pct(before, after))

    def test_a_real_drop_in_pesos_still_is_one_and_the_new_price_uses_todays_quote(self):
        old = stored_ars(usd=_to_usd(17_000_000.0, "ARS", 1_700.0))
        values, changes = merge(old, incoming(16_000_000.0, 1_700.0), detail=False)
        self.assertIn("price", changes)
        self.assertEqual(values["price_usd"], _to_usd(16_000_000.0, "ARS", 1_700.0))
        self.assertAlmostEqual(price_drop_pct(published_view(old), published_view({**old, **values})), 5.88)

    def test_the_rate_snapshots_derive_is_the_new_one(self):
        from pipeline.ingest import _usd_rate
        row = stored_ars(usd=_to_usd(17_000_000.0, "ARS", 1_700.0))
        self.assertAlmostEqual(_usd_rate(row), 1_700.0, places=1)


# --- the tool ---------------------------------------------------------------------------------------------------

class ToolTests(unittest.IsolatedAsyncioTestCase):
    async def main(self, argv, *, config=None):
        out = io.StringIO()
        with patch.object(tool.db, "open_pool", AsyncMock()), patch.object(tool.db, "close_pool", AsyncMock()), \
                patch.object(tool.db, "get_config", AsyncMock(return_value=config)), \
                patch.object(tool.db, "connection", fake_connection), redirect_stdout(out):
            code = await tool.main(argv)
        return code, out.getvalue()

    async def test_needs_a_flag(self):
        with self.assertRaises(SystemExit):
            await self.main([])

    async def test_dry_run_restate_counts_and_writes_nothing(self):
        with patch.object(tool.fx, "today_blue", AsyncMock(return_value=1_700.0)), \
                patch.object(tool.fx, "last_applied", AsyncMock(return_value=None)), \
                patch.object(tool.job, "count_changes", AsyncMock(return_value=(1000, 890))) as count:
            code, text = await self.main(["--dry-run"])
        self.assertEqual(code, 0)
        self.assertIn("cambiaría el price_usd de 890", text)
        self.assertIn("No se escribió nada", text)
        count.assert_awaited_once_with(unittest.mock.ANY, 1_700.0, 45)

    async def test_dry_run_without_a_blue(self):
        with patch.object(tool.fx, "today_blue", AsyncMock(return_value=None)), \
                patch.object(tool.fx, "last_applied", AsyncMock(return_value=None)):
            code, text = await self.main(["--dry-run", "--window-days", "10"])
        self.assertIn("No hay blue de hoy", text)

    async def test_restore_refuses_while_enabled(self):
        with patch.object(tool, "restore_all", AsyncMock()) as restore:
            code, text = await self.main(["--restore"], config={"enabled": True})
        self.assertEqual(code, 1)
        self.assertIn("Apagalo primero", text)
        restore.assert_not_awaited()

    async def test_restore_dry_run_writes_nothing_even_if_enabled(self):
        with patch.object(tool, "restore_all", AsyncMock(return_value=(100, 80, 5))) as restore, \
                patch.object(tool.fx, "clear_applied", AsyncMock()) as clear:
            code, text = await self.main(["--restore", "--dry-run"], config={"enabled": True})
        self.assertEqual(code, 0)
        self.assertIn("cambiaría el price_usd de 80", text)
        self.assertIn("5 no tienen un snapshot de precio", text)
        restore.assert_awaited_once_with(45, dry_run=True)
        clear.assert_not_awaited()

    async def test_restore_forgets_the_last_applied_rate(self):
        with patch.object(tool, "restore_all", AsyncMock(return_value=(100, 80, 5))) as restore, \
                patch.object(tool.fx, "clear_applied", AsyncMock()) as clear:
            code, text = await self.main(["--restore", "--window-days", "20"], config={"enabled": False})
        self.assertEqual(code, 0)
        restore.assert_awaited_once_with(20, dry_run=False)
        clear.assert_awaited_once()
        self.assertIn("Restaurados 80 de 100", text)
        self.assertIn("5 no tienen un snapshot de precio", text)

    async def test_restore_batches(self):
        calls = []

        @asynccontextmanager
        async def connection():
            cx = MagicMock()
            cursor = MagicMock(rowcount=2)
            cursor.fetchone = AsyncMock(return_value={"changes": 2, "no_source": 1})
            cx.execute = AsyncMock(return_value=cursor)
            calls.append(cx)
            yield cx

        with patch.object(tool.db, "connection", connection), \
                patch.object(tool.job, "scope_ids", AsyncMock(return_value=list(range(1, 8)))):
            scope, total, missing = await tool.restore_all(45, dry_run=False, batch=3)
        self.assertEqual((scope, total, missing), (7, 6, 3))
        updates = [c for cx in calls[1:] for c in cx.execute.await_args_list if "UPDATE listings" in c.args[0]]
        self.assertEqual([len(c.args[1]["ids"]) for c in updates], [3, 3, 1])

    def test_restore_sql_uses_the_last_price_snapshot_of_the_same_price(self):
        self.assertIn("s.change_kind IN ('new', 'price', 'restate')", tool.SNAPSHOTS)     # not photos or description; a restate is a price (docs/KAVAK_PRECIO_CONTADO.md)
        self.assertIn("ORDER BY s.listing_id, s.observed_at DESC, s.id DESC", tool.SNAPSHOTS)
        self.assertIn("s.price = x.price AND s.currency = x.currency", tool.SNAPSHOTS)
        self.assertIn("l.price_usd IS DISTINCT FROM snap.price_usd", tool.UPDATE)
        self.assertIn("snap.listing_id IS NULL", tool.COUNT)                    # no source to go back to
        self.assertNotIn("INSERT", tool.UPDATE)


class RestoreDryRunReadOnlyTests(unittest.IsolatedAsyncioTestCase):
    async def test_dry_run_opens_read_only_transactions(self):
        seen = []

        @asynccontextmanager
        async def connection():
            cx = MagicMock()
            cursor = MagicMock()
            cursor.fetchone = AsyncMock(return_value={"changes": 1, "no_source": 0})
            cx.execute = AsyncMock(return_value=cursor)
            seen.append(cx)
            yield cx

        with patch.object(tool.db, "connection", connection), \
                patch.object(tool.job, "scope_ids", AsyncMock(return_value=[1, 2])):
            await tool.restore_all(45, dry_run=True)
        for cx in seen:
            self.assertEqual(cx.execute.await_args_list[0].args[0], "SET TRANSACTION READ ONLY")
            self.assertTrue(all(not c.args[0].startswith("UPDATE") for c in cx.execute.await_args_list))


if __name__ == "__main__":
    unittest.main()
