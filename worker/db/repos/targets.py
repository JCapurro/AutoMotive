"""crawl_targets and the source cadence they run on (sección 5.1).

A `count_only` target (only searches whose access ended, 2.5) runs once a day
at most, and as soon as an active search joins it, it runs at the source's
cadence again, starting right away. A target by body type (docs/CARROCERIA.md)
runs at its own cadence, query.interval_seconds (app_config.body_type_targets)."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable

from psycopg.types.json import Jsonb

from db.pool import connection
from db.repos.profiles import LIVE_SEARCHES

# 2.5: a model only searches with ended access want is crawled once a day.
COUNT_ONLY_INTERVAL_SECONDS = 86_400

# Whether search profile `sp` wants crawl target `t`, for the three shapes of
# pipeline/crawl.py: an inventory target (no make, model or body type) serves
# every search, a model target the searches of its make/model, and a target by
# body type the searches without a model that want it. A target by body type
# also has make and model null: without `t.body_type IS NULL` any model-less
# search would want every one of them. tools/platform_health.py uses it too.
PROFILE_WANTS_TARGET = (
    "((t.query->>'inventory' = 'true' AND t.make IS NULL AND t.model IS NULL AND t.body_type IS NULL)"
    "  OR (t.body_type IS NULL AND lower(sp.filters->>'make') IS NOT DISTINCT FROM lower(t.make)"
    "      AND lower(sp.filters->>'model') IS NOT DISTINCT FROM lower(t.model))"
    "  OR (t.body_type IS NOT NULL AND public.search_is_model_less(sp.filters)"
    "      AND sp.filters->'body_types' ? t.body_type))"
    " AND (NOT sp.filters ? 'sources' OR sp.filters->'sources' ? t.source)")

# The cadence of a target: its own (a target by body type) or its source's.
INTERVAL_SECONDS = "coalesce((t.query->>'interval_seconds')::int, s.crawl_interval_seconds)"


async def enabled_sources() -> dict[str, dict[str, Any]]:
    async with connection() as cx:
        rows = await (await cx.execute(
            "SELECT id, crawl_interval_seconds, detail_interval_seconds, priority "
            "  FROM sources WHERE enabled ORDER BY priority, id")).fetchall()
    return {r["id"]: r for r in rows}


# sync_targets: the spec (excluded) brings a new value of `key` its target
# (crawl_targets) didn't have.
_CHANGED = ("(excluded.query ? '{0}' AND "
            " crawl_targets.query->'{0}' IS DISTINCT FROM excluded.query->'{0}')")
_POLICY_CHANGED = _CHANGED.format("publication_policy")
_COVERAGE_CHANGED = _CHANGED.format("coverage")
# A target inactive this long comes back as from scratch (sync_targets). Its
# deactivation is its last update; a shorter pause changes nothing.
REACTIVATION_IDLE_SECONDS = 86_400
_IDLE = ("(NOT crawl_targets.active "
         " AND crawl_targets.updated_at < now() - make_interval(secs => %(idle)s))")
# What a target's last complete read covered (finish_target): query._read of
# a target by model, query._covers of one reading a whole stock, and
# query._stock what its last complete stock read stored, with _stock_tried
# when one last ended partial (set_stock, pipeline/crawl.py stock_reads).
_LAST_READ_KEYS = "ARRAY['_read', '_covers', '_stock', '_stock_tried']"
_LAST_READ = ("jsonb_strip_nulls(jsonb_build_object('_read', crawl_targets.query->'_read', "
              "                                     '_covers', crawl_targets.query->'_covers', "
              "                                     '_stock', crawl_targets.query->'_stock', "
              "                                     '_stock_tried', crawl_targets.query->'_stock_tried'))")


async def sync_targets(specs: Iterable[Any], *, undated: Iterable[str] = (),
                       keep_count_only: bool = False) -> None:
    """Make crawl_targets mirror `specs` (pipeline.crawl.TargetSpec): upsert the
    wanted ones and deactivate the rest. One UPDATE decides what a change of
    spec does to a target:
      - a new publication policy resets bootstrap once and empties Facebook's
        date memory (its window goes back to 30 days, collectors/_recency.py);
      - a new coverage (the collector's COVERAGE_VERSION: it reads more of the
        source now) resets bootstrap once too, and empties the date memory of
        a target that reads by publication date;
      - a target back after REACTIVATION_IDLE_SECONDS inactive forgets its
        last read, and on an `undated` source (pipeline/news.py
        UNDATED_SOURCES) starts its bootstrap over: the stock it finds was
        listed while nobody read it. A shorter pause (a search paused for a
        moment, a tick without the counted searches) changes nothing;
      - any other edit (a wider or narrower query, query.year_band) keeps both.
    query._read and query._covers, what the target's last complete read
    covered (finish_target), and query._stock/_stock_tried (set_stock) stay
    but for that reactivation; a target whose spec only lacks them isn't
    rewritten. A count-only target that gets an
    active search is due at once.
    `keep_count_only`: the counted searches couldn't be read (scheduler.tick),
    so the count-only targets missing from `specs` stay active.

    Whatever else comes to reset first_run_done of a Facebook target must
    empty prefilter_rejected in the same UPDATE: its date memory holds only
    while the window's start never moves back, and a reset takes it back to
    30 days."""
    specs = list(specs)
    async with connection() as cx:
        await cx.execute("CREATE TEMP TABLE wanted (source text, make text, model text, body_type text, "
                         "  query jsonb) ON COMMIT DROP")
        if specs:
            async with cx.cursor() as cur:
                await cur.executemany(
                    "INSERT INTO wanted VALUES (%s, %s, %s, %s, %s)",
                    [(s.source, s.make, s.model, getattr(s, "body_type", None), Jsonb(s.query))
                     for s in specs])
        await cx.execute(
            "INSERT INTO crawl_targets (source, make, model, body_type, query, active) "
            "SELECT source, make, model, body_type, query, true FROM wanted "
            "ON CONFLICT (source, make, model, body_type) DO UPDATE SET "
            f"   query = CASE WHEN NOT {_IDLE} THEN excluded.query || {_LAST_READ} "
            "     ELSE excluded.query END, active = true "
            f" , first_run_done = CASE WHEN {_POLICY_CHANGED} OR {_COVERAGE_CHANGED} "
            f"     OR ({_IDLE} AND excluded.source = ANY(%(undated)s)) "
            "     THEN false ELSE crawl_targets.first_run_done END "
            f" , next_run_at = CASE WHEN {_POLICY_CHANGED} "
            "     OR (crawl_targets.query ? 'count_only' AND NOT excluded.query ? 'count_only') "
            "     THEN NULL ELSE crawl_targets.next_run_at END "
            f" , prefilter_rejected = CASE WHEN {_POLICY_CHANGED} "
            f"     OR ({_COVERAGE_CHANGED} AND excluded.query ? 'publication_policy') "
            "     THEN '{}' ELSE crawl_targets.prefilter_rejected END "
            f" WHERE (crawl_targets.query - {_LAST_READ_KEYS}) IS DISTINCT FROM excluded.query "
            "    OR NOT crawl_targets.active",
            {"idle": REACTIVATION_IDLE_SECONDS, "undated": sorted(set(undated))})
        await cx.execute(
            "UPDATE crawl_targets t SET active = false WHERE active "
            "   AND NOT (%s AND t.query ? 'count_only') AND NOT EXISTS ("
            "  SELECT 1 FROM wanted w WHERE w.source = t.source "
            "     AND w.make IS NOT DISTINCT FROM t.make AND w.model IS NOT DISTINCT FROM t.model "
            "     AND w.body_type IS NOT DISTINCT FROM t.body_type)", (keep_count_only,))


async def covering_targets(source: str, *, exclude: int | None = None) -> list[dict[str, Any]]:
    """The active, bootstrapped targets of `source` but `exclude`: what one
    of them covers and hasn't stored yet is new to the source
    (pipeline/news.py _covered). A target by model, by body type
    (docs/CARROCERIA.md) or of the whole source (inventory); not a
    count-only one, whose collector may read less."""
    async with connection() as cx:
        return await (await cx.execute(
            "SELECT id, source, make, model, body_type, query, prefilter_rejected FROM crawl_targets "
            " WHERE source = %s AND id IS DISTINCT FROM %s AND active AND first_run_done "
            "   AND last_run_at IS NOT NULL AND query->>'count_only' IS DISTINCT FROM 'true' ORDER BY id",
            (source, exclude))).fetchall()


async def publication_dates(target: dict[str, Any]) -> dict[str, int]:
    """Reuse stored publication dates, avoiding a detail request on every daily read.
    A target by body type reads at most the last 25 hours (collectors/_recency.py):
    the dates of its body type seen in the last two days.

    A target by model gets its make's: a search by text also brings models
    with a longer name (Gol → Gol Trend and Golf, Corolla → Corolla Cross),
    and the external ID names the ad. Seen in the last 35 days, which covers
    the widest window: an ad published within it was last seen after that."""
    async with connection() as cx:
        if target.get("body_type"):
            rows = await (await cx.execute(
                "SELECT external_id, published_at FROM listings WHERE source = %s AND body_type = %s "
                "   AND published_at IS NOT NULL AND last_seen_at >= now() - interval '2 days'",
                (target["source"], target["body_type"]))).fetchall()
            return {r["external_id"]: int(r["published_at"].timestamp()) for r in rows}
        # `lower(make) = …` (not IS NOT DISTINCT FROM) so listings_source_make_seen_idx
        # serves it: the other form read every listing of the source from disk.
        make = target.get("make")
        rows = await (await cx.execute(
            "SELECT external_id, published_at FROM listings WHERE source = %s "
            + (" AND lower(make) = lower(%s)" if make is not None else " AND make IS NULL")
            + " AND published_at IS NOT NULL AND last_seen_at >= now() - interval '35 days'",
            (target["source"], make) if make is not None else (target["source"],))).fetchall()
    return {r["external_id"]: int(r["published_at"].timestamp()) for r in rows}


# id_floors: the start of the window its stored ads must cover ...
ID_FLOOR_EDGE_SECONDS = 12 * 3600
# ... with this many of a series' ads before its floor is trusted ...
ID_FLOOR_MIN_EDGE = 20
# ... and before a series with no ad since the cut counts as all older.
ID_FLOOR_MIN_OLD = 100


async def id_floors(source: str, since: int) -> dict[int, int | None]:
    """Per ID series (the number's billions: Mercado Libre numbers its ads in
    increasing series, MLA22… and MLA41… in 2026-11), the lowest number among
    the stored ads published since `since`; None for a series whose stored ads
    are all older. The crawl dates no card below its series' floor
    (mercadolibre._older_by_id); a backtest over 25 days skipped 83-96 % of
    the older ads and missed 0.1 % of the newer ones (2026-11-01).

    A floor counts only with ID_FLOOR_MIN_EDGE of the series' stored ads in
    the window's first ID_FLOOR_EDGE_SECONDS: the ads come in undated and get
    their date later, so after a gap (the worker down, the source paused) the
    lowest dated ad can be from its end, and its floor would skip the gap's
    ads. A series with none since the cut is all older only when another
    series covers that start. Without that, the series isn't there."""
    async with connection() as cx:
        rows = await (await cx.execute(
            "SELECT num / 1000000000 AS series, count(*) AS n, "
            "       count(*) FILTER (WHERE published_at >= to_timestamp(%s)) AS recent, "
            "       count(*) FILTER (WHERE published_at >= to_timestamp(%s) "
            "                          AND published_at < to_timestamp(%s)) AS edge, "
            "       min(num) FILTER (WHERE published_at >= to_timestamp(%s)) AS floor "
            "  FROM (SELECT substring(external_id FROM '[0-9]{7,}')::bigint AS num, published_at "
            "          FROM listings WHERE source = %s AND published_at IS NOT NULL) l "
            " WHERE num IS NOT NULL GROUP BY 1",
            (since, since, since + ID_FLOOR_EDGE_SECONDS, since, source))).fetchall()
    return floors_from(rows)


