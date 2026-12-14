"""The worker restarts itself when the crawl loop stands still too long.

Incident 2026-12-03: a tick sent a query through the Supabase pooler and the
reply never came. Queries have no client-side timeout, so `await tick(...)`
waited 77 minutes, until someone restarted the service by hand. The heartbeat
stopped (main.beat_while_crawling) and the watchdog mailed, but nothing
restarted the worker.

Past CRAWL_LOOP_RESTART_SECONDS without a round the guard logs CRITICAL and
leaves with os._exit, which waits for nobody: cancelling a task that waits in
psycopg on a silent socket doesn't free it (psycopg sends a cancel and waits
for its reply too; `systemctl restart` took 91 s that day). systemd
(Restart=always) starts the worker again, and its start-up cleans up after the
old one (fail_orphan_runs, release_claims). Other tasks aren't told first: amain
answers the stop event by cancelling every task, this one included, and then
waits on the stuck one.

A round can be slow without being stuck (the database under load; until
2026-12-13 the loop also waited for rematch.run_pending, and a restart threw
away 20 minutes of it), so there is at most one such restart per
CRAWL_LOOP_RESTART_WINDOW_SECONDS. Its time lives in a small file next to the
log, to survive the restart; a file that can't be read counts as no earlier
restart, and one that can't be written doesn't stop the exit.
"""
from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger("crawl_guard")

EXIT_CODE = 75  # EX_TEMPFAIL: anything non-zero makes systemd restart the unit


def _hard_exit(code: int) -> None:
    logging.shutdown()  # flush the CRITICAL line to the log file first
    os._exit(code)


class CrawlGuard:
    def __init__(self, restart_after: float, window: float, stamp_path: str | Path,
                 loop_age: Callable[[], float], clock: Callable[[], float] = time.time,
                 exit: Callable[[int], None] = _hard_exit):
        self.restart_after = restart_after
        self.window = window
        self.stamp = Path(stamp_path)
        self.loop_age = loop_age
        self.clock = clock
        self.exit = exit
        self._held_since: float | None = None  # the stall already logged as held back

    def check(self) -> None:
        """Called every minute or so; exits the process when it's time."""
        if self.restart_after <= 0:
            return
        age = self.loop_age()
        if age < self.restart_after:
            self._held_since = None
            return
        now = self.clock()
        last = self._last_restart()
        if last is not None and 0 <= now - last < self.window:
            stalled_since = now - age
            if self._held_since is None or abs(stalled_since - self._held_since) > 60:
                self._held_since = stalled_since
                log.error("crawl loop stuck for %d s; no self-restart: the last one was %d s ago "
                          "(at most one every %d s). The heartbeat stays withheld.",
                          age, now - last, self.window)
            return
        self._write_stamp(now)
        log.critical("crawl loop stuck for %d s (limit %d s): exiting so systemd restarts the worker",
                     age, self.restart_after)
        self.exit(EXIT_CODE)

    def _last_restart(self) -> float | None:
        try:
            return float(self.stamp.read_text(encoding="utf-8").strip())
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            log.warning("could not read %s; taking it as no earlier self-restart", self.stamp, exc_info=True)
            return None

    def _write_stamp(self, now: float) -> None:
        try:
            self.stamp.parent.mkdir(parents=True, exist_ok=True)
            self.stamp.write_text(f"{now:.0f}\n", encoding="utf-8")
        except OSError:
            log.warning("could not write %s; the next self-restart won't wait the window", self.stamp,
                        exc_info=True)
