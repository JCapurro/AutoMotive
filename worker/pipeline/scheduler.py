"""The worker's crawl loop.

Each tick:
  1. crawl_targets are re-derived from the enabled profiles, plus the searches
     2.5 counts after their access ended (pipeline/crawl.py);
  2. (beside the loop, rematch.run_loop) new or edited profiles are
     bootstrapped silently (pipeline/rematch.py): the tick doesn't wait for
     it, so a slow bootstrap never stops the crawl (incident 2026-12-13);
  3. due targets are crawled and ingested, each source in its own lane
     (crawl.Lanes) that the tick starts and doesn't wait for, so a hung
     source never stops the loop nor the bootstrap of new searches;
  4. each target's batch is matched and scored against every enabled profile
     of that make/model, and against the searches without a model, only by
     body type (docs/CARROCERIA.md), whatever target brought it
     (intelligence/, sección 6): new and updated listings get a match row
     with reasons, 0–100 score, level, price_ref and red flags;
  5. the batch's new matches and price drops go to the notification engine
     (notifications/, sección 7), which decides, queues and sends them;
  6. the searches whose access ended in the last 3 weeks only count the new
     listings they would have matched (expired_search_matches, 2.5): no
     match, no notification (docs/MAILS_DE_PLAN.md).

Before step 4 stores anything, the listings a search with a color filter
could match and whose color is unknown get it from their photos, within
~20 s per batch (pipeline/color_vision.py), so the notification carries it.
The color pass (color_vision.color_vision_pass) runs beside the loop every
COLOR_VISION_TICK_SECONDS and fills in the rest, never notifying.
The description read pass (description_reads.description_reads_pass) runs beside it
every DESCRIPTION_READS_TICK_SECONDS: the AI's reading of the listings somebody can
see, within the same daily cap as the enrichment's.

Scraping no longer happens per alert: two users searching the same model
share one crawl.
"""
from __future__ import annotations
import asyncio
import logging
import time
import traceback
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable

import db
import config
from config import (COLOR_VISION_TICK_SECONDS, CRAWL_JITTER_SECONDS, DESCRIPTION_READS_TICK_SECONDS,
                    RECOMMENDED_MAX_AGE_DAYS, TICK_INTERVAL_SECONDS)
from db.repos import expired_matches
from db.repos import matches as matches_repo
from db.repos.runs import bootstrapped_at, log_error
from intelligence.engine import Evaluation
from intelligence.matching import malformed_vehicle, model_less, wanted_body_types
from normalization.normalize import normalize_brand, normalize_text
from notifications.service import MatchCandidate, Notifier
from normalization.color import wanted_colors
from pipeline import color_vision, crawl, description_reads, fx_restate, news, rematch
from pipeline.scoring import Scorer

log = logging.getLogger("scheduler")


def _is_recent(row: dict, max_age_days: int) -> bool:
    """Drop old listings, using first detection when publication is unknown."""
    since: datetime | None = row.get("published_at") or row.get("first_seen_at")
    if since is None:
        return True
    return (time.time() - since.timestamp()) <= max_age_days * 86_400


def _key(row: dict) -> tuple[str, str]:
    return row["source"], row["external_id"]


@dataclass
class _Staged:
    """One profile's view of a batch, read before any profile stores anything,
    so "another profile of this user already had it" means before this batch."""
    alert: dict
    evaluations: dict[int, Evaluation]
    fresh: list[int]
    matched_elsewhere: set[tuple[str, str]]


_VehicleKey = tuple[str | None, str | None]


def _vehicle_keys(listing_ids: Iterable[int], rows: dict[int, dict]) -> dict[int, _VehicleKey]:
    """Each listing's make and model as the vehicle rule compares them
    (intelligence.matching._model), normalized once per batch."""
    return {lid: (normalize_brand(rows[lid]["make"]) if rows[lid].get("make") else None,
                  normalize_text(rows[lid]["model"]) if rows[lid].get("model") else None)
            for lid in listing_ids if lid in rows}


