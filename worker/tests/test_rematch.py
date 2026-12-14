"""The bootstrap of a new search (pipeline/rematch.py) and the crawl loop
(incident 2026-12-13): a Peugeot 208 search asked for the comparables of the
model's 9.500 listings to keep 55, and no source was read for 46 minutes."""
from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from pipeline import rematch, rescore, scheduler


class FakeScorer:
    """Listings up to `fits` pass the filters; `partial` ones only fail once
    their price reference is known (a price that reads as a down payment)."""
    fx_rate = 1_000.0

    def __init__(self, fits: int, partial: tuple[int, ...] = ()):
        self.fits, self.partial = fits, partial
        self.rows: dict[int, dict] = {}
        self.refs: set[int] = set()

    async def prepare(self, ids, *, refs_limit=None):
        ids = list(ids)
        self.rows.update({i: {"id": i} for i in ids})
        self.refs.update(ids if refs_limit is None else ids[:refs_limit])

    def evaluate(self, lid, profile):
        if lid > self.fits or (lid in self.partial and lid in self.refs):
            return None
        return SimpleNamespace(row=lambda: {"ref": lid in self.refs})


ALERT = {"id": 7, "rematch_requested_at": None,
         "profile": {"filters": {"make": "Peugeot", "model": "208", "price_max": 3000}}}


class FiltersFirstTests(unittest.IsolatedAsyncioTestCase):
    async def rematch(self, scorer, *, stored=(), listings=1000):
        self.written = []

        async def write(profile_id, rows):
            self.written.append(rows)

        with patch.object(rematch, "recent_active", AsyncMock(return_value=[{"id": i} for i in range(1, listings + 1)])), \
                patch.object(rematch, "write_batch", write), \
                patch.object(rematch.matches_repo, "matches_of_profile",
                             AsyncMock(return_value=[{"search_profile_id": 7, "listing_id": i} for i in stored])), \
                patch.object(rescore, "profiles_by_ids", AsyncMock(return_value=[ALERT])), \
                patch.object(rescore, "write_batch", write), \
                patch.object(rescore.db, "connection", MagicMock()), \
                patch.object(rescore.matches_repo, "delete_matches", AsyncMock(return_value=0)) as self.deleted, \
                patch.object(rematch.db, "mark_bootstrapped", AsyncMock()) as self.marked:
            return await rematch.rematch_profile(ALERT, scorer)

    async def test_comparables_only_for_what_passes_the_filters(self):
        scorer = FakeScorer(fits=55)
        self.assertEqual(await self.rematch(scorer), 55)
        self.assertEqual(scorer.refs, set(range(1, 56)))
        self.assertTrue(all(row["ref"] for batch in self.written for _, row in batch))
        self.marked.assert_awaited_once()

    async def test_a_price_reference_still_leaves_a_down_payment_out(self):
        self.assertEqual(await self.rematch(FakeScorer(fits=55, partial=(3, 4))), 53)
        self.assertNotIn(3, {i for batch in self.written for i, _ in batch})

    async def test_matches_are_written_in_batches(self):
        self.assertEqual(await self.rematch(FakeScorer(fits=450)), 450)
        self.assertEqual([len(b) for b in self.written], [200, 200, 50])

    async def test_an_edited_search_drops_its_old_matches_without_their_comparables(self):
        scorer = FakeScorer(fits=5)
        await self.rematch(scorer, stored=range(1, 901))
        self.assertEqual(sorted(self.deleted.await_args.args[2]), list(range(6, 901)))
        self.assertEqual(scorer.refs, set(range(1, 6)))


class BesideTheCrawlTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_bootstrap_that_never_ends_does_not_stop_the_crawl_loop(self):
        stop, ticks, pending = asyncio.Event(), 0, asyncio.Event()

        async def tick(*_):
            nonlocal ticks
            ticks += 1
            if ticks == 3:
                stop.set()

        async def idle(*_):
            await stop.wait()

        async def stuck():
            pending.set()
            await asyncio.Event().wait()

        with patch.object(scheduler, "tick", tick), patch.object(scheduler, "TICK_INTERVAL_SECONDS", 0.01), \
                patch.object(scheduler.color_vision, "run_loop", idle), \
                patch.object(scheduler.description_reads, "run_loop", idle), \
                patch.object(scheduler.fx_restate, "run_loop", idle), \
                patch.object(rematch, "run_pending", stuck):
            await asyncio.wait_for(scheduler.run_loop(MagicMock(), stop), timeout=5)
        self.assertEqual(ticks, 3)
        self.assertTrue(pending.is_set())

    async def test_the_loop_goes_on_after_a_failed_round(self):
        stop, rounds = asyncio.Event(), 0

        async def run_pending():
            nonlocal rounds
            rounds += 1
            if rounds == 1:
                raise RuntimeError("database down")
            stop.set()

        with patch.object(rematch, "run_pending", run_pending), self.assertLogs("rematch", "ERROR"):
            await asyncio.wait_for(rematch.run_loop(stop, 0.01), timeout=5)
        self.assertEqual(rounds, 2)
