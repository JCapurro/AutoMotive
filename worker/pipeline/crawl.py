"""Crawl targets and their cadence (sección 5.1).

Each tick `crawl_targets` is re-derived from the enabled search profiles,
grouped by (source, make, model) with the widest query: lowest year_min,
highest year_max, highest km_max (or none) and **no price filter** (prices
are compared after currency conversion). Scraping cost depends on how many
models are searched, not on how many users search them.
A target also reads config.REFERENCE_YEAR_BAND years past those bounds
(query.year_band), so that comparables() (year ± 1) sees both sides of an
edge year: always on the sources that read their whole stock, on Mercado
Libre only in its one-request "Publicados hoy" reads (_run_band), never on
Facebook (BaseScraper.YEAR_BAND), count-only or inventory targets. Those
rows feed the price reference: the target's searches keep their exact years,
and on a source without publication dates they are never news to them nor
counted in 2.5 for them; read for the first time, they are old stock
(pipeline/news.py, band_ids and old_band).
Small catalogs/feeds opt into INVENTORY_TARGET: one unfiltered source target,
without make/model hints, shared by every eligible profile that selects it.
A search without a model, only by body type (docs/CARROCERIA.md), gets one
target per (source, body type) on the sources app_config.body_type_targets
names whose collector can search that body type (BODY_TYPES). Those targets
run every body_type_targets.interval_seconds, and before ingesting they drop
what none of their searches could want: above the highest price cap in USD,
below the lowest year (less the reference band), above the highest km.
The searches whose access ended in the last 3 weeks are only counted (2.5,
docs/MAILS_DE_PLAN.md): they ride the targets above as they are, and a model
nobody else searches gets a `count_only` target crawled once a day.

Each source runs in its own lane (Lanes): the targets of one source run one
after the other, with jitter, and a source that is slow or hung never holds up
the others. A target that never ran goes first, then the due targets that
notify, then the first-run retries and the count-only targets
(targets.claim_next): a long bootstrap never makes them wait more than one
of its scans. A lane claims each target before crawling it
(targets.claim_next, a lease of LEASE_SECONDS), so crawl_targets is a queue
that several workers can share and that heals itself when one dies; a source
is crawled by one lane at a time across all of them. A
collector search is cancelled after COLLECTOR_TIMEOUT_SECONDS; an ISOLATED
collector (Facebook, Instagram) runs in a child process that is killed then
(collectors/_isolated.py). The next run is scheduled after the source's
interval. For recent publications, last_run_at records the successful scan's
start to preserve coverage. On a source without publication dates,
pipeline/news.py tells which new listings are old stock (backfill), and a
first run that read nothing holds the bootstrap for a couple of runs, without
moving the last_run_at of a target that ran before. There
a complete read of a target by model keeps the year and km it read in
query._read, for its next run to tell what a widened search brings, and one
of a target reading a whole stock in query._covers, for the others to tell
what is new to the source.

With config.STOCK_READ a target by model also stores its stock, whatever its
age (stock_reads, docs/PLAN_PRIMERA_LECTURA_COMPLETA.md): the collector's
stock_read, as old stock (pipeline/news.py mark_stock), on its first run,
when a search widens it past query._stock (only the missing years), and on
Mercado Libre's FULL_READ_HOURS cycle, which then reads the cards and the ids
in one walk. STOCK_READ_TARGETS targets per source do it, the most searched
first.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import random
import re
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from collectors import REGISTRY, Listing
from collectors.base import PARTIAL_PREFIX, CollectorBlocked, FeedUnconfirmed, SearchResults
from collectors.facebook import DATE_FETCH_LIMIT as FB_DATE_FETCH_LIMIT
from collectors._isolated import call as isolated_call, isolated
from collectors._loop import run_collector
from collectors import _recency
import config
from config import COLLECTOR_TIMEOUT_SECONDS
from collectors._recency import (POLICY_VERSION, SOURCES as RECENT_SOURCES, PublicationWindow,
                                 one_request_read, target_window)
from db.pool import connection
from db.repos import runs, targets as targets_repo
from db.repos.config import get_config
from db.repos.fx import quote_for_today
from db.repos.runs import SourceHealth
from intelligence.matching import filter_currency, malformed_vehicle, model_less, wanted_body_types
from normalization.listing import Target
from normalization.normalize import normalize_brand, normalize_text
from pipeline import breaker, news
from pipeline.ingest import IngestResult, ingest


log = logging.getLogger("crawl")

# How long a lane holds the target it claimed (targets.claim_next): its
# search's timeout plus time for the batch. A worker that dies mid-run frees
# it when this runs out.
LEASE_SECONDS = COLLECTOR_TIMEOUT_SECONDS + 900
# A failed target retries after its interval, but never later than this.
FAILURE_RETRY_SECONDS = 900
# A failed count-only target (2.5) waits longer: nobody waits for it, and a
# source that is blocking requests shouldn't get extra ones.
COUNT_ONLY_RETRY_SECONDS = 6 * 3600
# A Facebook scan that stopped at its item-page cap (facebook.DATE_FETCH_LIMIT)
# goes on soon: it kept what it read, and the due targets go before it anyway.
DATE_FETCH_RETRY_SECONDS = 180
# A long window of these sources gets the stored ads' ID floors
# (targets_repo.id_floors): the cards below them are older and aren't dated.
ID_FLOOR_SOURCES = frozenset({"mercadolibre"})
# A read of a target's whole stock (full_read) gives up after this long. It
# runs inside the target's claim, in the lease's margin past the search.
FULL_READ_TIMEOUT_SECONDS = 900

# app_config.body_type_targets when the row is missing (the migration's value).
DEFAULT_BODY_TYPE_TARGETS = {"sources": ["mercadolibre", "kavak"], "interval_seconds": 1800}
# A body-type target's price ceiling lets this much more through: it was
# converted when the targets were synced, and a stored listing keeps the
# USD price of the day it was first seen.
PRICE_CEILING_MARGIN = 0.05


@dataclass(frozen=True)
class TargetSpec:
    source: str
    make: str | None
    model: str | None
    query: dict[str, Any] = field(default_factory=dict, compare=False, hash=False)
    body_type: str | None = None


@dataclass(frozen=True)
class BodyTypeTargets:
    """app_config.body_type_targets, plus today's USD/ARS rate to turn the
    searches' ARS price caps into the USD ceiling a target keeps."""
    sources: frozenset[str] = frozenset()
    interval_seconds: int = DEFAULT_BODY_TYPE_TARGETS["interval_seconds"]
    fx_rate: float | None = None