def floors_from(rows: list[dict[str, Any]]) -> dict[int, int | None]:
    """id_floors from its per-series counts."""
    floors: dict[int, int | None] = {}
    covered = any(r["edge"] >= ID_FLOOR_MIN_EDGE for r in rows)
    for r in rows:
        if r["edge"] >= ID_FLOOR_MIN_EDGE:
            floors[int(r["series"])] = int(r["floor"])
        elif covered and r["recent"] == 0 and r["n"] >= ID_FLOOR_MIN_OLD:
            floors[int(r["series"])] = None
    return floors


# A due target (t, joined to its source s): active, of an enabled source,
# next_run_at come (or never ran), for a search with access (a count-only
# target was derived this tick from the searches 2.5 counts), and not held by
# a worker (claim_next). The query starts with LIVE_SEARCHES.
_DUE = (
    " t.active AND s.enabled AND (t.next_run_at IS NULL OR t.next_run_at <= now()) "
    " AND (t.claimed_until IS NULL OR t.claimed_until < now()) "
    " AND (t.query->>'count_only' = 'true' "
    "  OR EXISTS (SELECT 1 FROM search_profiles sp JOIN live ON live.id = sp.id "
    f"   WHERE {PROFILE_WANTS_TARGET})) ")
_TARGET_COLUMNS = ("t.id, t.source, t.make, t.model, t.body_type, t.query, t.first_run_done, "
                   "t.prefilter_rejected, t.last_run_at, t.last_full_read_at, "
                   f"{INTERVAL_SECONDS} AS crawl_interval_seconds")


