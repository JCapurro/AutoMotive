"""Enrichment of listings with a match (sección 5.5).

Cards don't carry description, version, transmission, seller type or every
image; fetch_detail() does. It is only worth its cost (and the sources'
patience) for listings that matched at least one profile and were never
enriched, and for those whose published price looks like a down payment:
only their description can give the total that would let them match (the
next crawl of their target matches them). The rows of a target's reference
year band (pipeline/crawl.py) that lack a transmission are read too, without
the LLM: comparables() wants their version and transmission. Each source has
its own queue, rate-limited by sources.detail_interval_seconds; sources drain
in parallel.

Each detail page is kept in raw_pages before it's parsed (tools/reprocess.py
re-reads them). The description's facts (normalization/description_facts.py)
come from rules; when app_config.description_facts.llm is on, the LLM also
reads each complete description, retaining evidence and seller statements.
The text/version cache and a persistent ledger enforce llm_daily_cap across
concurrent sources and failed attempts. What the enrichment never reads (already
enriched, or past the cap) is read later from the stored text, in priority order,
by pipeline/description_reads.py, within the same cap; the ledger also keeps the
tokens of each call.

Then the photo hash pass (PAR-02 resto, pipeline/photo_hash.py; off by
default) hashes the first photos of the listings worth comparing.

After a pass the matches of the listings that changed are re-scored
(pipeline/rescore.py): transmission or version may go from unknown to a
value, and the description feeds the red flags (sección 5.5). A listing
whose body type the page filled in is matched against the searches without
a model, which an unknown body type fails (docs/CARROCERIA.md): as backfill,
like the re-score, so nothing is notified (pipeline/rematch.py).
"""
from __future__ import annotations

import asyncio
import logging
import traceback
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import config
import db
from collectors import REGISTRY, Listing, ListingDetail
from collectors.base import CollectorBlocked
from collectors._isolated import call as isolated_call, isolated
from collectors._loop import run_collector
from db.repos import listings as repo
from db.repos import raw_pages
from db.repos.runs import log_error
from db.repos.targets import enabled_sources
from llm.provider import LLMProvider, build_provider, capture_usage
from normalization.description_claims import input_hash
from normalization.description_facts import VERSION, from_llm, parse as parse_facts, trim_page_noise
from normalization.listing import Target
from notifications import decision_log
from pipeline import breaker
from pipeline.ingest import IngestResult, ListingEvent, ingest
from pipeline.photo_hash import photo_hash_pass
from pipeline.rematch import match_model_less
from pipeline.rescore import rescore_listings


log = logging.getLogger("enrich")


class DescriptionLLM:
    """Read each complete description once, within a persistent daily budget."""

    def __init__(self, provider: LLMProvider, *, daily_cap: int) -> None:
        self.provider = provider
        self.daily_cap = daily_cap
        # Set when the ledger had no attempt left (the cap, or the same attempt
        # already made today): the pass of pipeline/description_reads.py stops there.
        self.budget_hit = False

    @classmethod
    async def create(cls) -> "DescriptionLLM | None":
        """None when app_config.description_facts.llm is off or no provider is configured."""
        cfg = await db.get_config("description_facts", {}) or {}
        if not cfg.get("llm", False) or int(cfg.get("llm_daily_cap", 50)) <= 0:
            return None
        try:
            provider = build_provider()
        except Exception:
            log.warning("description facts: no LLM provider", exc_info=True)
            return None
        return cls(provider, daily_cap=int(cfg.get("llm_daily_cap", 50)))

    async def refine(self, listing_id: int, item: Listing) -> None:
        """Ground the analysis in the text. Any failure leaves the rules' reading."""
        description = trim_page_noise(item.descripcion)
        if not description or not description.strip():
            return
        rules = parse_facts(description, item.titulo, now_year=datetime.now(timezone.utc).year)
        stored = await repo.stored_description(listing_id)
        cached = (stored or {}).get("description_facts") or {}
        digest = input_hash(item.titulo, description)
        if cached.get("source") == "llm" and cached.get("v") == VERSION and cached.get("input_hash") == digest:
            item.extra["description_facts"] = stored["description_facts"]      # already read
            return
        try:
            run_id = await repo.reserve_description_run(listing_id, f"v{VERSION}:{digest}", self.daily_cap)
        except Exception as e:
            log.warning("description facts: budget unavailable (%s)", type(e).__name__)
            return
        if run_id is None:
            self.budget_hit = True
            return
        error = None
        with capture_usage() as usage:
            try:
                answer = await asyncio.wait_for(
                    self.provider.extract_listing_facts(item.titulo, description),
                    timeout=config.LLM_TIMEOUT_SECONDS + 5)
                facts = from_llm(answer, rules, llm_at=datetime.now(timezone.utc).isoformat(),
                                 title=item.titulo, description=description)
                item.extra["description_facts"] = facts.to_json()
            except Exception as e:
                error = type(e).__name__
                log.info("description facts: LLM failed for listing %s: %s", listing_id, type(e).__name__)
            finally:
                try:
                    # The tokens the provider billed, also for a failed read; none when it reports none.
                    await repo.finish_description_run(run_id, error=error, **usage)
                except Exception as e:
                    log.warning("description facts: run completion unavailable (%s)", type(e).__name__)