def _candidates(profile: dict, keys: dict[int, _VehicleKey]) -> list[int]:
    """The listings of the batch the vehicle rule doesn't fail for this
    profile: the same rule as intelligence.matching._model, so scoring only
    these changes nothing.
    A batch of one model keeps all of it; an inventory batch (every model of
    a source) only the profile's model, so the cost doesn't grow with
    listings × searches."""
    f = profile.get("filters") or {}
    if malformed_vehicle(f):
        return []
    if model_less(f):
        # By body type alone; without one either, the rule fails every listing.
        return list(keys) if wanted_body_types(f) else []
    # As the rule does: a make or model is wanted when the filter has one at
    # all, a listing without it fails, and the rest compare normalized (a
    # blank one then fails every listing).
    want_make, want_model = bool(f.get("make")), bool(f.get("model"))
    make, model = normalize_brand(f.get("make")), normalize_text(f.get("model"))
    return [lid for lid, (l_make, l_model) in keys.items()
            if (not want_make or (l_make is not None and l_make == make))
            and (not want_model or (l_model is not None and l_model == model))]


async def resolve_colors(alerts: list[dict], keys: dict[int, _VehicleKey], scorer: Scorer) -> int:
    """The batch's listings without a color that a search with filters.colors
    would match otherwise (its other filters pass: an unknown color never
    fails), read from their photos within color_vision's inline budget. The
    rows are updated in place, so the staging below sees the color. Never raises."""
    color_alerts = [a for a in alerts if wanted_colors((a.get("profile") or {}).get("filters") or {})]
    if not color_alerts:
        return 0
    try:
        def passing(profile: dict) -> list[int]:
            return [lid for lid in _candidates(profile, keys) if scorer.evaluate(lid, profile) is not None]

        wanted = color_vision.inline_wanted(color_alerts, passing, scorer.rows)
        return await color_vision.resolve_inline([scorer.rows[lid] for lid in wanted]) if wanted else 0
    except Exception:
        await log_error("color_vision", "inline", traceback.format_exc())
        return 0


async def _stage(alert: dict, listing_ids: list[int], scorer: Scorer) -> _Staged:
    rows = scorer.rows
    evaluations: dict[int, Evaluation] = {}
    for lid in listing_ids:
        if (ev := scorer.evaluate(lid, alert["profile"])) is not None:
            evaluations[lid] = ev
    items = [{"source": rows[lid]["source"], "listing_id": rows[lid]["external_id"]} for lid in evaluations]
    fresh_keys = {(x["source"], x["listing_id"]) for x in await db.filter_unseen(alert["id"], items)}
    fresh = [lid for lid in evaluations if _key(rows[lid]) in fresh_keys]
    elsewhere = await db.matched_by_other_profiles(
        alert["id"], [{"source": rows[l]["source"], "listing_id": rows[l]["external_id"]} for l in fresh])
    return _Staged(alert, evaluations, fresh, elsewhere)


def _rematch_backfill(alert: dict, fresh: list[int], rows: dict[int, dict]) -> set[int]:
    """What a search whose rematch is pending finds for the first time and was
    stored before the request: the web changed its filters or its zone, or a
    plan flip changed its seller filter (sync_seller_filter_access). Until
    run_pending() rematches the search, that is backfill, never notified, as
    the rematch would store it; a listing first stored after the request is
    news as usual. Without the request's time, all of it."""
    if not alert.get("rematch_requested"):
        return set()
    asked = alert.get("rematch_requested_at")
    return {lid for lid in fresh
            if asked is None or rows[lid].get("first_seen_at") is None or rows[lid]["first_seen_at"] < asked}