async def due_targets() -> list[dict[str, Any]]:
    """The due targets (_DUE). crawl_interval_seconds is the target's cadence."""
    async with connection() as cx:
        return await (await cx.execute(
            LIVE_SEARCHES + f"SELECT {_TARGET_COLUMNS} FROM crawl_targets t JOIN sources s ON s.id = t.source "
            f" WHERE {_DUE} ORDER BY s.priority, t.next_run_at NULLS FIRST, t.id")).fetchall()


async def claim_next(source: str, worker: str, lease_seconds: int) -> dict[str, Any] | None:
    """Take `source`'s next due target for `worker` until now + lease_seconds;
    None when it has none, or while another target of the source is claimed:
    one crawl per source at a time across every worker (one Facebook session,
    one rate limit). The source's advisory lock makes the check and the claim
    one step, so two workers can't both pass it. Another worker skips the
    target until finish_target or the lease ends.

    A target that never ran (or was reset, next_run_at NULL) goes first, then
    the due targets that notify, then the first-run retries and the
    count-only targets, each by when it was due: a long bootstrap scan never
    waits behind them, and they never wait behind it more than one scan
    (Sentra waited ~140 minutes behind Facebook bootstraps, 2026-10-22). A
    first run that is retried stays one until it completes."""
    async with connection() as cx:
        await cx.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"crawl_source:{source}",))
        return await (await cx.execute(
            LIVE_SEARCHES + ", next AS (SELECT t.id FROM crawl_targets t JOIN sources s ON s.id = t.source "
            f"  WHERE t.source = %s AND {_DUE} "
            "    AND NOT EXISTS (SELECT 1 FROM crawl_targets c WHERE c.source = t.source "
            "                    AND c.claimed_until > now()) "
            "  ORDER BY t.next_run_at IS NOT NULL, "
            "    (t.first_run_done AND t.query->>'count_only' IS DISTINCT FROM 'true') DESC, "
            "    t.next_run_at, t.id LIMIT 1 FOR UPDATE OF t SKIP LOCKED) "
            "UPDATE crawl_targets t SET claimed_by = %s, claimed_until = now() + make_interval(secs => %s) "
            "  FROM next, sources s WHERE t.id = next.id AND s.id = t.source "
            f"RETURNING {_TARGET_COLUMNS}",
            (source, worker, lease_seconds))).fetchone()


