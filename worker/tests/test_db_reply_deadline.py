"""The worker's reply deadline (db/pool.py, DeadlineConnection): an operation
that hears nothing from the database fails like a dropped connection instead
of waiting for ever (2026-12-03: the crawl loop waited 77 minutes).

Against fake_pg_server.py, in its own process; no real database."""
from __future__ import annotations

import asyncio
import logging
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch

import psycopg
import pytest

from aio import run
from db import pool as db_pool
from db.pool import DeadlineConnection, deadline_connection
from pipeline import crawl

LIMIT = 2.0


@pytest.fixture(scope="module")
def server():
    proc = subprocess.Popen([sys.executable, "-u", str(Path(__file__).with_name("fake_pg_server.py"))],
                            stdout=subprocess.PIPE, text=True)
    try:
        port = int(proc.stdout.readline())
        events: list[str] = []
        threading.Thread(target=lambda: events.extend(iter(proc.stdout.readline, "")), daemon=True).start()
        url = (f"host=127.0.0.1 port={port} user=x dbname=x sslmode=disable gssencmode=disable "
               "connect_timeout=5")
        yield url, events
    finally:
        proc.kill()
        proc.wait()


def connection_class():
    return deadline_connection(LIMIT)


async def _query(conn, sql: str):
    return await (await conn.execute(sql)).fetchall()


def test_off_is_the_plain_connection():
    assert deadline_connection(0) is psycopg.AsyncConnection
    assert issubclass(deadline_connection(5), DeadlineConnection)
    assert deadline_connection(5).reply_deadline == 5.0


def test_a_slow_reply_within_the_deadline_passes(server):
    url, _ = server

    async def go():
        async with await connection_class().connect(url, autocommit=True) as conn:
            return await _query(conn, "SELECT 1 /* delay=1 */")

    assert run(go()) == [(1,)]


def test_a_reply_that_never_comes_closes_the_connection(server, caplog):
    url, events = server

    async def go():
        conn = await connection_class().connect(url, autocommit=True)
        started = time.monotonic()
        with pytest.raises(psycopg.OperationalError, match="no reply from the database in 2 s"):
            await _query(conn, "SELECT 1")
        return conn, time.monotonic() - started

    with caplog.at_level(logging.ERROR, logger="db.pool"):
        conn, took = run(go())
    assert LIMIT <= took < LIMIT + 1.5
    assert conn.closed
    assert "database reply deadline: nothing received in 2 s, connection closed" in caplog.text
    time.sleep(0.3)
    assert events[-1].strip() in ("terminate", "client-socket-closed")    # the server saw the client leave


def test_a_cancelled_task_still_ends_by_the_deadline(server):
    url, _ = server

    async def go():
        conn = await connection_class().connect(url, autocommit=True)
        started = time.monotonic()
        with pytest.raises(asyncio.TimeoutError):          # cancelled, not the deadline's error
            await asyncio.wait_for(_query(conn, "SELECT 1"), 1)
        return conn, time.monotonic() - started

    conn, took = run(go())
    assert took < LIMIT + 1.5
    assert conn.closed


def test_the_pool_replaces_the_cut_connection(server):
    """The service's own pool (db.open_pool, not autocommit): the operation
    fails, the next one goes out on a new connection, nothing restarts."""
    url, _ = server

    async def go():
        await db_pool.open_pool(url, min_size=1, max_size=1, reply_deadline=LIMIT)
        try:
            with pytest.raises(psycopg.OperationalError):
                async with db_pool.connection() as cx:
                    await cx.execute("SELECT 1")
            async with db_pool.connection() as cx:
                rows = await (await cx.execute("SELECT 1 /* delay=0.2 */")).fetchall()
            return rows, db_pool._pool.get_stats()
        finally:
            await db_pool.close_pool()

    rows, stats = run(go())
    assert rows == [{"one": 1}]
    assert stats.get("returns_bad") == 1


def test_a_lane_whose_claim_fails_frees_what_it_may_hold():
    """claim_next's reply lost after the claim went through: the lane frees
    its source's claim instead of holding it for the lease (55 min)."""
    release = AsyncMock(return_value=1)
    claim = AsyncMock(side_effect=psycopg.OperationalError("no reply from the database in 300 s"))
    with patch.object(crawl.targets_repo, "claim_next", claim), \
            patch.object(crawl.targets_repo, "release_source_claims", release):
        with pytest.raises(psycopg.OperationalError):
            run(crawl._drain("kavak", None, 0, None))
    release.assert_awaited_once_with("kavak", crawl.runs.worker_id())


def test_a_lane_that_cannot_reschedule_frees_its_claim():
    target = {"id": 7, "source": "kavak", "crawl_interval_seconds": 900}
    claims = iter([target, None])
    release = AsyncMock(return_value=1)
    with patch.object(crawl.targets_repo, "claim_next", AsyncMock(side_effect=lambda *a: next(claims))), \
            patch.object(crawl, "_run_one", AsyncMock(side_effect=psycopg.OperationalError("cut"))), \
            patch.object(crawl.runs, "log_error", AsyncMock()), \
            patch.object(crawl.targets_repo, "finish_target", AsyncMock(side_effect=psycopg.OperationalError("cut"))), \
            patch.object(crawl.targets_repo, "release_source_claims", release):
        assert run(crawl._drain("kavak", None, 0, None)) == 1
    release.assert_awaited_once_with("kavak", crawl.runs.worker_id())