@dataclass
class TargetRun:
    """One target crawled: what the collector returned and what ingest made of it."""
    target: dict[str, Any]
    items: list[Listing]
    result: IngestResult
    first_run: bool
    complete: bool = True
    # A stock read's batch (stock_reads): every listing in it is backfill
    # for every search (scheduler.process_batch), whatever the run.
    stock: bool = False
    covered_until: datetime | None = None
    # A first run of a source without dates (news.UNDATED_SOURCES): how many
    # ok runs in a row before it read nothing and held the bootstrap.
    empty_runs: int = 0
    # Listings stored for the first time that are old stock, matched as
    # backfill: the ones pipeline/news.py says are not news (the reference
    # year band's first read among them), and the ones this target's
    # prefilter had dropped before (prefilter_rejected).
    backfill_ids: frozenset[int] = frozenset()
    # What this read covered, when it was complete (news.read_envelope,
    # news.read_covers): finish_target keeps it in query._read or _covers.
    read_envelope: dict[str, Any] | None = None
    read_covers: dict[str, Any] | None = None
    # What the prefilter dropped, for prefilter_rejected: this read's after a
    # complete read, added to the last ones after a partial one. None: the
    # target remembers nothing. finish_target writes it with read_covers, so
    # it never lacks what the read behind _covers dropped (news._covered).
    rejected: frozenset[str] | None = None


class SourceBlocked(Exception):
    """run_target: the source blocked us and is paused (pipeline/breaker.py);
    its lane stops instead of trying its other targets."""


BatchHandler = Callable[[TargetRun], Awaitable[None]]
# Called with the source's failure streak after every run (the admin alert, sección 10).
HealthHandler = Callable[[SourceHealth | None], Awaitable[Any]]


def _widest(values: list[Any], pick) -> Any:
    """min/max over the profiles, or None as soon as one of them has no bound."""
    if not values or any(v is None for v in values):
        return None
    return pick(values)


# (source, make, model, body type), "" for none.
_Key = tuple[str, str, str, str]
_Names = tuple[str | None, str | None, str | None]


def _group(profiles: list[dict[str, Any]], sources: list[str], body: BodyTypeTargets | None = None
           ) -> tuple[dict[_Key, list[dict[str, Any]]], dict[_Key, _Names]]:
    """Profiles by target key. A search without a model only gets targets
    with `body` (the active searches, never the ones 2.5 counts)."""
    groups: dict[_Key, list[dict[str, Any]]] = {}
    names: dict[_Key, _Names] = {}
    for p in profiles:
        f = p.get("filters") or {}
        if malformed_vehicle(f):
            continue                        # it matches nothing (intelligence/matching.py)
        make, model = f.get("make"), f.get("model")
        wanted = f.get("sources") or sources
        for source in (s for s in wanted if s in sources):
            if getattr(REGISTRY.get(source), "INVENTORY_TARGET", False):
                key = (source, "", "", "")
                groups.setdefault(key, []).append(p)
                names.setdefault(key, (None, None, None))
                continue
            if model_less(f):
                # Large search sites still need a vehicle, or a body type they can search.
                if body is None or source not in body.sources:
                    continue
                searchable = getattr(REGISTRY.get(source), "BODY_TYPES", frozenset())
                for code in dict.fromkeys(wanted_body_types(f)):
                    if code in searchable:
                        key = (source, "", "", code)
                        groups.setdefault(key, []).append(p)
                        names.setdefault(key, (None, None, code))
                continue
            key = (source, normalize_brand(make), normalize_text(model), "")
            groups.setdefault(key, []).append(p)
            names.setdefault(key, (make, model, None))
    return groups, names


def _usd_cap(f: dict[str, Any], fx_rate: float | None) -> int | None:
    """A search's price cap in USD, rounded up. None without a cap, or for an
    ARS cap without a rate: no ceiling then."""
    try:
        cap = float(f["price_max"])
    except (KeyError, TypeError, ValueError):
        return None
    if cap <= 0:
        return None
    currency = filter_currency(cap, f.get("currency"))
    if currency == "USD":
        return math.ceil(cap)
    return math.ceil(cap / fx_rate) if currency == "ARS" and fx_rate else None


def _coverage(source: str) -> dict[str, Any]:
    """The collector's COVERAGE_VERSION, if it declares one: a new value
    starts the bootstrap of its targets over (targets.sync_targets)."""
    version = getattr(REGISTRY.get(source), "COVERAGE_VERSION", None)
    return {"coverage": version} if version is not None else {}


