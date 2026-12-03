"""listings + listing_snapshots: SQL for the canonical upsert (sección 5.3).

The change detection itself is pure Python (pipeline/ingest.py); this module
only reads, locks and writes rows. Callers own the transaction.
"""
from __future__ import annotations

import time
from typing import Any, Iterable, Mapping

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from db.pool import connection
from db.repos import dealers as dealers_repo
from db.repos.profiles import LIVE_SEARCHES
from normalization.seller import seller_key


Key = tuple[str, str]

# Columns the pipeline writes; id, first_seen_at, last_seen_at and status are managed here.
COLUMNS = ("source", "external_id", "url", "title", "description", "make", "model", "trim",
           "year", "price", "currency", "price_usd", "mileage_km", "transmission", "fuel",
           "body_type", "color", "location_text", "lat", "lon", "seller_name", "seller_type", "images", "attributes",
           "published_at", "price_partial", "price_partial_reason", "normalization_confidence",
           "fingerprint", "probable_repost_of", "price_published", "price_published_currency",
           "price_source", "description_facts")
_JSON = {"images", "attributes", "description_facts"}
_NUMERIC = ("price", "price_usd", "price_published")
# F-02: written next to seller_name, from the value merge() resolved (an empty
# incoming name never erases it). Not in COLUMNS: the pipeline never sets it.
_KEY_COLUMN = "seller_key"


# A detail check of a car the searches stopped showing this long ago counts
# toward its back-off (matched_recheck_queue); a fresher one is an enrichment
# of a car just crawled.
_UNSEEN_FOR_BACKOFF = "6 hours"
# Whether listings.alive_checked_at exists (migration 20270116120000), asked
# once per process: a worker deployed before the migration keeps today's
# behavior (no back-off, the age of last_seen_at).
_has_alive: bool | None = None


async def alive_columns(cx: AsyncConnection) -> bool:
    global _has_alive
    if _has_alive is None:
        row = await (await cx.execute(
            "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' "
            "  AND table_name = 'listings' AND column_name = 'alive_unseen_checks') AS ok")).fetchone()
        _has_alive = bool(row["ok"])
    return _has_alive


def _param(column: str, value: Any) -> Any:
    return Jsonb(value) if column in _JSON else value


def _pythonic(row: dict[str, Any]) -> dict[str, Any]:
    """numeric columns come back as Decimal; the pipeline compares floats."""
    for c in _NUMERIC:
        if row.get(c) is not None:
            row[c] = float(row[c])
    return row


async def lock_existing(cx: AsyncConnection, keys: list[Key]) -> dict[Key, dict[str, Any]]:
    """Current rows for these (source, external_id), locked until the transaction ends."""
    if not keys:
        return {}
    rows = await (await cx.execute(
        "SELECT * FROM listings "
        " WHERE (source, external_id) IN (SELECT * FROM unnest(%s::text[], %s::text[])) "
        " ORDER BY id FOR UPDATE",
        ([k[0] for k in keys], [k[1] for k in keys]))).fetchall()
    return {(r["source"], r["external_id"]): _pythonic(r) for r in rows}


async def insert_listing(cx: AsyncConnection, row: dict[str, Any], *,
                         detail: bool = False) -> dict[str, Any] | None:
    """Insert a new listing. Returns the stored row, or None if another
    transaction inserted the same (source, external_id) first."""
    cols = [c for c in COLUMNS if c in row]
    params = [_param(c, row[c]) for c in cols]
    if "seller_name" in row:
        cols.append(_KEY_COLUMN)
        params.append(seller_key(row["seller_name"]))
    stamps = ", enriched_at, detail_checked_at" if detail else ""
    stamp_values = ", now(), now()" if detail else ""
    stored = await (await cx.execute(
        f"INSERT INTO listings ({', '.join(cols)}{stamps}) "
        f"VALUES ({', '.join(['%s'] * len(cols))}{stamp_values}) "
        "ON CONFLICT (source, external_id) DO NOTHING RETURNING *",
        params)).fetchone()
    return _pythonic(stored) if stored else None


async def update_listing(cx: AsyncConnection, listing_id: int, values: dict[str, Any], *,
                         detail: bool = False, seen: bool = True) -> None:
    """Write merged values and mark the listing seen (and active) now.
    `seen=False` (tools/reprocess.py): a stored page read again is no sighting."""
    cols = [c for c in COLUMNS if c in values and c not in ("source", "external_id")]
    sets = [f"{c} = %s" for c in cols]
    params = [_param(c, values[c]) for c in cols]
    if "seller_name" in values:
        sets.append(f"{_KEY_COLUMN} = %s")
        params.append(seller_key(values["seller_name"]))
    if seen:
        sets += ["last_seen_at = now()", "status = 'active'"]
        if await alive_columns(cx):
            # Proven alive now (docs/PLAN_DELISTADOS.md, D). A detail page read
            # while the searches no longer show the car counts one more check
            # for matched_recheck_queue's back-off (SET reads the old
            # last_seen_at); a search seeing it starts over.
            sets.append("alive_checked_at = now()")
            sets.append(f"alive_unseen_checks = CASE WHEN last_seen_at < now() - interval '{_UNSEEN_FOR_BACKOFF}' "
                        "THEN least(alive_unseen_checks + 1, 100) ELSE alive_unseen_checks END" if detail
                        else "alive_unseen_checks = 0")
    if detail and seen:
        sets += ["enriched_at = coalesce(enriched_at, now())", "detail_checked_at = now()"]
    await cx.execute(f"UPDATE listings SET {', '.join(sets)} WHERE id = %s", [*params, listing_id])