async def refresh_listing(row: dict[str, Any], *, stage: str,
                          llm: DescriptionLLM | None = None) -> IngestResult:
    """Fetch one stored listing's detail page, keep it and ingest what it says.

    A page that proves the ad is over marks it 'gone' (event listing_gone);
    a fetch or a parse that fails is recorded in pipeline_errors and retried later.
    """
    scraper = REGISTRY[row["source"]]()
    if breaker.paused(row["source"]):
        return IngestResult()               # tried again, unmarked, after the pause
    try:
        if isolated(scraper):
            page = await run_collector(isolated_call(scraper, "fetch_detail_page", row["url"],
                                                     timeout=config.DETAIL_TIMEOUT_SECONDS))
        else:
            page = await run_collector(scraper.fetch_detail_page(row["url"]), timeout=config.DETAIL_TIMEOUT_SECONDS)
    except CollectorBlocked as exc:
        breaker.pause(row["source"], str(exc))
        await log_error(stage, f"listing:{row['id']}", traceback.format_exc())
        return IngestResult()
    except Exception:
        await log_error(stage, f"listing:{row['id']}", traceback.format_exc())
        await repo.mark_detail_checked([row["id"]])
        return IngestResult()
    try:
        await raw_pages.save(row["id"], url=page.url, status=page.status,
                             parser_version=scraper.DETAIL_PARSER_VERSION, html=scraper.slim_page(page))
    except Exception:
        log.warning("raw page of listing %s not kept", row["id"], exc_info=True)
    try:
        detail = scraper.parse_detail(page.html, row["url"], page.status)
    except Exception:
        await log_error(stage, f"listing:{row['id']}", traceback.format_exc())
        await repo.mark_detail_checked([row["id"]])
        return IngestResult()
    return await ingest_detail(row, detail, stage=stage, llm=llm)


async def ingest_detail(row: dict[str, Any], detail: ListingDetail, *, stage: str,
                        llm: DescriptionLLM | None = None, seen: bool = True) -> IngestResult:
    """What a parsed detail page says, into the stored listing. `seen=False`
    (tools/reprocess.py --raw): a stored page read again neither marks the
    listing seen nor gone."""
    result = IngestResult()
    if detail.gone:
        if not seen:
            return result
        async with db.connection() as cx:
            was_active = await repo.mark_gone(cx, row["id"])
        if was_active:
            result.events.append(ListingEvent("listing_gone", row["id"], row["source"],
                                              row["external_id"], changes=(detail.gone_reason or "",)))
        return result

    item = detail.listing
    scraper = REGISTRY.get(row["source"])
    if getattr(scraper, "STRICT_DETAIL_ID", False) and (
            item.source != row["source"] or str(item.listing_id) != str(row["external_id"])):
        hours = getattr(scraper, "REUSED_URL_GONE_AFTER_HOURS", None)
        if hours is not None and seen and item.source == row["source"]:
            # The source gave the stored URL to another vehicle: the stored
            # one has no page left, and the crawl stopped seeing it too.
            async with db.connection() as cx:
                unseen = await repo.unseen_for(cx, row["id"], hours)
            if unseen:
                return await ingest_detail(row, ListingDetail(
                    detail.url, gone=True,
                    gone_reason=f"la URL ahora es de otro auto ({item.listing_id})"), stage=stage)
        await log_error(stage, f"listing:{row['id']}",
                        f"Detail identity mismatch: expected {row['source']}:{row['external_id']}, "
                        f"received {item.source}:{item.listing_id}")
        await repo.mark_detail_checked([row["id"]])
        return result
    # Keep the stored URL and legacy identity normalization after validation.
    item.source, item.listing_id = row["source"], row["external_id"]
    item.url = row["url"]
    if llm is not None:
        await llm.refine(row["id"], item)
    try:
        return await ingest([item], target=Target(row.get("make"), row.get("model")), detail=True,
                            seen=seen)
    except Exception:
        await log_error(stage, f"listing:{row['id']}", traceback.format_exc())
        await repo.mark_detail_checked([row["id"]])
        return result