def _spec(key: _Key, members: list[dict[str, Any]], names: _Names, *,
          count_only: bool = False, body: BodyTypeTargets | None = None, year_band: int = 0) -> TargetSpec:
    # A count-only target lists its searches apart: profile_ids are the active
    # members (the web reads them). year_min/year_max stay the searches' own;
    # year_band says how far past them the target reads (scraper_filters).
    members_ids = sorted(m["id"] for m in members)
    ids = ({"count_only": True, "count_profile_ids": members_ids} if count_only
           else {"profile_ids": members_ids})
    if getattr(REGISTRY.get(key[0]), "INVENTORY_TARGET", False):
        return TargetSpec(key[0], None, None, {"inventory": True, **_coverage(key[0]), **ids})
    filters = [m.get("filters") or {} for m in members]
    query: dict[str, Any] = {
        "year_min": _widest([f.get("year_min") for f in filters], min),
        "year_max": _widest([f.get("year_max") for f in filters], max),
        "km_max": _widest([f.get("km_max") for f in filters], max),
    }
    if (year_band and not count_only and getattr(REGISTRY.get(key[0]), "YEAR_BAND", False)
            and (query["year_min"] is not None or query["year_max"] is not None)):
        query["year_band"] = year_band
    if key[3]:
        # By body type: what ingest keeps (prefilter) and its own cadence.
        body = body or BodyTypeTargets()
        query["price_usd_max"] = _widest([_usd_cap(f, body.fx_rate) for f in filters], max)
        query["interval_seconds"] = body.interval_seconds
    if key[0] in RECENT_SOURCES:
        query["publication_policy"] = POLICY_VERSION
    query.update(_coverage(key[0]))
    # Facebook searches around a city: the oldest profile with a location picks it.
    located = next((m for m in sorted(members, key=lambda m: m["id"])
                    if m.get("origin_lat") is not None), None)
    if located:
        query["origin_lat"], query["origin_lon"] = located["origin_lat"], located["origin_lon"]
    query.update(ids)
    make, model, body_type = names
    return TargetSpec(key[0], make, model, {k: v for k, v in query.items() if v is not None},
                      body_type=body_type)


def derive_targets(profiles: list[dict[str, Any]], sources: list[str],
                   counting: list[dict[str, Any]] = (), *,
                   body_types: BodyTypeTargets | None = None, year_band: int = 0) -> list[TargetSpec]:
    """Group profiles by vehicle, by body type, or once per inventory source without filters.

    `sources` are the enabled sources with a collector; a profile that names
    its sources only contributes to those. A search without a model gets
    targets by body type only with `body_types` (app_config.body_type_targets).
    `counting` are the searches 2.5 counts after their access ended: they
    never change a target of the active profiles (its query, its cadence or
    the city Facebook searches around) and only add the vehicles none of
    those cover, as count-only targets; never a body type.
    `year_band` (config.REFERENCE_YEAR_BAND) goes on the active targets with
    a year bound whose collector reads it (BaseScraper.YEAR_BAND), never on
    a count-only one.
    """
    groups, names = _group(profiles, sources, body_types)
    specs = [_spec(key, members, names[key], body=body_types, year_band=year_band)
             for key, members in sorted(groups.items())]
    counted, counted_names = _group(list(counting), sources)
    specs += [_spec(key, members, counted_names[key], count_only=True)
              for key, members in sorted(counted.items()) if key not in groups]
    return specs


def retry_seconds(target: dict[str, Any], *, reason: str | None = None, partial: bool = False) -> int:
    """When a failed or incomplete run of this target is tried again: a
    count-only target in 6 hours, a Facebook scan cut by its item-page cap
    (`reason`) in 180 s, any other one after its interval, 15 minutes at
    most. `partial`: the run read part of the source (SearchResults.complete
    is False). A partial read past the first one, on a source without
    publication dates, waits for the whole interval (config.NEWS_PARTIAL_RETRY):
    a source that cut the read short (a 503, a Retry-After) isn't hammered
    every 15 minutes, and what it read is stored."""
    interval = int(target.get("crawl_interval_seconds") or FAILURE_RETRY_SECONDS)
    if (target.get("query") or {}).get("count_only") is True:
        return COUNT_ONLY_RETRY_SECONDS
    if reason == FB_DATE_FETCH_LIMIT:
        return DATE_FETCH_RETRY_SECONDS
    if (partial and config.NEWS_PARTIAL_RETRY and target.get("first_run_done")
            and target.get("source") not in RECENT_SOURCES):
        return interval
    return min(interval, FAILURE_RETRY_SECONDS)


def _run_band(target: dict[str, Any], f: dict[str, Any]) -> int:
    """How many years past its query's bounds this run reads (query.year_band):
    all of them on a source that reads its whole stock; on Mercado Libre
    only when the run goes through "Publicados hoy" (_recency.one_request_read,
    `f` being its filters), never in a first run or after a gap, which date
    every card one ad page at a time; never on Facebook."""
    band = int((target.get("query") or {}).get("year_band") or 0)
    if not band or target.get("source") not in RECENT_SOURCES:
        return band
    return band if one_request_read(target["source"], f) else 0


def scraper_filters(target: dict[str, Any]) -> dict[str, Any]:
    """A target's query in the collectors' filter vocabulary, its years
    widened by the run's reference band (_run_band)."""
    q = target.get("query") or {}
    f: dict[str, Any] = {"marca": target.get("make"), "modelo": target.get("model"),
                         # A target by body type has no marca/modelo (BaseScraper.BODY_TYPES).
                         "carroceria": target.get("body_type"),
                         "anio_min": q.get("year_min"), "anio_max": q.get("year_max"),
                         "km_max": q.get("km_max"),
                         "origin_lat": q.get("origin_lat"), "origin_lon": q.get("origin_lon"),
                         # Only searches with ended access want it (2.5): a collector may read less.
                         "count_only": True if q.get("count_only") is True else None}
    f.update(target_window(target))
    if band := _run_band(target, f):
        if f["anio_min"] is not None:
            f["anio_min"] = int(f["anio_min"]) - band
        if f["anio_max"] is not None:
            f["anio_max"] = int(f["anio_max"]) + band
    return {k: v for k, v in f.items() if v is not None}


def search_area(target: dict[str, Any]) -> tuple[float, float] | None:
    """The center of the place this target's feed is read around (Facebook:
    the city of query.origin_lat/origin_lon), for its listings without a place."""
    area = getattr(REGISTRY.get(target.get("source")), "search_area", None)
    q = target.get("query") or {}
    origin = {k: q[k] for k in ("origin_lat", "origin_lon") if q.get(k) is not None}
    return area(origin) if area is not None else None