async def insert_snapshot(cx: AsyncConnection, listing_id: int, row: dict[str, Any],
                          change_kind: str, attrs_hash: str) -> int:
    fx_rate = None
    if row.get("currency") == "ARS" and row.get("price") and row.get("price_usd"):
        # The rate that produced price_usd (the day's quote, or the one pipeline/fx_restate converted it with).
        fx_rate = round(row["price"] / row["price_usd"], 4)
    snap = await (await cx.execute(
        "INSERT INTO listing_snapshots (listing_id, price, currency, price_usd, fx_rate, "
        "  mileage_km, attrs_hash, change_kind) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
        (listing_id, row.get("price"), row.get("currency"), row.get("price_usd"), fx_rate,
         row.get("mileage_km"), attrs_hash, change_kind))).fetchone()
    return snap["id"]


async def find_repost_of(cx: AsyncConnection, *, listing_id: int, fingerprint: str | None,
                         price_usd: float | None, window_days: int,
                         price_tol_pct: float) -> int | None:
    """The original listing this one probably re-publishes (sección 5.4): the
    same fingerprint first seen within `window_days`, priced within
    `price_tol_pct`. Chains collapse onto the first one."""
    if not fingerprint or not price_usd:
        return None
    row = await (await cx.execute(
        "SELECT coalesce(probable_repost_of, id) AS original FROM listings "
        " WHERE fingerprint = %s AND id <> %s "
        "   AND first_seen_at >= now() - make_interval(days => %s) "
        "   AND price_usd > 0 AND abs(price_usd - %s) / price_usd * 100 < %s "
        " ORDER BY first_seen_at, id LIMIT 1",
        (fingerprint, listing_id, window_days, price_usd, price_tol_pct))).fetchone()
    return row["original"] if row else None


# The title a clone repeats: lowercase, spaces joined, without the model year
# Facebook puts first («2020 Vendo Peugeot 208…» and «2021 Vendo Peugeot
# 208…» are one ad). docs/sql/medir_clones_en_referencia.sql and
# docs/sql/backfill_clones_facebook.sql use the same expression.
CLONE_TITLE = ("btrim(regexp_replace(lower(regexp_replace(btrim({}), '\\s+', ' ', 'g')), "
               "'^(19|20)\\d\\d\\s+', ''))")


async def find_clone_of(cx: AsyncConnection, row: Mapping[str, Any], *, window_days: int,
                        km_tol_pct: float = 10.0) -> int | None:
    """The listing `row` (a stored one) clones, when the fingerprint finds
    none: one ad published over and over under new IDs, each with its own
    photo and year, no km and no seller (Facebook, 2026-12: a Peugeot 208
    «Vendo … Feline Tiptronic impecable» at ARS 9.000.000 ×87, half of its
    model's comparables). The same source, make and model, the same title
    (CLONE_TITLE) and the same price in the same currency, first seen within
    `window_days`, and no two stated mileages more than `km_tol_pct` apart
    (two km that differ are two cars; a missing one contradicts nothing).
    The year is left out on purpose: the clones change it. Chains collapse
    onto the first one, as find_repost_of's do, so comparable_listings()
    counts the family once."""
    if not (row.get("title") and row.get("make") and row.get("model") and row.get("price")
            and row.get("currency")):
        return None
    found = await (await cx.execute(
        "SELECT coalesce(o.probable_repost_of, o.id) AS original FROM listings o "
        " WHERE o.source = %(source)s AND o.id <> %(id)s "
        "   AND lower(o.make) = lower(%(make)s) AND lower(o.model) = lower(%(model)s) "
        "   AND o.price = %(price)s AND o.currency = %(currency)s "
        f"  AND {CLONE_TITLE.format('o.title')} = {CLONE_TITLE.format('%(title)s::text')} "
        f"  AND {CLONE_TITLE.format('o.title')} <> '' "
        "   AND o.first_seen_at >= now() - make_interval(days => %(window)s) "
        "   AND (o.mileage_km IS NULL OR %(km)s::int IS NULL "
        "        OR abs(o.mileage_km - %(km)s::int) <= greatest(o.mileage_km, %(km)s::int) * %(tol)s / 100.0) "
        " ORDER BY o.first_seen_at, o.id LIMIT 1",
        {"source": row["source"], "id": row["id"], "make": row["make"], "model": row["model"],
         "price": row["price"], "currency": row["currency"], "title": row["title"],
         "window": int(window_days), "km": row.get("mileage_km"), "tol": float(km_tol_pct)})).fetchone()
    return found["original"] if found else None


async def set_repost_of(cx: AsyncConnection, listing_id: int, original_id: int) -> None:
    await cx.execute("UPDATE listings SET probable_repost_of = %s WHERE id = %s",
                     (original_id, listing_id))


async def new_rows(cx: AsyncConnection, ids: Iterable[int]) -> list[dict[str, Any]]:
    """A run's new listings as pipeline/news.py reads them."""
    ids = list(dict.fromkeys(ids))
    if not ids:
        return []
    rows = await (await cx.execute(
        "SELECT id, source, external_id, title, make, model, year, mileage_km, trim, transmission, seller_name, "
        "       body_type, price, currency, price_usd, price_partial, images, published_at, first_seen_at, "
        "       probable_repost_of "
        "  FROM listings WHERE id = ANY(%s) ORDER BY id", (ids,))).fetchall()
    return [_pythonic(r) for r in rows]


