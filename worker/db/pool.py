"""Async Postgres connection pool (psycopg 3), one per worker process.

The worker connects with a privileged role, so RLS does not apply to it.
Each `async with connection()` block is one transaction: it commits on exit
and rolls back if the block raises.

psycopg's async mode needs a selector event loop. On Windows that is not the
default, so the worker's entry points create one explicitly (see main.py).

The worker service opens it with a reply deadline (DeadlineConnection): an
operation that hears nothing from the database for that long fails like a
dropped connection instead of waiting for ever (incident 2026-12-03).
"""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator
from urllib.parse import urlparse

import psycopg
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

import config


# Supabase's transaction pooler: connections are shared between clients, so
# server-side prepared statements can't be reused.
_TRANSACTION_POOLER_PORT = 6543

_pool: AsyncConnectionPool | None = None

log = logging.getLogger("db.pool")


class DeadlineConnection(AsyncConnection):
    """A connection that gives up on a reply that does not come.

    psycopg has no client-side timeout: on 2026-12-03 a reply lost in the
    pooler kept the crawl loop waiting 77 minutes. Past `reply_deadline`
    seconds without receiving anything during an operation, the connection
    is closed and the operation raises psycopg.OperationalError, as when the
    network drops: the caller handles it as any database error and the pool
    replaces the connection. Whether the statement ran on the server is
    unknown, as with any dropped connection.

    psycopg drives every operation through wait(gen), and its loop
    (psycopg.waiting.wait_async) resumes the generator every `interval`
    seconds even when the socket is silent, so wrapping the generator is
    enough to see the time pass. Cancelling the task is not: wait() then
    sends a cancel to the server and waits again, without a limit. Connecting
    does not go through wait(); libpq's connect timeout covers it.
    """
    reply_deadline: float = 300.0

    async def wait(self, gen, interval: float = 0.1):
        try:
            return await super().wait(self._with_deadline(gen), interval)
        except psycopg.OperationalError as exc:
            # The deadline ran out while psycopg was sending the cancel of a
            # cancelled task (wait() above): the task still ends cancelled.
            task = asyncio.current_task()
            if task is not None and task.cancelling():
                raise asyncio.CancelledError() from exc
            raise

    def _with_deadline(self, gen):
        limit = self.reply_deadline
        expires = time.monotonic() + limit
        try:
            wants = next(gen)
            while True:
                ready = yield wants
                if ready:
                    expires = time.monotonic() + limit
                elif time.monotonic() >= expires:
                    gen.close()           # libpq's connection is not touched by the generator after this
                    self.pgconn.finish()  # closes the socket: the server sees the client leave
                    log.error("database reply deadline: nothing received in %g s, connection closed", limit)
                    raise psycopg.OperationalError(f"no reply from the database in {limit:g} s")
                if ready is not None:
                    # None: wait_async started over on this generator (the
                    # cancel path of wait()); it waits again for the same thing.
                    wants = gen.send(ready)
        except StopIteration as ex:
            return ex.value


def deadline_connection(seconds: float) -> type[AsyncConnection]:
    """The connection class with a `seconds` reply deadline; the plain one for 0 (off)."""
    if seconds <= 0:
        return AsyncConnection
    return type("DeadlineConnection", (DeadlineConnection,), {"reply_deadline": float(seconds)})


def connection_kwargs(url: str) -> dict[str, Any]:
    kwargs: dict[str, Any] = {"row_factory": dict_row}
    if urlparse(url).port == _TRANSACTION_POOLER_PORT:
        kwargs["prepare_threshold"] = None
    return kwargs


async def open_pool(url: str | None = None, *, min_size: int = 1,
                    max_size: int | None = None, reply_deadline: float = 0) -> AsyncConnectionPool:
    """Open the process-wide pool (idempotent). `reply_deadline` > 0: its
    connections give up on a reply after that many silent seconds
    (DeadlineConnection); only the worker service sets it (main.py), the
    tools keep the plain connection for their long reports."""
    global _pool
    if _pool is not None:
        return _pool
    url = url or config.DATABASE_URL
    if not url:
        raise RuntimeError("DATABASE_URL no está seteado en .env")
    pool = AsyncConnectionPool(
        url,
        connection_class=deadline_connection(reply_deadline),
        min_size=min_size,
        max_size=max_size or config.DB_POOL_MAX_SIZE,
        kwargs=connection_kwargs(url),
        open=False,
        name="automotive",
    )
    await pool.open(wait=True, timeout=30)
    _pool = pool
    return pool


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


@asynccontextmanager
async def connection() -> AsyncIterator[AsyncConnection]:
    if _pool is None:
        raise RuntimeError("DB pool is not open; call db.open_pool() first")
    async with _pool.connection() as cx:
        yield cx