def prefilter(target: dict[str, Any]) -> Callable[[dict[str, Any]], bool] | None:
    """For a target by body type, the normalized rows worth storing: those one
    of its searches could want (docs/CARROCERIA.md), so the database grows
    with what is searched and not with every SUV in the country. A row goes
    when its USD price is above the highest cap (price_usd_max, plus
    PRICE_CEILING_MARGIN), its year below the lowest year_min less the
    reference band (query.year_band: a body type's read is "Publicados hoy"
    on Mercado Libre and the whole stock on Kavak, so it always reads the
    band) or its km above the highest km_max. Unknown values and partial
    prices pass. None (keep everything) for any other target.

    On a source without publication dates (Kavak) a body type's whole stock
    is read on every run, so what the prefilter drops is remembered
    (crawl_targets.prefilter_rejected, TargetRun.rejected): a wider search, a price
    cut or the quote can let it in later, and then it is not news. A
    Facebook target by model keeps its date memory in that column instead
    (_date_memory); no target uses it both ways."""
    if not target.get("body_type"):
        return None
    q = target.get("query") or {}
    year_min, km_max, usd_max = q.get("year_min"), q.get("km_max"), q.get("price_usd_max")
    if year_min is not None:
        year_min = int(year_min) - int(q.get("year_band") or 0)
    ceiling = usd_max * (1 + PRICE_CEILING_MARGIN) if usd_max is not None else None

    def keep(row: dict[str, Any]) -> bool:
        if year_min is not None and row.get("year") is not None and row["year"] < year_min:
            return False
        if km_max is not None and row.get("mileage_km") is not None and row["mileage_km"] > km_max:
            return False
        usd = row.get("price_usd")
        return ceiling is None or usd is None or bool(row.get("price_partial")) or usd <= ceiling
    return keep


async def run_target(target: dict[str, Any], on_health: HealthHandler | None = None) -> TargetRun | None:
    """Scrape and ingest one target, recording a collector_runs row. None if it failed."""
    source = target["source"]
    run_id = await runs.start_run(source, target["id"])
    retry = retry_seconds(target)
    try:
        scraper = REGISTRY[source]()
        filters = scraper_filters(target)
        # Before the search: what is sent, whatever the collector does with the dict.
        read, covers = news.read_envelope(target, filters), news.read_covers(target, filters)
        if source in RECENT_SOURCES:
            filters["known_publication_dates"] = await targets_repo.publication_dates(target)
        if (source in ID_FLOOR_SOURCES and (window := PublicationWindow.from_filters(filters))
                and not one_request_read(source, filters, window)):
            filters["id_floors"] = await targets_repo.id_floors(source, window.since)
        if _date_memory(target):
            filters["date_skips"] = list(target.get("prefilter_rejected") or ())
        if isolated(scraper):
            items = await run_collector(isolated_call(scraper, "search", filters, timeout=COLLECTOR_TIMEOUT_SECONDS))
        else:
            items = await run_collector(scraper.search(filters), timeout=COLLECTOR_TIMEOUT_SECONDS)
    except Exception as exc:
        log.warning("target=%s %s %s failed: %s", target["id"], source, _label(target), exc)
        unconfirmed = isinstance(exc, FeedUnconfirmed)
        if unconfirmed and breaker.chronic(source, target["id"]):
            # Empty again: most likely really empty. Not again in 15 minutes.
            retry = int(target.get("crawl_interval_seconds") or retry)
        health = await runs.finish_run(run_id, ok=False, error=traceback.format_exc())
        await targets_repo.finish_target(target["id"], ok=False, retry_seconds=retry)
        await _report(on_health, health)
        if isinstance(exc, CollectorBlocked):
            breaker.pause(source, str(exc))
            raise SourceBlocked(source) from exc
        if unconfirmed and breaker.suspect(source, target["id"], str(exc)):
            raise SourceBlocked(source) from exc
        return None
    breaker.vouch(source, target["id"])
    keep, rejected = prefilter(target), set()
    if keep is not None and source not in RECENT_SOURCES:
        def keep(row: dict[str, Any], _keep=keep) -> bool:
            if _keep(row):
                return True
            if row.get("external_id") is not None:
                rejected.add(str(row["external_id"]))
            return False
    try:
        result = await ingest(items, target=Target(target.get("make"), target.get("model"),
                                                   target.get("body_type"), area=search_area(target)),
                              keep=keep)
    except Exception:
        err = traceback.format_exc()
        await runs.log_error("ingest", f"target:{target['id']}", err)
        health = await runs.finish_run(run_id, ok=False, found=len(items), error=err)
        await targets_repo.finish_target(target["id"], ok=False, retry_seconds=retry)
        await _report(on_health, health)
        return None
    complete = getattr(items, "complete", True)
    first_run = not target["first_run_done"]
    remembers = keep is not None and source not in RECENT_SOURCES
    readmitted = _readmitted(target, result) if remembers else frozenset()
    # Right after the ingest, so that little can stop the run before the marks.
    backfill_ids = await news.classify(target, items, result, run_id=run_id, first_run=first_run,
                                       complete=complete, readmitted=readmitted)
    error = PARTIAL_PREFIX + (getattr(items, "reason", None) or "sin detalle") if not complete else None
    health = await runs.finish_run(run_id, ok=complete, found=result.found, new=result.new,
                                   updated=result.updated, error=error)
    await _report(on_health, health)
    probe = getattr(items, "probe", None)
    log.info("target=%s %s %s found=%d new=%d updated=%d not_vehicle=%d sold_cards=%d events=%d%s",
             target["id"], source, _label(target), result.found, result.new, result.updated,
             result.not_vehicle, result.card_gone, len(result.events),
             f" probe={json.dumps(probe, separators=(',', ':'))}" if probe else "")
    covered_until = (datetime.fromtimestamp(filters["publication_until"], timezone.utc)
                     if "publication_until" in filters else None)
    if _date_memory(target):
        await _remember_dates(target, getattr(items, "date_skips", None))
    if readmitted:
        log.info("target=%s %s: %d listings the prefilter had dropped are backfill",
                 target["id"], _label(target), len(readmitted))
    if remembers and not complete:
        rejected |= set(target.get("prefilter_rejected") or ())
    empty_runs = (await runs.empty_ok_streak(target["id"], exclude_run=run_id)
                  if first_run and config.NEWS_GUARD_EMPTY_FIRST and source in news.UNDATED_SOURCES else 0)
    return TargetRun(target, items, result, first_run=first_run, complete=complete,
                     covered_until=covered_until, empty_runs=empty_runs, backfill_ids=backfill_ids | readmitted,
                     read_envelope=read if complete else None, read_covers=covers if complete else None,
                     rejected=frozenset(rejected) if remembers else None)