async def unclassified(cx: AsyncConnection, ids: Iterable[int], *, target_id: int, run_id: int) -> list[int]:
    """Of these listings, the ones pipeline/news.py never looked at: first
    seen after the end of the target's last run that got to classify
    (`run_id`, the current one, left out) and without a mark. Only a run
    cut between its ingest and classify (a restart) leaves them so. A run
    that got to classify records how many it stored (collector_runs.new);
    one that failed in the collector or the ingest, or that a restart cut
    (fail_orphan_runs), doesn't, and leaves the window open."""
    ids = list(dict.fromkeys(ids))
    if not ids:
        return []
    rows = await (await cx.execute(
        "SELECT id FROM listings WHERE id = ANY(%(ids)s) "
        "   AND first_seen_at > (SELECT max(r.finished_at) FROM collector_runs r "
        "                         WHERE r.target_id = %(target)s AND r.id <> %(run)s AND r.new IS NOT NULL) "
        "   AND NOT (attributes ? '_not_news' OR attributes ? '_republished') ORDER BY id",
        {"ids": ids, "target": target_id, "run": run_id})).fetchall()
    return [r["id"] for r in rows]


# A title compared without case or repeated spaces.
_TITLE = "lower(regexp_replace(btrim({}), '\\s+', ' ', 'g'))"


async def find_reappeared(cx: AsyncConnection, row: dict[str, Any], *, batch_external_ids: list[str],
                          window_days: int, price_tol_pct: float, km_tol: int,
                          unsellered_hours: int) -> dict[str, Any] | None:
    """The old copy of a car that `row` publishes again under another ID
    (pipeline/news.py): the same source, make, model and year, seller (km
    within `km_tol`), compatible version (the same, or one is the other
    plus more words: XLS and XLS Pack, never LT and LTZ) and gearbox, a price within `price_tol_pct` (in USD across
    currencies), seen in the last `window_days`, and missing from this read
    (`batch_external_ids`, everything the collector returned). Without a
    seller, the same km, and seen at most `unsellered_hours` before `row`
    or under the same title: private sellers round their km. On top of it
    the same plate on Grupo Randazzo, and the same first photo on Autocity
    and Car One when both have one. A row without make, model, year, 1.000
    km or a full price never reappears: too many cars look alike.
    Returns {id, price, currency, price_usd}, or None."""
    if (not (row.get("make") and row.get("model") and row.get("year")) or (row.get("mileage_km") or 0) < 1000
            or row.get("price_partial") or not row.get("price")):
        return None
    images = row.get("images") or []
    found = await (await cx.execute(
        "SELECT o.id, o.price, o.currency, o.price_usd "
        "  FROM listings o "
        " WHERE o.source = %(source)s AND o.id <> %(id)s AND NOT o.external_id = ANY(%(batch)s::text[]) "
        "   AND lower(o.make) = lower(%(make)s) AND lower(o.model) = lower(%(model)s) AND o.year = %(year)s "
        "   AND lower(o.seller_name) IS NOT DISTINCT FROM lower(%(seller)s::text) "
        "   AND CASE WHEN o.seller_name IS NULL "
        "            THEN o.mileage_km = %(km)s::int "
        "                 AND (o.last_seen_at >= coalesce(%(seen)s::timestamptz, now()) "
        "                                        - make_interval(hours => %(hours)s) "
        f"                     OR {_TITLE.format('o.title')} = {_TITLE.format('%(title)s::text')}) "
        "            ELSE abs(o.mileage_km - %(km)s::int) <= %(km_tol)s END "
        "   AND (o.trim IS NULL OR %(trim)s::text IS NULL OR lower(o.trim) = lower(%(trim)s::text) "
        "        OR starts_with(lower(o.trim), lower(%(trim)s::text) || ' ') "
        "        OR starts_with(lower(%(trim)s::text), lower(o.trim) || ' ')) "
        "   AND (o.transmission IS NULL OR %(gearbox)s::text IS NULL "
        "        OR lower(o.transmission) = lower(%(gearbox)s::text)) "
        "   AND NOT o.price_partial "
        "   AND o.last_seen_at >= now() - make_interval(days => %(window)s) "
        "   AND CASE WHEN o.currency = %(currency)s::text "
        "            THEN o.price > 0 AND abs(o.price - %(price)s::numeric) <= o.price * %(tol)s::numeric / 100 "
        "            ELSE o.price_usd > 0 "
        "                 AND abs(o.price_usd - %(price_usd)s::numeric) <= o.price_usd * %(tol)s::numeric / 100 END "
        "   AND (o.source <> 'gruporandazzo' "
        "        OR split_part(o.external_id, '_', 1) = split_part(%(external_id)s, '_', 1)) "
        "   AND (o.source NOT IN ('autocity', 'carone') OR o.images->>0 IS NULL OR %(image)s::text IS NULL "
        "        OR o.images->>0 = %(image)s::text) "
        " ORDER BY o.last_seen_at DESC, o.id DESC LIMIT 1",
        {"source": row["source"], "id": row["id"], "batch": list(batch_external_ids),
         "make": row["make"], "model": row["model"], "year": row["year"], "seller": row.get("seller_name"),
         "km": row["mileage_km"], "km_tol": km_tol, "trim": row.get("trim"), "gearbox": row.get("transmission"),
         "seen": row.get("first_seen_at"), "hours": unsellered_hours, "title": row.get("title"),
         "window": window_days, "currency": row.get("currency"), "price": row["price"],
         "price_usd": row.get("price_usd"), "tol": price_tol_pct, "external_id": row["external_id"],
         "image": images[0] if images and isinstance(images[0], str) else None})).fetchone()
    return _pythonic(found) if found else None


async def mark_not_news(cx: AsyncConnection, marks: Iterable[tuple[int, dict[str, Any], int | None]]) -> None:
    """pipeline/news.py's marks, (listing_id, attributes, repost_of): the
    attributes (_not_news, _republished) join the listing's, and repost_of
    becomes its probable_repost_of if it has none."""
    marks = list(marks)
    if not marks:
        return
    async with cx.cursor() as cur:
        await cur.executemany(
            "UPDATE listings SET attributes = attributes || %s, "
            "  probable_repost_of = coalesce(probable_repost_of, %s::bigint) WHERE id = %s",
            [(Jsonb(attrs), repost_of, lid) for lid, attrs, repost_of in marks])


