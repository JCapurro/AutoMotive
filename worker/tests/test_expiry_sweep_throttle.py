"""The tick's reads of ended plans (2026-11-30, disk budget): the sweep
(expire_commercial_access) runs at most every EXPIRY_SWEEP_SECONDS and the
searches 2.5 counts are read at most every COUNT_AFTER_EXPIRY_CACHE_SECONDS."""
from __future__ import annotations

import unittest
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from db.repos import profiles
from pipeline import scheduler


class SweepThrottleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        scheduler._last_sweep = None
        self.clock = 1000.0
        self.patches = [patch.object(scheduler.config, "EXPIRY_SWEEP_SECONDS", 60),
                        patch.object(scheduler.time, "monotonic", lambda: self.clock)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        scheduler._last_sweep = None

    async def sweeps(self, enabled: AsyncMock) -> list[bool]:
        return [c.kwargs["sweep"] for c in enabled.await_args_list]

    async def test_the_sweep_runs_once_a_minute_not_every_tick(self):
        enabled = AsyncMock(return_value=[])
        with patch.object(scheduler.db, "enabled_profiles", enabled):
            await scheduler._enabled_profiles()           # first tick sweeps
            self.clock += 15
            await scheduler._enabled_profiles()
            self.clock += 30
            await scheduler._enabled_profiles()
            self.clock += 15                              # 60 s since the sweep
            await scheduler._enabled_profiles()
        self.assertEqual(await self.sweeps(enabled), [True, False, False, True])

    async def test_a_failed_sweep_is_tried_again_on_the_next_tick(self):
        enabled = AsyncMock(side_effect=[RuntimeError("timeout"), [], []])
        with patch.object(scheduler.db, "enabled_profiles", enabled):
            with self.assertRaises(RuntimeError):
                await scheduler._enabled_profiles()
            self.clock += 15
            await scheduler._enabled_profiles()
            self.clock += 15
            await scheduler._enabled_profiles()
        self.assertEqual(await self.sweeps(enabled), [True, True, False])

    async def test_at_zero_every_tick_sweeps(self):
        enabled = AsyncMock(return_value=[])
        with patch.object(scheduler.config, "EXPIRY_SWEEP_SECONDS", 0), \
                patch.object(scheduler.db, "enabled_profiles", enabled):
            await scheduler._enabled_profiles()
            await scheduler._enabled_profiles()
        self.assertEqual(await self.sweeps(enabled), [True, True])


class CountedCacheTests(unittest.IsolatedAsyncioTestCase):
    ENDED = datetime(2026, 11, 1, tzinfo=timezone.utc)

    def setUp(self):
        profiles.forget_counted()
        self.clock = 1000.0
        self.queries: list[str] = []
        self.patches = [patch.object(profiles.config, "COUNT_AFTER_EXPIRY_CACHE_SECONDS", 60),
                        patch.object(profiles.time, "monotonic", lambda: self.clock),
                        patch.object(profiles, "connection", self.connection)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        profiles.forget_counted()

    @asynccontextmanager
    async def connection(self):
        async def execute(sql, params=None):
            self.queries.append(sql)
            rows = ([{"search_profile_id": 7, "ended_at": self.ENDED}]
                    if "count_after_expiry_searches" in sql else [])
            return MagicMock(fetchall=AsyncMock(return_value=rows))
        yield MagicMock(execute=execute)

    def reads(self) -> int:
        return sum("count_after_expiry_searches" in q for q in self.queries)

    async def test_the_counted_searches_are_read_once_a_minute(self):
        await profiles.counting_profiles()
        await profiles.counting_alerts_for_target("ml", "Ford", "Fiesta")
        self.clock += 59
        await profiles.counting_alerts_for_target("ml", "Ford", "Ka")
        self.assertEqual(self.reads(), 1)
        self.clock += 1
        await profiles.counting_profiles()
        self.assertEqual(self.reads(), 2)

    async def test_the_cached_rows_go_to_the_query(self):
        await profiles.counting_profiles()
        self.assertIn("unnest(", self.queries[-1])

    async def test_no_counted_searches_skips_the_query(self):
        with patch.object(profiles, "_counted_searches", AsyncMock(return_value=[])):
            self.assertEqual(await profiles.counting_profiles(), [])
            self.assertEqual(await profiles.counting_alerts_for_target("ml", "Ford", "Fiesta"), [])
        self.assertEqual(self.queries, [])

    async def test_at_zero_every_call_reads(self):
        with patch.object(profiles.config, "COUNT_AFTER_EXPIRY_CACHE_SECONDS", 0):
            await profiles.counting_profiles()
            await profiles.counting_profiles()
        self.assertEqual(self.reads(), 2)