def _date_memory(target: dict[str, Any]) -> bool:
    """Whether the target keeps Facebook's date memory (collectors/_recency.py)
    in prefilter_rejected: a Facebook target by model. A target by body type
    keeps what its prefilter dropped there."""
    return target["source"] == "facebook" and not target.get("body_type")


async def _remember_dates(target: dict[str, Any], date_skips: list[str] | None) -> None:
    """Store the date memory the scan left (the collector merges it with the
    previous one), unless it kept none or it didn't change."""
    if date_skips is None or sorted(set(date_skips)) == sorted(set(target.get("prefilter_rejected") or ())):
        return
    try:
        await targets_repo.set_prefilter_rejected(target["id"], date_skips)
    except Exception:
        await runs.log_error("crawl", f"target:{target['id']}", traceback.format_exc())


def _readmitted(target: dict[str, Any], result: IngestResult) -> frozenset[int]:
    """The listings of this read that this target's prefilter had dropped on
    an earlier run (prefilter_rejected): old stock a wider search or a price
    cut let in. Stored now, or by a run cut before its finish_target updated
    prefilter_rejected (pipeline/news.py catches that run up)."""
    before = set(target.get("prefilter_rejected") or ())
    return frozenset(lid for (_, external_id), lid in result.ids.items() if external_id in before)


def _label(target: dict[str, Any]) -> str:
    if target.get("body_type"):
        return f"body_type={target['body_type']}"
    return f"{target.get('make') or '*'}/{target.get('model') or '*'}"


async def _report(on_health: HealthHandler | None, health: SourceHealth | None) -> None:
    if on_health is None:
        return
    try:
        await on_health(health)
    except Exception:
        log.exception("source health handler failed")


async def _run_one(target: dict[str, Any], on_batch: BatchHandler | None,
                   on_health: HealthHandler | None = None) -> None:
    """Crawl one target, handle its batch and schedule its next run (which
    also frees its claim)."""
    run = await run_target(target, on_health)
    if run is None:
        return
    if on_batch is not None:
        try:
            await on_batch(run)
        except Exception:
            await runs.log_error("notify", f"target:{target['id']}", traceback.format_exc())
            await targets_repo.finish_target(target["id"], ok=False, retry_seconds=retry_seconds(target))
            return
    # Only now is the first run over: its batch was handled as backfill. A
    # source without publication dates that read nothing may not be loaded
    # yet: the stock its next read finds is that first run's, for
    # news.EMPTY_FIRST_RUNS empty reads in a row at most.
    bootstrap = not (config.NEWS_GUARD_EMPTY_FIRST and run.first_run and run.result.found == 0
                     and target.get("source") in news.UNDATED_SOURCES and run.empty_runs < news.EMPTY_FIRST_RUNS)
    blocked = await stock_reads(target, run, on_batch) if stock_switched_on(target) else await full_read(target)
    retry = 0 if run.complete else retry_seconds(target, reason=getattr(run.items, "reason", None), partial=True)
    await targets_repo.finish_target(target["id"], ok=run.complete, retry_seconds=retry,
                                    covered_until=run.covered_until, bootstrap=bootstrap, read=run.read_envelope,
                                    covers=run.read_covers, rejected=run.rejected,
                                    full_read=target.get("source") not in RECENT_SOURCES)
    if blocked:
        raise SourceBlocked(target["source"])


# When each source last started a full read, in this process (FULL_READ_SPACING_SECONDS).
_full_reads: dict[str, float] = {}


def full_read_due(target: dict[str, Any]) -> bool:
    """Whether this run of the target also reads its whole stock (comparables
    fase 2): a target by model or inventory of a collector that can
    (`full_read`, Mercado Libre), whose last such read is FULL_READ_HOURS old
    or never happened, when no other target of the source started one in the
    last FULL_READ_SPACING_SECONDS."""
    source = target.get("source")
    if not config.FULL_READ or target.get("body_type") or not hasattr(REGISTRY.get(source), "full_read"):
        return False
    last = target.get("last_full_read_at")
    if last is not None and (datetime.now(timezone.utc) - last).total_seconds() < config.FULL_READ_HOURS * 3600:
        return False
    started = _full_reads.get(source)
    return started is None or time.monotonic() - started >= config.FULL_READ_SPACING_SECONDS


def full_read_filters(target: dict[str, Any]) -> dict[str, Any]:
    """What a full read searches: what listing_unconfirmed takes the target to
    cover, its query's years widened by year_band, and its km."""
    q = target.get("query") or {}
    band = int(q.get("year_band") or 0)
    f = {"marca": target.get("make"), "modelo": target.get("model"),
         "anio_min": int(q["year_min"]) - band if q.get("year_min") is not None else None,
         "anio_max": int(q["year_max"]) + band if q.get("year_max") is not None else None,
         "km_max": q.get("km_max")}
    return {k: v for k, v in f.items() if v is not None}