async def mark_gone(cx: AsyncConnection, listing_id: int) -> bool:
    """status = 'gone'. True if it was active (so the caller emits listing_gone once)."""
    cur = await cx.execute(
        "UPDATE listings SET status = 'gone', detail_checked_at = now() "
        " WHERE id = %s AND status = 'active'", (listing_id,))
    return cur.rowcount > 0


async def unseen_for(cx: AsyncConnection, listing_id: int, hours: int) -> bool:
    """True if no crawl has seen the listing in the last `hours`."""
    row = await (await cx.execute(
        "SELECT last_seen_at < now() - make_interval(hours => %s) AS unseen FROM listings WHERE id = %s",
        (hours, listing_id))).fetchone()
    return bool(row and row["unseen"])


NOT_VEHICLE_REASON = "no es un auto"


async def mark_not_vehicle(cx: AsyncConnection, marks: list[tuple[int, str]]) -> int:
    """Listings that turned out to be a part or an accessory
    (normalization/not_vehicle.py), as (id, reason): ended without an event
    (status 'gone'), their price out of every comparable and market stat
    (price_partial, as a down payment's), attributes._not_vehicle saying why,
    and their matches deleted (notifications keep theirs, match_id null), so
    no search shows them again, as well as their expired_search_matches rows,
    so no count email counts them. Returns how many matches went."""
    if not marks:
        return 0
    async with cx.cursor() as cur:
        await cur.executemany(
            "UPDATE listings SET status = 'gone', price_partial = true, "
            "       price_partial_reason = %s || ': ' || %s, "
            "       attributes = attributes || jsonb_build_object('_not_vehicle', "
            "                    jsonb_build_object('reason', %s::text, 'at', now())) "
            " WHERE id = %s",
            [(NOT_VEHICLE_REASON, reason, reason, lid) for lid, reason in marks])
    ids = [lid for lid, _ in marks]
    # Nor does the count after expiry (2.5): «aparecieron N autos» counts cars.
    await cx.execute("DELETE FROM expired_search_matches WHERE listing_id = ANY(%s)", (ids,))
    cur = await cx.execute("DELETE FROM matches WHERE listing_id = ANY(%s)", (ids,))
    return cur.rowcount


async def stored_description(listing_id: int) -> dict[str, Any] | None:
    """The description and its facts as stored, to reuse the LLM's reading of the same text."""
    async with connection() as cx:
        return await (await cx.execute(
            "SELECT description, description_facts FROM listings WHERE id = %s",
            (listing_id,))).fetchone()


async def reserve_description_run(listing_id: int, input_hash: str, daily_cap: int) -> int | None:
    """Atomic rolling-24h budget, shared across sources/passes; failed attempts also count.

    At most one attempt for the same listing/text/version in 24h. The transaction
    ends before network I/O; the reservation remains counted if a process dies.
    Every worker waits on the lock, so it only covers the ledger's indexed reads
    (no scan of listings).
    """
    if daily_cap <= 0:
        return None
    async with connection() as cx:
        async with cx.transaction():
            await cx.execute("SELECT pg_advisory_xact_lock(7060141200)")
            count = await (await cx.execute(
                "SELECT count(*) AS n FROM description_llm_runs "
                "WHERE started_at > now() - interval '1 day'")).fetchone()
            if int(count["n"]) >= daily_cap:
                return None
            duplicate = await (await cx.execute(
                "SELECT id FROM description_llm_runs WHERE listing_id = %s AND input_hash = %s "
                "AND started_at > now() - interval '1 day' LIMIT 1", (listing_id, input_hash))).fetchone()
            if duplicate:
                return None
            run = await (await cx.execute(
                "INSERT INTO description_llm_runs (listing_id, input_hash) VALUES (%s, %s) RETURNING id",
                (listing_id, input_hash))).fetchone()
            return int(run["id"])


# Whether description_llm_runs has input_tokens/output_tokens (migration 20270117120200).
# A True is kept for the process; a False is asked again after _TOKENS_RECHECK_SECONDS, so a
# worker started before the migration starts writing tokens without a restart.
_has_llm_tokens: bool | None = None
_llm_tokens_checked_at: float = 0.0
_TOKENS_RECHECK_SECONDS = 600.0


async def _llm_token_columns(cx: AsyncConnection) -> bool:
    global _has_llm_tokens, _llm_tokens_checked_at
    if _has_llm_tokens is None or (not _has_llm_tokens
                                   and time.monotonic() - _llm_tokens_checked_at >= _TOKENS_RECHECK_SECONDS):
        row = await (await cx.execute(
            "SELECT count(*) = 2 AS ok FROM information_schema.columns WHERE table_schema = 'public' "
            "  AND table_name = 'description_llm_runs' "
            "  AND column_name IN ('input_tokens', 'output_tokens')")).fetchone()
        _has_llm_tokens = bool(row["ok"])
        _llm_tokens_checked_at = time.monotonic()
    return _has_llm_tokens


async def finish_description_run(run_id: int, *, error: str | None, input_tokens: int | None = None,
                                 output_tokens: int | None = None) -> None:
    """Close a reservation; the tokens the provider reported go with it, when it did and the columns exist."""
    async with connection() as cx:
        if (input_tokens is not None or output_tokens is not None) and await _llm_token_columns(cx):
            await cx.execute(
                "UPDATE description_llm_runs SET completed_at = now(), error = %s, "
                "       input_tokens = %s, output_tokens = %s WHERE id = %s",
                (error, input_tokens, output_tokens, run_id))
            return
        await cx.execute("UPDATE description_llm_runs SET completed_at = now(), error = %s WHERE id = %s",
                         (error, run_id))


