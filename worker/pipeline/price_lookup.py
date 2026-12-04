"""«¿Está bien de precio?», fase 2: read the Mercado Libre ad someone pasted
at /precio and the base didn't have (docs/PLAN_ESTA_BIEN_DE_PRECIO.md §8).

The web queues the request and polls it for up to a minute. One request at a
time, at most one page every sources.detail_interval_seconds, and never while
Mercado Libre is paused or off: the answer is then 'paused' («Probá en un
rato»). A block pauses the source for the whole worker (pipeline/breaker.py).

The ad is ingested like any detail page, with no LLM. A new one is matched by
the searches of its model; unless published within the last day it is old
stock for them (shown on the web, never notified). It is marked
attributes._on_demand: no crawl may ever read it again, so recheck() does,
until Mercado Libre says it ended (refresh_listing marks it 'gone').

While app_config.price_lookup.enabled is not true the loop only reads that row.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
import traceback
from datetime import datetime, timedelta, timezone

import config
import db
from collectors import REGISTRY
from collectors.base import CollectorBlocked
from collectors._loop import run_collector
from db.repos import price_lookup as repo
from db.repos.runs import log_error
from db.repos.targets import enabled_sources
from notifications.service import Notifier
from pipeline import breaker
from pipeline.enrich import drain, ingest_detail, refresh_listing, rescore_changed
from pipeline.ingest import IngestResult, ingest
from pipeline.scheduler import process_batch

log = logging.getLogger("price_lookup")

SOURCE = "mercadolibre"
IDLE_SECONDS = 2.0
CONFIG_SECONDS = 30.0
READ_TIMEOUT_SECONDS = 40.0
RECHECK_HOURS = 48
RECHECK_PER_PASS = 20
# A pasted ad this recent is news to the searches that want it; older is stock.
NEWS_HOURS = 24

_ID_RE = re.compile(r"^MLA(\d{7,15})$")
_URL_RE = re.compile(r"^https://auto\.mercadolibre\.com\.ar/MLA-?(\d{7,15})(?!\d)[^?#\s]*$")


def fetch_url(external_id: str, url: str) -> str:
    """The only page this reads: the car's own on auto.mercadolibre.com.ar.
    The queued URL is used when it is exactly that ad's; anything else is
    rebuilt from the id, so no other address is ever fetched."""
    number = _ID_RE.match(external_id)
    if not number:
        raise ValueError("price_lookup: not a Mercado Libre id")
    m = _URL_RE.match(url or "")
    return url if m and m.group(1) == number.group(1) else f"https://auto.mercadolibre.com.ar/MLA-{number.group(1)}-_JM"


def is_news(published_at: int | datetime | None, now: datetime | None = None) -> bool:
    if published_at is None:
        return False
    if not isinstance(published_at, datetime):
        published_at = datetime.fromtimestamp(published_at, tz=timezone.utc)
    return (now or datetime.now(timezone.utc)) - published_at <= timedelta(hours=NEWS_HOURS)


async def read(request: dict, notifier: Notifier | None) -> tuple[str, int | None]:
    """(status, listing_id) of one request."""
    if breaker.paused(SOURCE) or SOURCE not in await enabled_sources():
        return "paused", None
    external_id = request["external_id"]
    url = fetch_url(external_id, request["url"])
    scraper = REGISTRY[SOURCE]()
    try:
        page = await run_collector(scraper.fetch_detail_page(url), timeout=READ_TIMEOUT_SECONDS)
    except CollectorBlocked as exc:
        breaker.pause(SOURCE, str(exc))
        await log_error("price_lookup", external_id, traceback.format_exc())
        return "paused", None
    detail = scraper.parse_detail(page.html, url, page.status)
    row = await repo.stored(external_id)
    if detail.gone:
        if row is None:
            return "gone", None
        await _announce(notifier, row, await ingest_detail(row, detail, stage="price_lookup"))
        return "done", row["id"]
    item = detail.listing
    # A car's ad states its year: a part or an accessory doesn't.
    if item is None or str(item.listing_id) != external_id or item.anio is None:
        return "not_car", None
    if row is not None:
        result = await ingest_detail(row, detail, stage="price_lookup")
        if external_id not in {k[1] for k in result.ids} and not result.events:
            return "failed", None
        await _announce(notifier, row, result)
        return "done", row["id"]
    result = await ingest([item], detail=True)
    listing_id = result.ids.get((SOURCE, external_id))
    if listing_id is None:
        return ("not_car" if result.not_vehicle else "failed"), None
    await repo.mark_on_demand(listing_id)
    await _match(notifier, await repo.stored(external_id), result, news=is_news(item.published_at))
    return "done", listing_id


async def _match(notifier: Notifier | None, row: dict, result: IngestResult, *, news: bool) -> None:
    """As a crawl batch of one: the searches of its model get it. Never fails the request."""
    if notifier is None or not row.get("make") or not row.get("model"):
        return
    target = {"id": None, "source": SOURCE, "make": row["make"], "model": row["model"], "query": {}}
    try:
        await process_batch(notifier, target, [row["id"]], first_run=False, events=result.events, stock=not news)
    except Exception:
        await log_error("price_lookup", f"match:{row['id']}", traceback.format_exc())


async def _announce(notifier: Notifier | None, row: dict, result: IngestResult) -> None:
    """A stored ad read again: its price drop or its end reaches who had it."""
    try:
        await rescore_changed(result)
        if notifier is not None:
            await notifier.on_listing_events(result.events)
            await notifier.deliver()
    except Exception:
        await log_error("price_lookup", f"events:{row['id']}", traceback.format_exc())


async def handle_next(notifier: Notifier | None) -> bool:
    """One request, if any waits."""
    request = await repo.claim()
    if request is None:
        return False
    listing_id = None
    try:
        status, listing_id = await read(request, notifier)
    except Exception:
        status = "failed"
        await log_error("price_lookup", request["external_id"], traceback.format_exc())
    await repo.finish(request["id"], status, listing_id)
    log.info("price lookup %s: %s%s", request["external_id"], status, f" (listing {listing_id})" if listing_id else "")
    return True


async def price_lookup_loop(notifier: Notifier, stop: asyncio.Event) -> None:
    enabled, checked = False, -CONFIG_SECONDS
    while not stop.is_set():
        wait = IDLE_SECONDS
        try:
            if time.monotonic() - checked >= CONFIG_SECONDS:
                enabled = bool((await db.get_config("price_lookup", {}) or {}).get("enabled"))
                checked = time.monotonic()
            if not enabled:
                wait = CONFIG_SECONDS
            elif await handle_next(notifier):
                source = (await enabled_sources()).get(SOURCE)
                wait = float(source["detail_interval_seconds"]) if source else IDLE_SECONDS
        except Exception:
            log.exception("price lookup loop")
            wait = CONFIG_SECONDS
        try:
            await asyncio.wait_for(stop.wait(), timeout=wait)
        except asyncio.TimeoutError:
            pass


async def recheck(stop: asyncio.Event | None = None) -> IngestResult:
    """The ads read on demand that nothing else reads: ended ones become 'gone'."""
    sources = await enabled_sources()
    if SOURCE not in sources:
        return IngestResult()
    rows = await repo.recheck_queue(hours=RECHECK_HOURS, limit=RECHECK_PER_PASS)
    result = await drain(rows, lambda r: refresh_listing(r, stage="price_lookup"),
                         intervals={SOURCE: float(sources[SOURCE]["detail_interval_seconds"])}, stop=stop)
    await rescore_changed(result)
    if rows:
        log.info("on demand recheck: %d checked, %d gone, %d updated", len(rows),
                 sum(e.kind == "listing_gone" for e in result.events), result.updated)
    return result