async def full_read(target: dict[str, Any]) -> bool:
    """Read the target's whole stock if it is due (full_read_due): the
    listings it sees get last_full_seen_at, and a complete read sets the
    target's last_full_read_at to its start, the evidence that drops from the
    comparables what it no longer saw (migration 20261106120000). Never fails
    the run. Returns True if the source blocked it (and is paused)."""
    if not full_read_due(target):
        return False
    source = target["source"]
    _full_reads[source] = time.monotonic()
    started = datetime.now(timezone.utc)
    try:
        read = await run_collector(REGISTRY[source]().full_read(full_read_filters(target)),
                                   timeout=FULL_READ_TIMEOUT_SECONDS)
        seen = await targets_repo.record_full_read(target, started, read.ids, complete=read.complete)
    except CollectorBlocked as exc:
        log.warning("target=%s %s %s full read blocked: %s", target["id"], source, _label(target), exc)
        breaker.pause(source, str(exc))
        return True
    except Exception:
        await runs.log_error("full_read", f"target:{target['id']}", traceback.format_exc())
        return False
    log.info("target=%s %s %s full read: listed=%d stored=%d pages=%d complete=%s%s", target["id"], source,
             _label(target), len(read.ids), seen, read.pages, read.complete,
             f" reason={read.reason}" if read.reason else "")
    return False


# A stock read that ended partial, the 48-hour one included, is tried again
# this long after, at the earliest (query._stock_tried): what it read is
# stored, and a model too big for Mercado Libre's 42 pages ends partial every
# time.
STOCK_RETRY_HOURS = 6


def _tried_recently(target: dict[str, Any], *, now: float | None = None) -> bool:
    """Whether a stock read of the target ended partial (query._stock_tried)
    less than STOCK_RETRY_HOURS ago."""
    tried = (target.get("query") or {}).get("_stock_tried")
    now = time.time() if now is None else now
    return isinstance(tried, (int, float)) and now - tried < STOCK_RETRY_HOURS * 3600


def stock_switched_on(target: dict[str, Any]) -> bool:
    """Whether this target may store its stock at all (config.STOCK_READ),
    before the rollout cap: a target by model, neither count-only nor an
    inventory (V6 reads its whole site on every run), of a collector with
    stock_read. With the switch off everything is as before (full_read)."""
    q = target.get("query") or {}
    return (config.STOCK_READ and not target.get("body_type") and bool(target.get("make"))
            and q.get("count_only") is not True and q.get("inventory") is not True
            and hasattr(REGISTRY.get(target.get("source")), "stock_read"))


async def stock_allowed(target: dict[str, Any]) -> bool:
    """stock_switched_on, and within config.STOCK_READ_TARGETS of its source,
    ordered by searches (targets.stock_rank); 0 is every target."""
    if not stock_switched_on(target):
        return False
    return not config.STOCK_READ_TARGETS or await targets_repo.stock_rank(target) < config.STOCK_READ_TARGETS


def _low(v: Any) -> float:
    return -math.inf if v is None else float(v)


def _high(v: Any) -> float:
    return math.inf if v is None else float(v)


def stock_filters(target: dict[str, Any]) -> dict[str, Any]:
    """What a stock read of the whole target searches (the collectors'
    stock_read contract): full_read_filters, plus the city Facebook searches
    around (origin_lat/origin_lon). No publication window."""
    q = target.get("query") or {}
    f = full_read_filters(target)
    f.update({k: q[k] for k in ("origin_lat", "origin_lon") if q.get(k) is not None})
    return f


def stock_missing(target: dict[str, Any], *, now: float | None = None) -> list[dict[str, Any]]:
    """The stock reads this target is due (stock_reads): what stock_filters
    covers and query._stock, its last complete stock read, doesn't.
      - none kept: the whole range (a new target, or the first since the switch);
      - a wider km (or none now): the whole range again;
      - wider years: only the years missing at each side, one read each.
    Nothing while a partial one is less than STOCK_RETRY_HOURS old
    (_tried_recently)."""
    q = target.get("query") or {}
    full = stock_filters(target)
    cov = q.get("_stock")
    missing: list[dict[str, Any]] = []
    if not isinstance(cov, dict) or _high(full.get("km_max")) > _high(cov.get("km_max")):
        missing = [full]
    else:
        lo, hi = _low(full.get("anio_min")), _high(full.get("anio_max"))
        c_lo, c_hi = _low(cov.get("year_min")), _high(cov.get("year_max"))
        if lo < c_lo:
            piece = {k: v for k, v in full.items() if k != "anio_min"}
            missing.append({**piece, **({"anio_min": int(lo)} if lo > -math.inf else {}), "anio_max": int(c_lo) - 1})
        if hi > c_hi:
            piece = {k: v for k, v in full.items() if k != "anio_max"}
            missing.append({**piece, "anio_min": int(c_hi) + 1, **({"anio_max": int(hi)} if hi < math.inf else {})})
    return [] if _tried_recently(target, now=now) else missing


def stock_coverage(target: dict[str, Any], read: list[dict[str, Any]], *, now: float | None = None
                   ) -> dict[str, Any]:
    """query._stock after these stock reads all ended complete: the whole
    range when one of them read it (stock_filters), else what the last
    one covered plus the missing years these read (stock_missing)."""
    full = stock_filters(target)
    cov = (target.get("query") or {}).get("_stock")
    if full in read or not isinstance(cov, dict):
        out = {"year_min": full.get("anio_min"), "year_max": full.get("anio_max"), "km_max": full.get("km_max")}
    else:
        lo = min([_low(cov.get("year_min"))] + [_low(f.get("anio_min")) for f in read])
        hi = max([_high(cov.get("year_max"))] + [_high(f.get("anio_max")) for f in read])
        out = {"year_min": None if lo == -math.inf else int(lo), "year_max": None if hi == math.inf else int(hi),
               "km_max": cov.get("km_max")}
    return {**{k: v for k, v in out.items() if v is not None}, "at": int(time.time() if now is None else now)}


def _spaced(source: str) -> bool:
    """No other long read of the source started in the last FULL_READ_SPACING_SECONDS."""
    started = _full_reads.get(source)
    return started is None or time.monotonic() - started >= config.FULL_READ_SPACING_SECONDS


