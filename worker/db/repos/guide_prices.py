"""The daily refresh of the guides' price tables (pipeline/guide_prices.py): which
guides exist, whether one has a table, and the record of each run."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from psycopg.types.json import Jsonb

from db.pool import connection


async def published_models() -> list[dict[str, Any]]:
    """One row per published guide page, with the years its generations cover
    together (what the web passes to guide_price_table: modelYears)."""
    async with connection() as cx:
        return await (await cx.execute(
            "SELECT slug_make, slug_model, min(make) AS make, min(model) AS model, "
            "       min(year_from) AS year_from, max(year_to) AS year_to "
            "  FROM model_guides WHERE status = 'published' "
            " GROUP BY slug_make, slug_model ORDER BY slug_make, slug_model")).fetchall()


async def has_table(make: str, model: str, year_from: int | None, year_to: int | None) -> bool:
    async with connection() as cx:
        row = await (await cx.execute(
            "SELECT public.guide_price_table(%s::text, %s::text, %s::integer, %s::integer) IS NOT NULL AS ok",
            (make, model, year_from, year_to))).fetchone()
    return bool(row["ok"])


async def last_finished_at() -> datetime | None:
    async with connection() as cx:
        row = await (await cx.execute(
            "SELECT max(finished_at) AS at FROM guide_price_refresh_runs")).fetchone()
    return row["at"]


async def save_run(*, started_at: datetime, status: str, pages: int = 0, with_block: int = 0,
                   without_data: int = 0, problems: list[dict[str, str]] | None = None,
                   error: str | None = None) -> None:
    async with connection() as cx:
        await cx.execute(
            "INSERT INTO guide_price_refresh_runs "
            "  (started_at, status, pages, with_block, without_data, problems, error) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (started_at, status, pages, with_block, without_data, Jsonb(problems or []), error))