async def match_alert(staged: _Staged, scorer: Scorer, *, first_run: bool,
                      max_age_days: int, foreign_first_run: bool = False, held_first_run: bool = False,
                      backfill_ids: Iterable[int] = ()) -> list[MatchCandidate]:
    """Store one profile's matches for a batch. Returns the new matches the
    notification engine should consider.

    `foreign_first_run`: the first run of a target that doesn't exist for this
    profile (a model, inventory or Facebook target reaching a search without
    a model, docs/CARROCERIA.md). That search is not new, so the target's
    30-day first pass must not mute it: a listing published recently goes the
    usual way (stored as news, notified while it is recent); an old one, or
    one without a publication date (it can't be told from old stock), is
    backfill. Muting the recent ones would lose them for good: the search's
    target by body type reads only the last day, and this target's next
    runs only what was published since. `held_first_run`: a first run that
    follows an empty one (crawl._run_one held the bootstrap): the searches
    already waited a run, so it goes the same way for every profile.
    `backfill_ids`: listings of the batch
    that are not news for this profile (a body type the crawl just filled in,
    a listing the prefilter had dropped, old stock pipeline/news.py found):
    stored as backfill, never notified. What news.py marked as old stock
    stays backfill on every run that finds it, so a batch retried after a
    failure (or a restart) doesn't notify it."""
    alert, evaluations, fresh, rows = staged.alert, staged.evaluations, staged.fresh, scorer.rows

    async def store(ids: list[int], *, backfill: bool) -> dict[int, int]:
        async with db.connection() as cx:
            return await matches_repo.upsert_scored(cx, alert["id"], [(i, evaluations[i].row()) for i in ids],
                                                    backfill=backfill)

    # Listings this profile already matched are re-scored (listing_updated);
    # upsert_scored keeps their is_backfill.
    await store([lid for lid in evaluations if lid not in fresh], backfill=True)

    if first_run and (foreign_first_run or held_first_run) and alert.get("bootstrapped"):
        dated = {lid for lid in fresh
                 if rows[lid].get("published_at") is not None and _is_recent(rows[lid], max_age_days)}
        backfill_ids = {*backfill_ids, *(lid for lid in fresh if lid not in dated)}
        log.info("profile=%s %s first run: %d recent publications, %d backfill", alert["id"],
                 "another target's" if foreign_first_run else "a held", len(dated), len(fresh) - len(dated))
    # A target's first run, or an alert not bootstrapped yet: everything is
    # backfill, nothing is notified (sección 5.7). Only the search's own
    # bootstrap marks it (rematch.rematch_profile, through run_pending), after
    # its 30-day backfill: a batch that got there first would leave the rest
    # of that stock out for good (docs/AVISO_ZONA.md).
    elif first_run or not alert.get("bootstrapped"):
        await store(fresh, backfill=True)
        log.info("profile=%s %s: %d backfill, no notifications", alert["id"],
                 "first target run" if first_run else "bootstrap pending", len(fresh))
        return []

    # The lane read the new filters, so what they let in looks fresh: a
    # listing published days ago that a wider zone now reaches (the zone
    # notice, docs/AVISO_ZONA.md), or one the old seller filter had matched
    # and the strict rematch deleted (PRO-01, answer 3).
    backfill_ids = {*backfill_ids, *_rematch_backfill(alert, fresh, rows)}
    quiet = {*backfill_ids, *(lid for lid in fresh if news.muted(rows[lid]))} & set(fresh)
    if quiet:
        await store([lid for lid in fresh if lid in quiet], backfill=True)
        fresh = [lid for lid in fresh if lid not in quiet]
    match_ids = await store(fresh, backfill=False)
    # Old listings aren't news, and one another profile of this user already
    # had (the same wizard alert split per model) isn't new to the user.
    candidates = [
        MatchCandidate(alert["id"], lid, match_ids.get(lid), evaluations[lid].row(),
                       repost=bool(rows[lid].get("probable_repost_of")) or news.republished(rows[lid]))
        for lid in fresh
        if _is_recent(rows[lid], max_age_days) and _key(rows[lid]) not in staged.matched_elsewhere
    ]
    log.info("profile=%s matched=%d fresh=%d candidates=%d",
             alert["id"], len(evaluations), len(fresh), len(candidates))
    return candidates


def _missed_fields(ev) -> tuple[int | None, float | None]:
    """The score and the % below comparables of a counted listing: what the
    2.5 email uses to pick the one car it shows."""
    score = getattr(getattr(ev, "score", None), "score", None)
    ref = getattr(ev, "price_ref", None)
    diff = getattr(ref, "diff_pct", None) if ref is not None else None
    return (score if isinstance(score, int) else None,
            float(diff) if isinstance(diff, (int, float)) else None)


