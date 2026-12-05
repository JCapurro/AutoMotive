"""The re-score writes each search in short transactions: a deadlock with the
crawl costs one batch (retried once), not the whole search."""
import asyncio
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, patch

from psycopg.errors import DeadlockDetected

from pipeline import rescore


class _Scorer:
    def __init__(self, ids):
        self.rows = {i: {} for i in ids}

    async def prepare(self, ids):
        list(ids)

    def evaluate(self, listing_id, profile):
        return type("Ev", (), {"row": lambda self: {}})()


def _run(total, failures=()):
    """Re-score `total` listings of one search. `failures`: the 1-based write
    attempts that deadlock. Returns (updated, batches written, log_error)."""
    attempts, written = [], []

    async def upsert(cx, profile_id, rows, *, backfill):
        attempts.append(len(rows))
        if len(attempts) in failures:
            raise DeadlockDetected("deadlock detected")
        written.append([i for i, _ in rows])

    @asynccontextmanager
    async def connection():
        yield object()

    ids = list(range(1, total + 1))
    log_error = AsyncMock()
    with patch.object(rescore.matches_repo, "upsert_scored", side_effect=upsert), \
            patch.object(rescore.db, "connection", connection), \
            patch.object(rescore, "profiles_by_ids", AsyncMock(return_value=[{"id": 7, "profile": {}}])), \
            patch.object(rescore, "log_error", log_error):
        queue = [{"search_profile_id": 7, "listing_id": i} for i in ids]
        updated = asyncio.run(rescore.rescore(queue, _Scorer(ids)))
    return updated, written, log_error


def test_a_big_search_is_written_in_batches():
    updated, written, log_error = _run(450)
    assert updated == 450
    assert [len(b) for b in written] == [200, 200, 50]
    log_error.assert_not_called()


def test_a_deadlocked_batch_is_retried():
    updated, written, log_error = _run(450, failures={2})
    assert updated == 450
    assert [b[0] for b in written] == [1, 201, 401]
    log_error.assert_not_called()


def test_a_batch_that_fails_twice_loses_only_itself():
    updated, written, log_error = _run(450, failures={2, 3})
    assert updated == 250
    assert [b[0] for b in written] == [1, 401]
    log_error.assert_awaited_once()
    assert log_error.await_args.args[:2] == ("rescore", "profile:7")