async def description_attempts_left(daily_cap: int) -> int:
    """Attempts the rolling 24 h ledger still allows under `daily_cap` (0 when spent)."""
    async with connection() as cx:
        row = await (await cx.execute(
            "SELECT count(*) AS n FROM description_llm_runs WHERE started_at > now() - interval '1 day'")).fetchone()
    return max(int(daily_cap) - int(row["n"]), 0)


# Failed attempts at one listing in a week after which the read pass leaves it alone.
_MAX_READ_FAILURES = 3


async def unread_description_queue(*, limit: int, version: int) -> list[int]:
    """Ids of the active listings with a description and no current LLM reading
    (source 'llm' of this `version`), whom somebody can see: an agency's car
    (dealer_id) or one that matches a search with access in force
    (search_access_active, through the `live` CTE). The detail page is not
    needed, the stored text is read (pipeline/description_reads.py;
    description_rows gives the rows). Order:

      1. a partial price (an anticipo or a cuota): the reading gives the total;
      2. an agency's car;
      3. the newest first.

    It starts from the candidates (matches of live searches plus the agencies'
    cars), not from every active listing: the other way scans them all.
    Left out: the listings the ledger already holds an attempt for in the last
    day (the same attempt can't repeat, and a failure would sit at the head of
    the queue), and the ones that failed _MAX_READ_FAILURES times this week.
    The exact check (same title and text hash, a description of spaces only)
    is the pass's and DescriptionLLM.refine's."""
    async with connection() as cx:
        return [r["id"] for r in await (await cx.execute(
            "WITH live AS MATERIALIZED (SELECT id FROM search_profiles WHERE public.search_access_active(id)), "
            "cand AS MATERIALIZED ("
            "  SELECT m.listing_id AS id FROM matches m JOIN live ON live.id = m.search_profile_id "
            "  UNION "
            "  SELECT id FROM listings WHERE dealer_id IS NOT NULL AND status = 'active') "
            "SELECT l.id FROM cand JOIN listings l ON l.id = cand.id "
            " WHERE l.status = 'active' AND l.description IS NOT NULL AND octet_length(l.description) > 0 "
            "   AND NOT (coalesce(l.description_facts->>'source', '') = 'llm' "
            "            AND coalesce(l.description_facts->>'v', '') = %(version)s) "
            "   AND NOT EXISTS (SELECT 1 FROM description_llm_runs r WHERE r.listing_id = l.id "
            "                    AND r.started_at > now() - interval '1 day') "
            "   AND (SELECT count(*) FROM description_llm_runs r WHERE r.listing_id = l.id "
            "         AND r.error IS NOT NULL AND r.started_at > now() - interval '7 days') < %(max_failures)s "
            " ORDER BY coalesce(l.price_partial, false) DESC, (l.dealer_id IS NOT NULL) DESC, "
            "          l.first_seen_at DESC, l.id DESC "
            " LIMIT %(limit)s",
            {"version": str(version), "max_failures": _MAX_READ_FAILURES, "limit": limit})).fetchall()]


async def description_rows(ids: list[int]) -> list[dict]:
    """The full rows of `ids`, in that order."""
    if not ids:
        return []
    async with connection() as cx:
        found = {r["id"]: _pythonic(dict(r)) for r in await (await cx.execute(
            "SELECT * FROM listings WHERE id = ANY(%s)", (ids,))).fetchall()}
    return [found[i] for i in ids if i in found]


async def mark_detail_checked(listing_ids: Iterable[int]) -> None:
    ids = list(listing_ids)
    if ids:
        async with connection() as cx:
            await cx.execute("UPDATE listings SET detail_checked_at = now() WHERE id = ANY(%s)", (ids,))


# PAR-02 resto: the shown duplicate pairs of a listing whose other side is
# still active, best first (closest photos, then closest price), for the
# duplicate red flags (intelligence/red_flags.duplicate_flags).
MAX_DUPLICATES = 10
# Agencias (spec §2, point 6): with the dealer schema, a pair whose other
# listing is a hidden dealer's car is left out (a synced listing reserved or
# sold stops showing in other listings' flags). Without dealer rows, the same
# pairs as before.
_DUPLICATES_TEMPLATE = """
  LEFT JOIN LATERAL (
    SELECT jsonb_agg(jsonb_build_object('other_id', p.other_id, 'kind', p.kind, 'source', p.source,
                                        'source_name', p.source_name, 'url', p.url, 'distance', p.photo_distance,
                                        'reason', p.reason)
                     ORDER BY p.rank) AS pairs
      FROM (SELECT d.other_id, d.kind, d.photo_distance, d.evidence ->> 'reason' AS reason, o.source, s.name AS source_name, o.url,
                   row_number() OVER (ORDER BY d.photo_distance NULLS LAST,
                                               abs(o.price_usd - l.price_usd) NULLS LAST, d.other_id) AS rank
              FROM listing_duplicates d
              JOIN listings o ON o.id = d.other_id AND o.status = 'active'{dealer}
              LEFT JOIN sources s ON s.id = o.source
             WHERE d.listing_id = l.id AND d.shown
             ORDER BY rank LIMIT {limit}) p) dup ON true
"""
_DUPLICATES = _DUPLICATES_TEMPLATE.format(dealer="", limit=MAX_DUPLICATES)
_DUPLICATES_DEALERS = _DUPLICATES_TEMPLATE.format(dealer=f" AND {dealers_repo.visible('o')}", limit=MAX_DUPLICATES)
# Whether listing_duplicates exists (migration 20261203120000), asked once per
# process: a worker deployed before the migration scores without duplicates.
_has_duplicates: bool | None = None


async def duplicates_table(cx: AsyncConnection) -> bool:
    global _has_duplicates
    if _has_duplicates is None:
        row = await (await cx.execute(
            "SELECT to_regclass('public.listing_duplicates') IS NOT NULL AS ok")).fetchone()
        _has_duplicates = bool(row["ok"])
    return _has_duplicates