async def claim_holders(host: str) -> list[str]:
    """The workers ("host:pid") of `host` holding a claim, expired or not."""
    async with connection() as cx:
        rows = await (await cx.execute(
            "SELECT DISTINCT claimed_by FROM crawl_targets WHERE split_part(claimed_by, ':', 1) = %s",
            (host,))).fetchall()
    return [r["claimed_by"] for r in rows]


async def release_claims(workers: Iterable[str]) -> int:
    """Free the targets those (dead) workers held. Returns how many."""
    workers = sorted(set(workers))
    if not workers:
        return 0
    async with connection() as cx:
        cur = await cx.execute(
            "UPDATE crawl_targets SET claimed_by = NULL, claimed_until = NULL WHERE claimed_by = ANY(%s)",
            (workers,))
        return cur.rowcount


async def release_source_claims(source: str, worker: str) -> int:
    """Free what `worker` holds of `source`: a lane whose claim_next or
    finish_target failed mid-way, which may have claimed without hearing back
    (a lost reply, db/pool.py). Only that lane claims for its worker and
    source (pipeline/crawl.py), so nothing it is running is freed. Returns how many."""
    async with connection() as cx:
        cur = await cx.execute(
            "UPDATE crawl_targets SET claimed_by = NULL, claimed_until = NULL "
            "WHERE source = %s AND claimed_by = %s", (source, worker))
        return cur.rowcount