_ID_NUMBER = re.compile(r"[0-9]{7,}")


def _fresh(item: Listing, watermarks: dict[int, int], since: datetime) -> bool:
    """A card a stock read leaves to the reads by publication date: dated
    after `since` (what their last day covers), or numbered above the newest
    ad of its series they know (targets.news_watermarks). Published after the
    read that just ran, it is news: stored here as stock it would never be
    notified. It still counts as seen (record_full_read)."""
    if item.published_at is not None:
        return item.published_at >= since.timestamp()
    m = _ID_NUMBER.search(item.listing_id or "")
    if m is None:
        return False
    number = int(m.group())
    top = watermarks.get(number // 1_000_000_000)
    return top is not None and number > top


async def stock_reads(target: dict[str, Any], run: TargetRun, on_batch: BatchHandler | None) -> bool:
    """The target's stock reads, if due (stock_missing, or on Mercado Libre
    full_read_due), one long read per source every FULL_READ_SPACING_SECONDS
    and none within STOCK_RETRY_HOURS of a partial one (_tried_recently):
    the collector's stock_read of each missing range (by isolated_call when
    the collector is ISOLATED), ingested as old stock (news.mark_stock) and
    handed to `on_batch` as a stock batch, so that every search of the model,
    bootstrapped or not, gets it as backfill. On Mercado Libre the walk also
    gives full_read's ids (stock_read's `listed`): the 48-hour read of a
    target in the rollout reads its cards in the same walk; one outside it
    (stock_allowed) keeps full_read. A complete set keeps what it covered in
    query._stock, a partial one _stock_tried. Never fails the run. Returns
    True if the source blocked it (and is paused)."""
    source = target["source"]
    if _tried_recently(target):
        return False
    full_due = full_read_due(target)
    pieces = [stock_filters(target)] if full_due else stock_missing(target)
    if not pieces or not (full_due or _spaced(source)):
        return False
    # Only now the rollout's rank (a query): most runs have nothing due.
    try:
        allowed = await stock_allowed(target)
    except Exception:
        await runs.log_error("stock_read", f"target:{target['id']}", traceback.format_exc())
        allowed = False
    if not allowed:
        return await full_read(target)
    _full_reads[source] = time.monotonic()
    started = datetime.now(timezone.utc)
    deadline = time.monotonic() + FULL_READ_TIMEOUT_SECONDS
    scraper = REGISTRY[source]()
    complete, stored = True, 0
    try:
        watermarks = await targets_repo.news_watermarks(source) if source in ID_FLOOR_SOURCES else {}
        since = started - timedelta(seconds=_recency.TODAY_SPAN)
        for piece in pieces:
            timeout = max(1.0, deadline - time.monotonic())
            if isolated(scraper):
                items = await run_collector(isolated_call(scraper, "stock_read", piece, timeout=timeout))
            else:
                items = await run_collector(scraper.stock_read(piece), timeout=timeout)
            ok = bool(getattr(items, "complete", True))
            listed = getattr(items, "listed", None)
            if listed is not None:
                # Mercado Libre: the evidence of comparables(), as full_read leaves it.
                seen = await targets_repo.record_full_read(target, started, listed, complete=ok and full_due)
                log.info("target=%s %s %s full read: listed=%d stored=%d pages=%s complete=%s%s", target["id"],
                         source, _label(target), len(listed), seen, getattr(items, "pages", "?"), ok,
                         f" reason={items.reason}" if getattr(items, "reason", None) else "")
            complete = complete and ok
            stored += await _store_stock(target, run, items, watermarks, since, on_batch)
    except CollectorBlocked as exc:
        log.warning("target=%s %s %s stock read blocked: %s", target["id"], source, _label(target), exc)
        breaker.pause(source, str(exc))
        await _stock_done(target, pieces, complete=False)
        return True
    except Exception:
        await runs.log_error("stock_read", f"target:{target['id']}", traceback.format_exc())
        await _stock_done(target, pieces, complete=False)
        return False
    await _stock_done(target, pieces, complete=complete)
    log.info("target=%s %s %s stock read: ranges=%d new=%d complete=%s", target["id"], source, _label(target),
             len(pieces), stored, complete)
    return False


async def _store_stock(target: dict[str, Any], run: TargetRun, items: list[Listing], watermarks: dict[int, int],
                       since: datetime, on_batch: BatchHandler | None) -> int:
    """Ingest one stock read's cards (but the _fresh ones), mark the new ones
    old stock and hand them to `on_batch` as a stock batch. Returns how many
    it stored for the first time."""
    kept = SearchResults([i for i in items if not _fresh(i, watermarks, since)],
                         complete=getattr(items, "complete", True), reason=getattr(items, "reason", None))
    if not kept:
        return 0
    result = await ingest(kept, target=Target(target.get("make"), target.get("model"), None,
                                              area=search_area(target)))
    new = await news.mark_stock(target, result)
    if on_batch is not None:
        try:
            await on_batch(TargetRun(target, kept, result, first_run=run.first_run, complete=kept.complete,
                                     backfill_ids=frozenset(result.ids.values()), stock=True))
        except Exception:
            await runs.log_error("notify", f"target:{target['id']}", traceback.format_exc())
    return len(new)


async def _stock_done(target: dict[str, Any], pieces: list[dict[str, Any]], *, complete: bool) -> None:
    """Keep what the stock reads covered (query._stock) or that they ended partial (_stock_tried)."""
    try:
        if complete:
            await targets_repo.set_stock(target["id"], covered=stock_coverage(target, pieces))
        else:
            await targets_repo.set_stock(target["id"], tried_at=int(time.time()))
    except Exception:
        await runs.log_error("stock_read", f"target:{target['id']}", traceback.format_exc())


async def _run_source(targets: list[dict[str, Any]], on_batch: BatchHandler | None,
                      jitter_seconds: float, stop: asyncio.Event | None,
                      on_health: HealthHandler | None = None) -> None:
    """These targets one after the other, with jitter, without claiming them."""
    for i, target in enumerate(targets):
        if stop is not None and stop.is_set():
            return
        if i and jitter_seconds > 0:
            await asyncio.sleep(random.uniform(jitter_seconds / 2, jitter_seconds))
        try:
            await _run_one(target, on_batch, on_health)
        except SourceBlocked:
            return


async def _drain(source: str, on_batch: BatchHandler | None, jitter_seconds: float,
                 stop: asyncio.Event | None, on_health: HealthHandler | None = None) -> int:
    """Claim and crawl `source`'s due targets one at a time, in claim_next's
    order, with jitter, until none is left or another worker is crawling the
    source. Returns how many it crawled."""
    done = 0
    while (stop is None or not stop.is_set()) and not breaker.paused(source):
        try:
            target = await targets_repo.claim_next(source, runs.worker_id(), LEASE_SECONDS)
        except Exception:
            # Its claim may have gone through without the reply reaching us:
            # held, it would keep the source waiting out the lease.
            await _free_claims(source)
            raise
        if target is None:
            break
        if done and jitter_seconds > 0:
            await asyncio.sleep(random.uniform(jitter_seconds / 2, jitter_seconds))
        try:
            await _run_one(target, on_batch, on_health)
        except SourceBlocked:
            return done + 1
        except Exception:
            await runs.log_error("crawl", f"target:{target['id']}", traceback.format_exc())
            # Free it: a held claim keeps the whole source waiting (claim_next).
            try:
                await targets_repo.finish_target(target["id"], ok=False, retry_seconds=retry_seconds(target))
            except Exception:
                log.exception("target=%s: could not reschedule it", target["id"])
                await _free_claims(source)
        done += 1
    return done


async def _free_claims(source: str) -> None:
    """Free this lane's claim after a database error (targets.release_source_claims)."""
    try:
        await targets_repo.release_source_claims(source, runs.worker_id())
    except Exception:
        log.exception("%s: this worker's claim stays until the lease ends", source)


def _due_sources(due: list[dict[str, Any]]) -> list[str]:
    """The sources with a collector among these due targets, in their order."""
    return list(dict.fromkeys(t["source"] for t in due if t["source"] in REGISTRY))


async def crawl_due(on_batch: BatchHandler | None = None, *, jitter_seconds: float = 5.0,
                    stop: asyncio.Event | None = None, on_health: HealthHandler | None = None) -> int:
    """Crawl every due target and wait for all of them: sources in parallel,
    targets of a source in series (tests and tools; the worker uses Lanes).
    Returns how many targets were crawled."""
    sources = _due_sources(await targets_repo.due_targets())
    done = await asyncio.gather(*(_drain(s, on_batch, jitter_seconds, stop, on_health) for s in sources))
    return sum(done)


class Lanes:
    """One crawl task per source (_drain), started without waiting for it. A
    source whose lane is still running is left alone until it ends, so a slow
    or hung source only delays itself, and new searches keep being crawled
    elsewhere. The claims (targets.claim_next) keep two lanes, of this worker
    or another one, from ever crawling the same source at once."""

    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task[int]] = {}

    def running(self) -> set[str]:
        return {s for s, t in self._tasks.items() if not t.done()}

    async def start_due(self, on_batch: BatchHandler | None = None, *, jitter_seconds: float = 5.0,
                        stop: asyncio.Event | None = None, on_health: HealthHandler | None = None) -> list[str]:
        """Start a lane for every idle source with due targets. Returns those sources."""
        busy = self.running()
        started = [s for s in _due_sources(await targets_repo.due_targets())
                   if s not in busy and not breaker.paused(s)]
        for source in started:
            task = asyncio.create_task(_drain(source, on_batch, jitter_seconds, stop, on_health),
                                       name=f"lane:{source}")
            task.add_done_callback(_lane_done)
            self._tasks[source] = task
        return started

    async def close(self) -> None:
        """Cancel the running lanes and wait for them."""
        tasks = [t for t in self._tasks.values() if not t.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()


def _lane_done(task: asyncio.Task[int]) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("%s failed", task.get_name(), exc_info=task.exception())


async def body_type_targets(profiles: list[dict[str, Any]]) -> BodyTypeTargets:
    """app_config.body_type_targets. Today's quote is read only when some
    search by body type alone is enabled: its ARS cap becomes a USD ceiling."""
    cfg = await get_config("body_type_targets", DEFAULT_BODY_TYPE_TARGETS)
    cfg = cfg if isinstance(cfg, dict) else DEFAULT_BODY_TYPE_TARGETS
    sources = cfg.get("sources") if isinstance(cfg.get("sources"), list) else []
    try:
        interval = max(60, int(cfg.get("interval_seconds") or DEFAULT_BODY_TYPE_TARGETS["interval_seconds"]))
    except (TypeError, ValueError):
        interval = DEFAULT_BODY_TYPE_TARGETS["interval_seconds"]
    fx_rate = None
    if any(model_less(p.get("filters") or {}) and wanted_body_types(p.get("filters") or {})
           for p in profiles):
        async with connection() as cx:
            fx_rate = (await quote_for_today(cx)).rate
    return BodyTypeTargets(frozenset(s for s in sources if isinstance(s, str)), interval, fx_rate)


async def sync_targets(profiles: list[dict[str, Any]],
                       counting: list[dict[str, Any]] | None = ()) -> list[TargetSpec]:
    """`counting` None: the counted searches couldn't be read, so the
    count-only targets stay as they are (targets.sync_targets keep_count_only)."""
    sources = [s for s in await targets_repo.enabled_sources() if s in REGISTRY]
    specs = derive_targets(profiles, sources, counting or (), body_types=await body_type_targets(profiles),
                           year_band=config.REFERENCE_YEAR_BAND)
    await targets_repo.sync_targets(specs, undated=news.UNDATED_SOURCES if config.NEWS_GUARD_REACTIVATION else (),
                                    keep_count_only=counting is None)
    return specs