async def rows_for_scoring(cx: AsyncConnection, ids: Iterable[int]) -> dict[int, dict[str, Any]]:
    """Listings by id as intelligence/ reads them, with the catalog's
    timing_belt for their model (red flag no_timing_belt, sección 6.5), its
    spelling of the model (catalog_model, PRO-01's ready-to-send message) and
    (PAR-02 resto) risk_duplicates: the shown duplicate pairs, best first.
    Agencias (spec §4.3): the dealer's name, whether it is approved and
    active, which intelligence/dealer.py reads for the send gate and the label."""
    ids = list(dict.fromkeys(ids))
    if not ids:
        return {}
    dup = await duplicates_table(cx)
    dealers = await dealers_repo.schema_ready(cx)
    rows = await (await cx.execute(
        "SELECT l.*, vc.timing_belt, vc.model AS catalog_model"
        + (", coalesce(dup.pairs, '[]'::jsonb) AS risk_duplicates" if dup else ", '[]'::jsonb AS risk_duplicates")
        + (", dd.name AS dealer_name, dd.approved_at IS NOT NULL AS dealer_approved, "
           "  coalesce(dd.status = 'active', false) AS dealer_active" if dealers else "")
        + " FROM listings l "
        "  LEFT JOIN vehicle_catalog vc ON lower(vc.make) = lower(l.make) "
        "        AND lower(vc.model) = lower(l.model) AND vc.trim IS NULL "
        + (" LEFT JOIN dealers dd ON dd.id = l.dealer_id " if dealers else "")
        + ((_DUPLICATES_DEALERS if dealers else _DUPLICATES) if dup else "")
        + " WHERE l.id = ANY(%s)", (ids,))).fetchall()
    return {r["id"]: _pythonic(r) for r in rows}


# A stored listing a later complete read of its whole stock no longer saw, on
# a source of comparables.confirm_sources (public.listing_unconfirmed, as
# comparable_listings asks it): it left the source.
_UNCONFIRMED = (
    "(c.confirm_sources ? l.source AND EXISTS (SELECT 1 FROM public.listing_unconfirmed("
    "   l.source, l.make, l.model, l.year, l.mileage_km, greatest(l.last_seen_at, l.last_full_seen_at), "
    "   c.confirm_sources, c.grace)))")
_CONFIRM_CONFIG = (
    "(SELECT coalesce(v.value->'confirm_sources', '[]'::jsonb) AS confirm_sources, "
    "        coalesce((v.value->>'confirm_grace_hours')::numeric, 36) * interval '1 hour' AS grace "
    "   FROM (SELECT 1) one LEFT JOIN app_config v ON v.key = 'comparables') c")


async def recent_active(make: str | None, model: str | None, *, days: int,
                        sources: list[str] | None = None, confirmed: bool = False) -> list[dict]:
    """Active listings of a make/model seen in the last `days` (rematch, sección 5.7).

    `confirmed` (the rematch with config.STOCK_READ): seen by a run or by a
    read of the whole stock (last_full_seen_at, which Mercado Libre's
    48-hour read moves on what "Publicados hoy" never reads again), and not
    one such a read no longer saw (_UNCONFIRMED): the stock the model has
    now, whenever it was published, without the ads that left the source."""
    # Agencias (spec §2, point 4): a hidden dealer's car is never rematched.
    hidden = f" AND {dealers_repo.visible('l')}" if await dealers_repo.ready() else ""
    if confirmed:
        sql = (f"SELECT l.* FROM listings l CROSS JOIN {_CONFIRM_CONFIG} WHERE l.status = 'active' "
               "   AND greatest(l.last_seen_at, l.last_full_seen_at) >= now() - make_interval(days => %s) "
               "   AND lower(l.make) IS NOT DISTINCT FROM lower(%s)")
        params: list[Any] = [days, make]
        if model:
            sql += " AND lower(l.model) = lower(%s)"
            params.append(model)
        if sources:
            sql += " AND l.source = ANY(%s)"
            params.append(sources)
        sql += f" AND NOT {_UNCONFIRMED}" + hidden
        async with connection() as cx:
            rows = await (await cx.execute(sql + " ORDER BY l.first_seen_at DESC", params)).fetchall()
        return [_pythonic(r) for r in rows]
    sql = ("SELECT l.* FROM listings l WHERE l.status = 'active' "
           "   AND l.last_seen_at >= now() - make_interval(days => %s) "
           "   AND lower(l.make) IS NOT DISTINCT FROM lower(%s)")
    params = [days, make]
    if model:
        sql += " AND lower(l.model) = lower(%s)"
        params.append(model)
    if sources:
        sql += " AND l.source = ANY(%s)"
        params.append(sources)
    sql += hidden
    async with connection() as cx:
        rows = await (await cx.execute(sql + " ORDER BY l.first_seen_at DESC", params)).fetchall()
    return [_pythonic(r) for r in rows]