async def count_after_expiry(target: dict, listing_ids: list[int], scorer: Scorer, *,
                             first_run: bool, max_age_days: int, exclude: Iterable[int] = ()) -> int:
    """Step 6: the listings first seen after a counted search's access ended,
    recent by the notification rule, that the search would have matched. A
    target's first run is backfill, not news, also on the next runs that find
    it again: a portal enabled after the end loads its stock then. Old stock
    is never counted either: `exclude` (the batch's backfill_ids) and what
    pipeline/news.py marked, also when a later run finds it again. Returns
    how many were counted."""
    if first_run:
        return 0
    alerts = await db.counting_alerts_for_target(
        target["source"], target.get("make"), target.get("model"),
        inventory=(target.get("query") or {}).get("inventory") is True, body_type=target.get("body_type"))
    if not alerts:
        return 0
    history = await bootstrapped_at(target["id"]) if target.get("id") is not None else None
    rows, exclude = scorer.rows, frozenset(exclude)
    counted = []
    for alert in alerts:
        for lid in listing_ids:
            row = rows.get(lid)
            seen = row.get("first_seen_at") if row else None
            if (seen is None or seen < alert["ended_at"] or (history is not None and seen <= history)
                    or not _is_recent(row, max_age_days) or lid in exclude
                    or news.uncounted(row, target.get("id"))):
                continue
            if (ev := scorer.evaluate(lid, alert["profile"])) is not None:
                counted.append((alert["id"], lid, alert["ended_at"], ev.level, *_missed_fields(ev)))
    await expired_matches.store(counted)
    return len(counted)


async def _wanted(target: dict, alerts: list[dict], keys: dict[int, _VehicleKey], *,
                  first_run: bool, listing_ids: list[int]) -> list[int]:
    """The listings of the batch some search could match: an active one
    (`alerts`) or, past a first run, one 2.5 counts (count_after_expiry).
    All of them if the counted searches can't be read."""
    counting: list[dict] = []
    if not first_run:
        try:
            counting = await db.counting_alerts_for_target(
                target["source"], target.get("make"), target.get("model"),
                inventory=(target.get("query") or {}).get("inventory") is True, body_type=target.get("body_type"))
        except Exception:
            await log_error("count_after_expiry", f"target:{target.get('id')}", traceback.format_exc())
            return listing_ids
    return list(dict.fromkeys(lid for alert in [*alerts, *counting] for lid in _candidates(alert["profile"], keys)))


