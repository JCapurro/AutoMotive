"""Server events to the ads platforms (docs/DICCIONARIO_EVENTOS_META_GA.md §6).

A trigger on public.events queues them in public.ad_conversions_outbox
(migration 20270208120000). The web sends them (web/lib/ad-conversions.ts):
it holds the Meta, X and GA4 keys. Vercel Hobby has no per-minute cron, so
every ADS_OUTBOX_TICK_SECONDS this pass asks /api/ads/drain to do it, only
when a row is due: no call at all while the queue is empty.

Never logs the secret or a body: only the HTTP status and the counts.
"""
from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

import db
from http_clients import async_client

log = logging.getLogger("ads_outbox")

DUE_SQL = """select exists(select 1 from public.ad_conversions_outbox
                           where done_at is null and next_attempt_at <= now()) as due"""


async def rows_due() -> bool:
    async with db.connection() as cx:
        row = await (await cx.execute(DUE_SQL)).fetchone()
    # The pool hands out dict rows (db/pool.py: dict_row).
    return bool(row and row["due"])


async def _post(url: str, secret: str) -> tuple[int, Any]:
    async with async_client(timeout=70) as client:
        response = await client.post(url, headers={"Authorization": f"Bearer {secret}"})
    try:
        body = response.json() if response.status_code == 200 else None
    except ValueError:
        body = None
    return response.status_code, body


async def run_ads_outbox(base_url: str, secret: str, *,
                         due: Callable[[], Awaitable[bool]] = rows_due,
                         post: Callable[[str, str], Awaitable[tuple[int, Any]]] = _post) -> int | None:
    """One pass. Returns the drain's HTTP status, or None when it wasn't called."""
    if not base_url or len(secret) < 32:
        return None
    if not await due():
        return None
    status, body = await post(f"{base_url}/api/ads/drain", secret)
    if status == 200 and isinstance(body, dict):
        sent = body.get("sent") or {}
        log.info("ads outbox: %s claimed, sent meta=%s x=%s ga=%s, %s to retry", body.get("claimed"),
                 sent.get("meta"), sent.get("x"), sent.get("ga"), body.get("retrying"))
    else:
        log.warning("ads outbox: the web answered HTTP %s", status)
    return status