async def recent_active_by_body(body_types: list[str], *, days: int, sources: list[str] | None = None,
                                year_min: int | None = None, year_max: int | None = None,
                                km_max: int | None = None, price_max: float | None = None,
                                currency: str = "USD", fx_rate: float | None = None) -> list[dict]:
    """Active listings of these body types seen in the last `days`, for the
    rematch of a search without a model (docs/CARROCERIA.md), on
    listings_body_type_active_idx. A body type has thousands of listings and
    scoring each costs a comparables() call, so what intelligence/matching.py
    would discard is left out here: a year outside [year_min, year_max], km
    above km_max, a price above `price_max` (in `currency`, converted the way
    matching.price_in does with `fx_rate`) and partial prices, like
    preview_search: scoring excludes those from every match (a batch never
    matches them either, intelligence/scoring.py). Unknown values pass."""
    async with connection() as cx:
        hidden = f" AND {dealers_repo.visible('l')}" if await dealers_repo.schema_ready(cx) else ""
        rows = await (await cx.execute(
            "SELECT l.* FROM listings l CROSS JOIN LATERAL (SELECT CASE "
            "    WHEN l.price IS NULL OR l.price <= 0 THEN NULL "
            "    WHEN coalesce(nullif(upper(l.currency), ''), %(currency)s) = %(currency)s THEN l.price "
            "    WHEN %(currency)s = 'USD' THEN coalesce(nullif(l.price_usd, 0), l.price / %(fx)s::numeric) "
            "    ELSE l.price * %(fx)s::numeric END AS value) p "
            " WHERE l.status = 'active' AND l.body_type = ANY(%(body_types)s) "
            "   AND l.last_seen_at >= now() - make_interval(days => %(days)s) "
            "   AND NOT l.price_partial "
            "   AND (%(sources)s::text[] IS NULL OR l.source = ANY(%(sources)s)) "
            "   AND (%(year_min)s::int IS NULL OR l.year IS NULL OR l.year >= %(year_min)s) "
            "   AND (%(year_max)s::int IS NULL OR l.year IS NULL OR l.year <= %(year_max)s) "
            "   AND (%(km_max)s::int IS NULL OR l.mileage_km IS NULL OR l.mileage_km <= %(km_max)s) "
            "   AND (%(price_max)s::numeric IS NULL OR p.value IS NULL OR p.value <= %(price_max)s) "
            + hidden + " ORDER BY l.first_seen_at DESC",
            {"body_types": list(body_types), "days": days, "sources": list(sources) if sources else None,
             "year_min": year_min, "year_max": year_max, "km_max": km_max, "price_max": price_max,
             "currency": currency.upper(), "fx": fx_rate})).fetchall()
    return [_pythonic(r) for r in rows]


# Failed detail fetches are retried after this long, not on every pass.
_DETAIL_RETRY = "6 hours"


# A listing only a target's reference year band brought (pipeline/crawl.py,
# crawl_targets.query.year_band): its year one past the searches' own, on
# the target's source. Facebook targets never read the band.
_BAND_ROW = (
    "EXISTS (SELECT 1 FROM crawl_targets t "
    "         WHERE t.active AND t.body_type IS NULL AND t.source = l.source AND t.query ? 'year_band' "
    "           AND lower(t.make) = lower(l.make) AND lower(t.model) = lower(l.model) "
    "           AND ((l.year < (t.query->>'year_min')::numeric "
    "                 AND l.year >= (t.query->>'year_min')::numeric - (t.query->>'year_band')::numeric) "
    "             OR (l.year > (t.query->>'year_max')::numeric "
    "                 AND l.year <= (t.query->>'year_max')::numeric + (t.query->>'year_band')::numeric)))")


async def enrichment_queue(*, per_source: int, max_age_days: int) -> list[dict]:
    """Listings to read the detail page of (sección 5.5), per source newest
    first: the ones with a live (non-backfill) match, then backfill matches,
    then listings without a match whose published price looks partial (an
    anticipo or a cuota): only their description can give the total that
    would let them match, and the reference band's (_BAND_ROW) without a
    transmission, which comparables() needs at its finer levels. Those last
    two never take a listing a stock read stored (attributes._not_news
    'stock', pipeline/crawl.py stock_reads): old stock costs a detail page
    only once a search matches it, as any other listing. `band` is
    true for those last ones when nothing else queued them: pipeline/enrich.py
    reads them without the LLM, since only the version and the transmission
    are wanted, and they never take its daily budget."""
    async with connection() as cx:
        return await (await cx.execute(
            LIVE_SEARCHES + "SELECT * FROM ("
            "  SELECT l.id, l.source, l.external_id, l.url, l.make, l.model, "
            "         count(m.listing_id) = 0 AND NOT l.price_partial AS band, "
            "         row_number() OVER (PARTITION BY l.source "
            "           ORDER BY coalesce(bool_or(NOT m.is_backfill), false) DESC, "
            "                    count(m.listing_id) > 0 DESC, l.first_seen_at DESC) AS n "
            "    FROM listings l LEFT JOIN (matches m JOIN live ON live.id = m.search_profile_id) ON m.listing_id = l.id "
            "   WHERE l.enriched_at IS NULL AND l.status = 'active' "
            "     AND l.last_seen_at >= now() - make_interval(days => %s) "
            f"    AND (l.detail_checked_at IS NULL OR l.detail_checked_at < now() - interval '{_DETAIL_RETRY}') "
            "   GROUP BY l.id "
            "  HAVING count(m.listing_id) > 0 "
            "     OR (l.attributes->'_not_news'->>'reason' IS DISTINCT FROM 'stock' AND (l.price_partial "
            f"     OR (l.transmission IS NULL AND l.year IS NOT NULL AND {_BAND_ROW})))) q "
            "WHERE n <= %s ORDER BY source, n",
            (max_age_days, per_source))).fetchall()


async def watchlist_queue(*, min_hours_between_checks: int = 20) -> list[dict]:
    """Saved or followed listings still active and not checked in the last day (sección 5.6)."""
    async with connection() as cx:
        return await (await cx.execute(
            "SELECT l.id, l.source, l.external_id, l.url, l.make, l.model, l.published_at, "
            "       l.first_seen_at "
            "  FROM listings l "
            " WHERE l.status = 'active' "
            "   AND (l.detail_checked_at IS NULL "
            "        OR l.detail_checked_at < now() - make_interval(hours => %s)) "
            "   AND EXISTS (SELECT 1 FROM user_listing_interactions i "
            "                WHERE i.listing_id = l.id AND public.commercial_access_active(i.user_id) "
            "                  AND (i.saved OR i.status IN "
            "                      ('interested', 'contacted', 'visit_scheduled'))) "
            " ORDER BY l.source, l.detail_checked_at NULLS FIRST, l.id",
            (min_hours_between_checks,))).fetchall()