async def set_prefilter_rejected(target_id: int, external_ids: Iterable[str]) -> None:
    """A Facebook target by model's date memory: the ads dated out of the
    window ("id") or whose page had no date ("id@epoch#n"),
    collectors/_recency.py. What a body type's prefilter dropped goes
    through finish_target."""
    async with connection() as cx:
        await cx.execute("UPDATE crawl_targets SET prefilter_rejected = %s WHERE id = %s",
                         (sorted(set(external_ids)), target_id))


async def record_full_read(target: dict[str, Any], started: datetime, seen: Iterable[str], *,
                           complete: bool) -> int:
    """A read of a Mercado Libre target's whole stock (comparables fase 2):
    the listings of the source it saw get last_full_seen_at, and, if it saw
    them all, the target gets last_full_read_at at its start. Returns how many
    stored listings it saw."""
    ids = sorted(set(seen))
    async with connection() as cx:
        cur = await cx.execute("UPDATE listings SET last_full_seen_at = now() "
                               " WHERE source = %s AND external_id = ANY(%s)", (target["source"], ids))
        if complete:
            await cx.execute("UPDATE crawl_targets SET last_full_read_at = %s WHERE id = %s",
                             (started, target["id"]))
        return cur.rowcount


async def finish_target(target_id: int, *, ok: bool, retry_seconds: int,
                        covered_until: datetime | None = None, bootstrap: bool = True,
                        read: dict[str, Any] | None = None, covers: dict[str, Any] | None = None,
                        rejected: Iterable[str] | None = None, full_read: bool = False) -> None:
    """Schedule from completion; keep coverage at the successful scan's start.
    Failure retries without advancing bootstrap or the coverage checkpoint.
    A count-only target waits a day, or the source's interval if longer; a
    target by body type, its own interval. `bootstrap=False`: a successful
    run that doesn't finish the first one (an empty first read, pipeline/crawl.py).
    It keeps last_run_at, if the target has one: the held run's price drops
    are cut where the last run that moved it left it, before the empty read
    (scheduler.process_batch), which a search created since never saw. A new
    target's first empty read sets it.
    `read`: what that complete read covered (news.read_envelope), kept in
    query._read on the query the target has now: a search that widened it
    during the run is still outside it on the next one. `covers`, the same
    of a target reading a whole stock (news.read_covers), in query._covers.
    `rejected`: what its prefilter dropped (crawl.TargetRun.rejected), in
    prefilter_rejected by the same UPDATE as `covers`, or by the retry's
    after a partial read (ok=False), which only adds to it: it never lacks
    what the read behind query._covers dropped.
    `full_read`: the run read the target's whole stock (a source without
    publication dates), so last_full_read_at, the comparables' evidence
    (comparables fase 2), moves with last_run_at."""
    remembered = sorted(set(rejected)) if rejected is not None else None
    async with connection() as cx:
        if ok:
            await cx.execute(
                "UPDATE crawl_targets t SET last_run_at = CASE WHEN %(bootstrap)s OR t.last_run_at IS NULL "
                "    THEN coalesce(%(covered)s::timestamptz, now()) ELSE t.last_run_at END, "
                "  last_full_read_at = CASE WHEN %(full)s AND (%(bootstrap)s OR t.last_run_at IS NULL) "
                "    THEN coalesce(%(covered)s::timestamptz, now()) ELSE t.last_full_read_at END, "
                "  first_run_done = t.first_run_done OR %(bootstrap)s, claimed_by = NULL, claimed_until = NULL, "
                "  query = t.query || jsonb_strip_nulls(jsonb_build_object('_read', %(read)s::jsonb, "
                "                                                          '_covers', %(covers)s::jsonb)), "
                "  prefilter_rejected = coalesce(%(rejected)s::text[], t.prefilter_rejected), "
                "  next_run_at = now() + make_interval(secs => CASE WHEN t.query->>'count_only' = 'true' "
                f"    THEN greatest(s.crawl_interval_seconds, %(count_only)s) ELSE {INTERVAL_SECONDS} END) "
                "  FROM sources s WHERE s.id = t.source AND t.id = %(id)s",
                {"covered": covered_until, "bootstrap": bootstrap, "full": full_read,
                 "read": Jsonb(read) if read is not None else None,
                 "covers": Jsonb(covers) if covers is not None else None, "rejected": remembered,
                 "count_only": COUNT_ONLY_INTERVAL_SECONDS, "id": target_id})
        else:
            await cx.execute(
                "UPDATE crawl_targets SET next_run_at = now() + make_interval(secs => %s), "
                "  claimed_by = NULL, claimed_until = NULL, "
                "  prefilter_rejected = coalesce(%s::text[], prefilter_rejected) "
                " WHERE id = %s", (retry_seconds, remembered, target_id))