async def process_batch(notifier: Notifier, target: dict, listing_ids: list[int], *,
                        first_run: bool, events: list = (), backfill_ids: Iterable[int] = (),
                        body_type_filled: Iterable[int] = (), held_first_run: bool = False,
                        stock: bool = False) -> None:
    """Steps 4–6 for one batch of a target's listings: match and score them
    against the target's profiles, then notify, and count for the searches
    with ended access. tools/simulate_alert.py runs it for a single listing.

    `backfill_ids` are old stock for every profile (TargetRun.backfill_ids).
    What only the target's reference year band brought (news.band_ids, told
    from the scored rows on every batch, whatever classify did) is backfill
    for the target's own searches (query.profile_ids), which can't match it,
    and never counted for its searches with ended access; for any other
    search it is news, unless it is the band's first read (news.old_band):
    old stock for every profile then, as when the band read before comes
    back at once (news.classify marks those rows 'step').
    `body_type_filled`, listings stored before whose body type this batch
    filled in or corrected, are old news for the searches without a model:
    their batches couldn't match them, and a body-type backfill
    (tools.backfill_body_type) or a better reading is not a new listing.
    `stock`: a stock read's batch (crawl.stock_reads), old stock for every
    search: all of it backfill, matched for every search of the model
    (bootstrapped or not) and never notified, nor counted in 2.5, nor sent
    to the photos for a color before the batch (the color pass gets to the
    matched ones, as for any backfill). Its price drops and ended listings
    still reach who had them, as any run's."""
    backfill_ids, body_type_filled = frozenset(backfill_ids), frozenset(body_type_filled)
    if stock:
        backfill_ids |= frozenset(listing_ids)
    body_target = target.get("body_type") is not None
    scorer = await Scorer.create()
    # The rows first, then the comparables (a query each) only for what some
    # search could match: an inventory batch holds every model of its source.
    await scorer.prepare(listing_ids, refs_limit=0)
    keys = _vehicle_keys(listing_ids, scorer.rows)
    alerts = await db.alerts_for_target(target["source"], target.get("make"), target.get("model"),
                                        telegram_only=False,
                                        inventory=(target.get("query") or {}).get("inventory") is True,
                                        body_type=target.get("body_type"))
    await scorer.prepare(await _wanted(target, alerts, keys, first_run=first_run, listing_ids=listing_ids))
    max_age_days = int(await db.get_config("recommended_max_age_days", RECOMMENDED_MAX_AGE_DAYS))
    rows = [scorer.rows[lid] for lid in listing_ids if lid in scorer.rows]
    band = news.band_ids(target, rows, max_age_days=max_age_days)
    backfill_ids |= await news.old_band(target, [r for r in rows if r["id"] in band])
    members = frozenset((target.get("query") or {}).get("profile_ids") or ())
    if not first_run and not stock:
        # A first run is backfill, never notified: the color pass fills it in later.
        await resolve_colors(alerts, keys, scorer)
    staged: list[_Staged] = []
    for alert in alerts:
        try:
            staged.append(await _stage(alert, _candidates(alert["profile"], keys), scorer))
        except Exception:
            await log_error("match", f"profile:{alert['id']}", traceback.format_exc())
    candidates: list[MatchCandidate] = []
    for s in staged:
        without_model = model_less(s.alert["profile"].get("filters") or {})
        try:
            candidates += await match_alert(
                s, scorer, first_run=first_run, max_age_days=max_age_days,
                foreign_first_run=without_model and not body_target, held_first_run=held_first_run,
                backfill_ids=(backfill_ids | body_type_filled if without_model else backfill_ids)
                | (band if s.alert["id"] in members else frozenset()))
        except Exception:
            await log_error("match", f"profile:{s.alert['id']}", traceback.format_exc())
    # Matches are stored and re-scored: price drops carry the new score.
    try:
        await notifier.on_matches(candidates, scorer.rows)
        await _listing_events(notifier, target, events, first_run=first_run)
    except Exception:
        await log_error("notify", f"target:{target.get('id')}", traceback.format_exc())
    await notifier.deliver()
    try:
        await count_after_expiry(target, listing_ids, scorer, first_run=first_run, max_age_days=max_age_days,
                                 exclude=backfill_ids | band)
    except Exception:
        await log_error("count_after_expiry", f"target:{target.get('id')}", traceback.format_exc())


def batch_handler(notifier: Notifier) -> crawl.BatchHandler:
    async def handle(run: crawl.TargetRun) -> None:
        listing_ids = list(dict.fromkeys(run.result.ids.values()))
        if listing_ids:
            await process_batch(notifier, run.target, listing_ids, first_run=run.first_run,
                                events=run.result.events, backfill_ids=run.backfill_ids,
                                body_type_filled=run.result.body_type_filled,
                                held_first_run=run.first_run and run.empty_runs > 0, stock=run.stock)
        elif run.result.events:
            # Events without a listing to match: a batch of only sold cards
            # (ingest_rows card_gone) still tells who saved or followed them.
            await deliver_events(notifier, run.target, run.result.events, first_run=run.first_run)
    return handle


async def _listing_events(notifier: Notifier, target: dict[str, Any], events: list, *,
                          first_run: bool) -> None:
    """A batch's price drops and ended listings, to whom they concern.

    A first run silences new listings. One of a target that ran before
    (back after a day inactive, a new coverage or publication policy) still
    tells the price drops of what was stored, to whom had it: a news match
    (matched by a batch that read the listing, so at the stored price or an
    earlier one, whenever it was made) and a backfill match older than its
    last_run_at (if an empty read held this run, where the run before that
    read left it: the empty read doesn't move it, targets.finish_target),
    not a newer one (this batch's backfill, a search created during the
    pause) against a price from before it. An ended listing (a sold card,
    ingest_rows card_gone) is told on any run: it reaches only who saved or
    follows it (notifications/engine.py), it ends once (listings.mark_gone)
    and, gone, no detail check reads it again."""
    if not first_run:
        await notifier.on_listing_events(events)
    elif target.get("last_run_at") is not None:
        await notifier.on_listing_events(events, matched_before=target["last_run_at"])
    elif gone := [e for e in events if e.kind == "listing_gone"]:
        await notifier.on_listing_events(gone)