async def matched_recheck_queue(*, unseen_hours: int, recheck_hours: int, max_age_days: int,
                                per_source: int | Mapping[str, int], backoff_max_hours: int = 72,
                                prefer_unseen: tuple[int, int] = (24, 120)) -> list[dict]:
    """Active listings with a match (above 'low') in a live, enabled search
    that the crawl stopped seeing: past the pages a search reads, only their
    detail page tells a price drop or the end of the ad (sección 5.6;
    docs/PLAN_DELISTADOS.md, B). enrichment_queue takes the never enriched.

    `per_source`: how many per source, one number for all or a map by
    source with a 'default' ({"mercadolibre": 150, "facebook": 5,
    "default": 40}). Per source, what the users have most in view first:

      * 8 a match of level high (the opportunities);
      * 4 a search of a user who pays (Pase or Pro; admins count);
      * 2 the car waits in a digest not sent yet;
      * 1 unseen between `prefer_unseen` hours (24 to 120): likely over by
        then, and still on the user's panel;

    then the one checked longest ago. A car each check finds alive while the
    searches still don't show it waits longer each time (alive_unseen_checks):
    recheck_hours, twice that, four times, up to `backoff_max_hours`."""
    limits = per_source if isinstance(per_source, Mapping) else {"default": int(per_source)}
    async with connection() as cx:
        alive = await alive_columns(cx)
        wait = ("least(%(recheck)s * power(2, greatest(l.alive_unseen_checks, 1) - 1), "
                "      greatest(%(backoff_max)s, %(recheck)s))::int" if alive else "%(recheck)s")
        return await (await cx.execute(
            LIVE_SEARCHES + ", cand AS ("
            "  SELECT l.id, l.source, l.external_id, l.url, l.make, l.model, l.published_at, "
            "         l.first_seen_at, l.detail_checked_at, l.last_seen_at, "
            "         bool_or(m.level = 'high') AS high, "
            "         bool_or(p.role = 'admin' OR (p.plan <> 'free' "
            "                 AND (p.plan_expires_at IS NULL OR p.plan_expires_at > now()))) AS paid "
            "    FROM listings l "
            "    JOIN matches m ON m.listing_id = l.id AND m.level <> 'low' "
            "    JOIN live ON live.id = m.search_profile_id "
            "    JOIN search_profiles sp ON sp.id = m.search_profile_id AND sp.enabled "
            "    JOIN profiles p ON p.id = sp.user_id "
            "   WHERE l.status = 'active' AND l.enriched_at IS NOT NULL "
            "     AND l.last_seen_at < now() - make_interval(hours => %(unseen)s) "
            "     AND (l.detail_checked_at IS NULL "
            f"         OR l.detail_checked_at < now() - make_interval(hours => {wait})) "
            "     AND l.first_seen_at >= now() - make_interval(days => %(max_age)s) "
            "   GROUP BY l.id) "
            "SELECT * FROM ("
            "  SELECT c.*, pr.priority, row_number() OVER (PARTITION BY c.source "
            "           ORDER BY pr.priority DESC, c.detail_checked_at NULLS FIRST, c.id) AS n "
            "    FROM cand c CROSS JOIN LATERAL (SELECT "
            "           8 * c.high::int + 4 * c.paid::int "
            "         + 2 * (EXISTS (SELECT 1 FROM notifications d WHERE d.listing_id = c.id "
            "                          AND d.status = 'digest' AND d.digested_in IS NULL))::int "
            "         + (c.last_seen_at BETWEEN now() - make_interval(hours => %(band_hi)s) "
            "                               AND now() - make_interval(hours => %(band_lo)s))::int AS priority) pr) q "
            "WHERE n <= coalesce((%(limits)s::jsonb ->> source)::int, (%(limits)s::jsonb ->> 'default')::int, 0) "
            "ORDER BY source, n",
            {"unseen": unseen_hours, "recheck": recheck_hours, "backoff_max": backoff_max_hours,
             "max_age": max_age_days, "band_lo": prefer_unseen[0], "band_hi": prefer_unseen[1],
             "limits": Jsonb({str(k): int(v) for k, v in limits.items()})})).fetchall()


async def presend_stale(ids: Iterable[int], *, max_age_hours: float,
                        sources: list[str] | None = None) -> list[dict]:
    """Of these listings, the active ones without a sign of life in
    `max_age_hours` (alive_checked_at, or last_seen_at before migration
    20270116120000) and no detail check in that time either (one that failed
    a moment ago isn't tried again on every dispatch): the pre-send check
    (notifications/dispatch.py) reads their page before an alert goes out."""
    ids = list(dict.fromkeys(i for i in ids if i is not None))
    if not ids:
        return []
    async with connection() as cx:
        alive = "coalesce(l.alive_checked_at, l.last_seen_at)" if await alive_columns(cx) else "l.last_seen_at"
        return await (await cx.execute(
            "SELECT l.id, l.source, l.external_id, l.url, l.make, l.model FROM listings l "
            " WHERE l.id = ANY(%(ids)s) AND l.status = 'active' "
            f"  AND {alive} < now() - make_interval(secs => %(age)s * 3600) "
            "   AND (l.detail_checked_at IS NULL "
            "        OR l.detail_checked_at < now() - make_interval(secs => %(age)s * 3600)) "
            "   AND (%(sources)s::text[] IS NULL OR l.source = ANY(%(sources)s)) "
            " ORDER BY l.source, l.id",
            {"ids": ids, "age": float(max_age_hours), "sources": list(sources) if sources else None})).fetchall()
