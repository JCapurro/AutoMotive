"""public.price_lookup_requests (supabase/migrations/20270203120000_price_lookup.sql):
the Mercado Libre links /precio asks the worker to read, and the listings read
that way (attributes._on_demand)."""
from __future__ import annotations

from typing import Any

from db.pool import connection

# The web stops asking after a minute: an older request has nobody waiting.
STALE_SECONDS = 90


async def claim() -> dict[str, Any] | None:
    """The oldest request still waited for, now 'running'; older ones fail."""
    async with connection() as cx:
        await cx.execute(
            "UPDATE price_lookup_requests SET status = 'failed', finished_at = now() "
            " WHERE status IN ('queued', 'running') AND created_at < now() - make_interval(secs => %s)",
            (STALE_SECONDS,))
        return await (await cx.execute(
            "UPDATE price_lookup_requests SET status = 'running', started_at = now() "
            " WHERE id = (SELECT id FROM price_lookup_requests WHERE status = 'queued' "
            "              ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED) "
            "RETURNING id, external_id, url")).fetchone()


async def finish(request_id: Any, status: str, listing_id: int | None = None) -> None:
    async with connection() as cx:
        await cx.execute(
            "UPDATE price_lookup_requests SET status = %s, listing_id = %s, finished_at = now() "
            " WHERE id = %s AND status = 'running'", (status, listing_id, request_id))


async def stored(external_id: str) -> dict[str, Any] | None:
    async with connection() as cx:
        return await (await cx.execute(
            "SELECT id, source, external_id, url, make, model FROM listings "
            " WHERE source = 'mercadolibre' AND external_id = %s", (external_id,))).fetchone()


async def mark_on_demand(listing_id: int) -> None:
    async with connection() as cx:
        await cx.execute(
            "UPDATE listings SET attributes = attributes || jsonb_build_object('_on_demand', now()) "
            " WHERE id = %s", (listing_id,))


async def recheck_queue(*, hours: int, limit: int) -> list[dict[str, Any]]:
    """Listings read on demand that nobody read again in `hours`: no crawl
    target covers them, or the pages it reads no longer show them. The longest
    unchecked first."""
    async with connection() as cx:
        return await (await cx.execute(
            "SELECT id, source, external_id, url, make, model, published_at, first_seen_at "
            "  FROM listings "
            " WHERE status = 'active' AND attributes ? '_on_demand' "
            "   AND greatest(last_seen_at, last_full_seen_at) < now() - make_interval(hours => %(h)s) "
            "   AND (detail_checked_at IS NULL OR detail_checked_at < now() - make_interval(hours => %(h)s)) "
            " ORDER BY detail_checked_at NULLS FIRST, id LIMIT %(n)s",
            {"h": hours, "n": limit})).fetchall()
