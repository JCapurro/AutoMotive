"""The worker restarts itself over a stuck crawl loop, at most once per window
(incident 2026-12-03: a tick waited 77 min on a database reply that never came)."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pipeline.crawl_guard import EXIT_CODE, CrawlGuard


class _Exited(Exception):
    pass


class CrawlGuardTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.stamp = Path(self._dir.name) / "logs" / "crawl-self-restart.stamp"
        self.age = 0.0
        self.now = 1_800_000_000.0
        self.exits: list[int] = []

    def tearDown(self):
        self._dir.cleanup()

    def guard(self, restart_after: float = 1200, window: float = 3600) -> CrawlGuard:
        return CrawlGuard(restart_after, window, self.stamp, loop_age=lambda: self.age,
                          clock=lambda: self.now, exit=self.exits.append)

    def test_below_the_limit_nothing_happens(self):
        guard = self.guard()
        self.age = 1199
        guard.check()
        self.assertEqual(self.exits, [])
        self.assertFalse(self.stamp.exists())

    def test_past_the_limit_it_exits_once_and_leaves_the_stamp(self):
        guard = self.guard()
        self.age = 1201
        with self.assertLogs("crawl_guard", "CRITICAL") as logs:
            guard.check()
        self.assertEqual(self.exits, [EXIT_CODE])
        self.assertIn("1201 s", logs.output[0])
        self.assertEqual(float(self.stamp.read_text()), self.now)
        # Still stuck a minute later (a fake exit doesn't end the test process): the window holds it.
        self.now += 60
        self.age += 60
        guard.check()
        self.assertEqual(self.exits, [EXIT_CODE])

    def test_the_window_survives_a_restart(self):
        self.stamp.parent.mkdir(parents=True)
        self.stamp.write_text(f"{self.now - 1800:.0f}\n")
        guard = self.guard()  # a new process
        self.age = 5000
        with self.assertLogs("crawl_guard", "ERROR") as logs:
            guard.check()
            self.now += 60
            self.age += 60
            guard.check()  # same stall: logged once
        self.assertEqual(self.exits, [])
        self.assertEqual(len(logs.output), 1)
        self.assertIn("no self-restart", logs.output[0])

    def test_after_the_window_it_may_exit_again(self):
        self.stamp.parent.mkdir(parents=True)
        self.stamp.write_text(f"{self.now - 3601:.0f}\n")
        self.age = 1300
        self.guard().check()
        self.assertEqual(self.exits, [EXIT_CODE])

    def test_zero_turns_it_off(self):
        self.age = 1_000_000
        self.guard(restart_after=0).check()
        self.assertEqual(self.exits, [])
        self.assertFalse(self.stamp.exists())

    def test_an_unreadable_stamp_counts_as_no_earlier_restart(self):
        self.stamp.parent.mkdir(parents=True)
        self.stamp.write_text("garbage")
        self.age = 1300
        self.guard().check()
        self.assertEqual(self.exits, [EXIT_CODE])

    def test_an_unwritable_stamp_does_not_stop_the_exit(self):
        blocker = Path(self._dir.name) / "file"
        blocker.write_text("")
        self.stamp = blocker / "crawl-self-restart.stamp"  # its parent is a file
        self.age = 1300
        self.guard().check()
        self.assertEqual(self.exits, [EXIT_CODE])


class GuardWiringTests(unittest.IsolatedAsyncioTestCase):
    async def test_main_guards_the_scheduler_loop(self):
        import time
        from unittest.mock import patch
        import main
        from pipeline import scheduler

        exits: list[int] = []
        guard = main.build_crawl_guard()
        guard.exit = exits.append
        guard.restart_after, guard.window = 1200, 0
        with tempfile.TemporaryDirectory() as d:
            guard.stamp = Path(d) / "stamp"
            with patch.object(scheduler, "_last_round", time.monotonic()):
                await main.guard_crawl(guard)
            self.assertEqual(exits, [])
            with patch.object(scheduler, "_last_round", time.monotonic() - 10_000):
                await main.guard_crawl(guard)
            self.assertEqual(exits, [EXIT_CODE])


if __name__ == "__main__":
    unittest.main()