# A target that stores its stock (pipeline/crawl.py stock_reads): by model,
# neither count-only nor an inventory.
_BY_MODEL = ("t.body_type IS NULL AND t.make IS NOT NULL AND t.query->>'count_only' IS DISTINCT FROM 'true' "
             "AND t.query->>'inventory' IS DISTINCT FROM 'true'")


async def stock_rank(target: dict[str, Any]) -> int:
    """How many active targets by model of the target's source go before it
    in the stock read's rollout (config.STOCK_READ_TARGETS): more searches
    (query.profile_ids), then the lower id. 0 is the most searched."""
    async with connection() as cx:
        row = await (await cx.execute(
            "WITH ranked AS (SELECT t.id, coalesce(jsonb_array_length(t.query->'profile_ids'), 0) AS n "
            f"   FROM crawl_targets t WHERE t.source = %s AND t.active AND {_BY_MODEL}) "
            "SELECT count(*) AS ahead FROM ranked r, (SELECT coalesce(jsonb_array_length(%s::jsonb), 0) AS n) me "
            " WHERE r.id <> %s AND (r.n > me.n OR (r.n = me.n AND r.id < %s))",
            (target["source"], Jsonb((target.get("query") or {}).get("profile_ids") or []),
             target["id"], target["id"]))).fetchone()
    return int(row["ahead"])


async def set_stock(target_id: int, *, covered: dict[str, Any] | None = None,
                    tried_at: int | None = None) -> None:
    """What the target's stock reads left (pipeline/crawl.py stock_reads):
    `covered`, the year and km a complete set of them stored, in
    query._stock (and _stock_tried cleared); `tried_at`, when one ended
    partial, in query._stock_tried, its coverage unchanged."""
    async with connection() as cx:
        if covered is not None:
            await cx.execute("UPDATE crawl_targets SET query = (query - '_stock_tried') || "
                             "  jsonb_build_object('_stock', %s::jsonb) WHERE id = %s", (Jsonb(covered), target_id))
        elif tried_at is not None:
            await cx.execute("UPDATE crawl_targets SET query = query || jsonb_build_object('_stock_tried', %s::int) "
                             " WHERE id = %s", (tried_at, target_id))


async def news_watermarks(source: str) -> dict[int, int]:
    """Per ID series, the highest number among the source's listings first
    seen in the last 3 days by a read that was not a stock read: the newest
    ad the reads by publication date know. A stock read leaves the cards
    above it to those reads (pipeline/crawl.py _fresh): published after the
    last of them, they are news, not stock. A series with none in those days
    is not there (an old one: its cards are stock)."""
    async with connection() as cx:
        rows = await (await cx.execute(
            "SELECT num / 1000000000 AS series, max(num) AS top "
            "  FROM (SELECT substring(external_id FROM '[0-9]{7,}')::bigint AS num FROM listings "
            "         WHERE source = %s AND first_seen_at >= now() - interval '3 days' "
            "           AND attributes->'_not_news'->>'reason' IS DISTINCT FROM 'stock') l "
            " WHERE num IS NOT NULL GROUP BY 1", (source,))).fetchall()
    return {int(r["series"]): int(r["top"]) for r in rows}