Refresher = Callable[[dict[str, Any]], Awaitable[IngestResult]]


async def drain(rows: list[dict[str, Any]], refresh: Refresher, *,
                intervals: dict[str, float], stop: asyncio.Event | None = None) -> IngestResult:
    """Run `refresh` over rows: sources in parallel, each source at most one
    detail page every `intervals[source]` seconds."""
    by_source: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        if r["source"] in REGISTRY:
            by_source.setdefault(r["source"], []).append(r)

    async def one_source(source: str, queue: list[dict[str, Any]]) -> IngestResult:
        out = IngestResult()
        for i, row in enumerate(queue):
            if (stop is not None and stop.is_set()) or breaker.paused(source):
                break
            if i and intervals.get(source, 0) > 0:
                await asyncio.sleep(intervals[source])
            out.extend(await refresh(row))
        return out

    total = IngestResult()
    for part in await asyncio.gather(*(one_source(s, q) for s, q in by_source.items())):
        total.extend(part)
    return total


async def source_intervals() -> dict[str, float]:
    return {s: float(r["detail_interval_seconds"]) for s, r in (await enabled_sources()).items()}


async def enrich_pass(stop: asyncio.Event | None = None) -> IngestResult:
    cfg = await db.get_config("enrichment", {}) or {}
    rows = await repo.enrichment_queue(per_source=int(cfg.get("batch_per_source", 20)),
                                       max_age_days=int(cfg.get("max_age_days", 30)))
    intervals = await source_intervals()
    rows = [r for r in rows if r["source"] in intervals]     # disabled sources wait
    llm = await DescriptionLLM.create() if any(not r.get("band") for r in rows) else None
    # The reference band's rows want their version and transmission only:
    # never the LLM's cost nor its daily budget (db/repos/listings.py).
    result = await drain(rows, lambda r: refresh_listing(r, stage="enrich", llm=None if r.get("band") else llm),
                         intervals=intervals, stop=stop)
    if rows:
        log.info("enrichment: %d listings, %d updated, %d events",
                 len(rows), result.updated, len(result.events))
    # PAR-02 resto: off by default (app_config.risk.photo_hash.enabled); its own
    # daily image budget, never the detail pages' nor the LLM's. Never raises.
    await photo_hash_pass(stop)
    await rescore_changed(result)
    return result


async def rescore_changed(result: IngestResult) -> int:
    """Re-score the matches of the listings a detail pass updated or gave
    another body type (the reason changes, even when no event says so), and
    match the ones it gave a body type against the searches without a model.
    In the f3 shadow, the decision log then writes its 'deferred' rows from
    the re-scored matches (notifications/decision_log.py: never raises, nothing
    with score_model_f3.mode off): where the live PR will decide the alerts
    that waited for the detail (spec §4.1)."""
    changed = list(dict.fromkeys([e.listing_id for e in result.events if e.kind == "listing_updated"]
                                 + result.body_type_filled))
    n = await rescore_listings(changed) if changed else 0
    if changed:
        await decision_log.record_deferred(changed)
    if result.body_type_filled:
        try:
            n += await match_model_less(result.body_type_filled)
        except Exception:
            await log_error("rematch", "body_type_filled", traceback.format_exc())
    return n