async def deliver_events(notifier: Notifier, target: dict[str, Any], events: list, *,
                         first_run: bool) -> None:
    """The listing events of a batch without listings to match (only sold cards)."""
    try:
        await _listing_events(notifier, target, events, first_run=first_run)
    except Exception:
        await log_error("notify", f"target:{target.get('id')}", traceback.format_exc())
    await notifier.deliver()


async def _counting_profiles() -> list[dict] | None:
    """The searches 2.5 counts. None if reading them fails: active searches
    still crawl, and the count-only targets stay as they are (crawl.sync_targets)."""
    try:
        return await db.counting_profiles()
    except Exception:
        await log_error("count_after_expiry", "counting_profiles", traceback.format_exc())
        return None


_last_sweep: float | None = None


async def _enabled_profiles() -> list[dict]:
    """The enabled searches, sweeping ended plans first at most every
    EXPIRY_SWEEP_SECONDS (~0.7 s of disk reads each, every tick until 2026-11-30).
    The time is kept only once a sweep went through: a failed one is tried again."""
    global _last_sweep
    now = time.monotonic()
    sweep = _last_sweep is None or now - _last_sweep >= config.EXPIRY_SWEEP_SECONDS
    rows = await db.enabled_profiles(sweep=sweep)
    if sweep:
        _last_sweep = now
    return rows


async def tick(notifier: Notifier, lanes: crawl.Lanes, stop: asyncio.Event | None = None,
               on_health: crawl.HealthHandler | None = None) -> None:
    """Sync targets and start the idle sources' lanes. It never waits for a
    crawl nor for the bootstrap of a new search (rematch.run_loop): the next
    tick comes TICK_INTERVAL_SECONDS later whatever they are doing."""
    await crawl.sync_targets(await _enabled_profiles(), await _counting_profiles())
    started = await lanes.start_due(batch_handler(notifier), jitter_seconds=CRAWL_JITTER_SECONDS, stop=stop,
                                    on_health=on_health)
    if started:
        log.info("crawl tick: lanes started: %s; running: %s", ", ".join(started),
                 ", ".join(sorted(lanes.running())))


# When the loop last came round (time.monotonic()), for loop_stale.
_last_round: float = time.monotonic()


def loop_stale(max_age_seconds: float) -> bool:
    """Whether the crawl loop hasn't come round for `max_age_seconds`: a tick
    stuck in the database. The heartbeat stops then, so the watchdog alerts
    (main.py)."""
    return loop_age() > max_age_seconds


def loop_age() -> float:
    """Seconds since the crawl loop last came round (pipeline/crawl_guard.py)."""
    return time.monotonic() - _last_round


async def run_loop(notifier: Notifier, stop_event: asyncio.Event,
                   on_health: crawl.HealthHandler | None = None) -> None:
    global _last_round
    lanes = crawl.Lanes()
    colors_task = asyncio.create_task(color_vision.run_loop(stop_event, COLOR_VISION_TICK_SECONDS))
    reads_task = asyncio.create_task(description_reads.run_loop(stop_event, DESCRIPTION_READS_TICK_SECONDS))
    fx_task = asyncio.create_task(fx_restate.run_loop(stop_event))
    rematch_task = asyncio.create_task(rematch.run_loop(stop_event, TICK_INTERVAL_SECONDS))
    try:
        while not stop_event.is_set():
            try:
                await tick(notifier, lanes, stop_event, on_health)
            except Exception:
                log.error("scheduler tick failed: %s", traceback.format_exc())
            _last_round = time.monotonic()
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=TICK_INTERVAL_SECONDS)
            except asyncio.TimeoutError:
                pass
    finally:
        colors_task.cancel()
        reads_task.cancel()
        fx_task.cancel()
        rematch_task.cancel()
        await lanes.close()
