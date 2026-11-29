"""The description read pass: the AI's reading of the listings somebody can see
(docs/DESCRIPTION_INTELLIGENCE.md, «Cobertura»).

The enrichment (pipeline/enrich.py) reads a description once, when it fetches
the listing's detail page, and only for what was never enriched. Most of what
the searches show was enriched before the reading existed, or when the daily
cap (app_config.description_facts.llm_daily_cap) was already spent. This pass
reads those from the text already stored: no detail page, no source asked.

What is read, in this order, within the same cap and ledger (description_llm_runs)
the enrichment uses, so the two never spend more than the cap together:

  1. a partial price (an anticipo or a cuota): the reading gives the total;
  2. an agency's car (listings.dealer_id);
  3. a car that matches a search with access in force (search_access_active),
     the newest first.

(db/repos/listings.py unread_description_queue). A listing with a current reading
(source 'llm', this VERSION, same title and text) is never read again.

What is written is what `tools.reprocess --facts --llm` writes for a stored
listing (recompute): the facts, the effective price when the reading changes it,
and the year, km, transmission, fuel and version the text gives where they were
missing; never the body type or the color (they change what searches match). The matches of what changed are re-scored, never notified.

The pass stops at the cap, without the AI or the ledger it does nothing, and a
failure on one listing leaves the others and the rules' reading as they were.
app_config.description_facts.read_stored turns the pass on, only with an explicit
true (the migration adds it as false); the enrichment's reads don't depend on it.
With the day's attempts spent it ends before asking for the queue.
"""
from __future__ import annotations

import asyncio
import logging
import traceback
from typing import Any

import db
from collectors import Listing
from db.repos import listings as repo
from db.repos.catalog import load_models
from db.repos.fx import quote_for_today
from db.repos.runs import log_error
from normalization.description_facts import VERSION, DescriptionFacts
from pipeline.enrich import DescriptionLLM
from pipeline.rescore import rescore_listings
from tools.reprocess import recompute

log = logging.getLogger("description_reads")

QUEUE_LIMIT = 100
# Listings read at once; the provider's own timeout bounds each.
CONCURRENCY = 4


async def description_reads_pass(stop: asyncio.Event | None = None, *, limit: int = QUEUE_LIMIT,
                                 helper: DescriptionLLM | None = None) -> dict[str, int]:
    """One pass over the queue. Never raises. Returns what it did."""
    done: dict[str, int] = {}
    try:
        cfg = await db.get_config("description_facts", {}) or {}
        if cfg.get("read_stored") is not True:          # born off: Juan turns it on in /admin/config
            return done
        helper = helper or await DescriptionLLM.create()
        if helper is None:
            return done
        # With the cap spent the queue's query (seconds on production) isn't worth asking.
        left = await repo.description_attempts_left(helper.daily_cap)
        if left <= 0:
            return {"capped": 1}
        ids = await repo.unread_description_queue(limit=min(limit, left), version=VERSION)
        # A description of spaces only is no text to read (the query only asks for a non-empty one).
        rows = [r for r in await repo.description_rows(ids) if (r.get("description") or "").strip()]
        if not rows:
            return done
        async with db.connection() as cx:
            fx = await quote_for_today(cx)
            catalog = await load_models(cx)
        stats = {"queued": len(rows), "read": 0, "updated": 0, "capped": 0}
        changed_ids: list[int] = []
        sem = asyncio.Semaphore(CONCURRENCY)

        async def one(row: dict[str, Any]) -> None:
            async with sem:
                if (stop is not None and stop.is_set()) or helper.budget_hit:
                    return
                try:
                    item = Listing(source=row["source"], listing_id=row["external_id"], url=row["url"],
                                   titulo=row["title"], descripcion=row["description"])
                    await helper.refine(row["id"], item)
                    stored = row.get("description_facts") or {}
                    read = item.extra.get("description_facts")
                    if not read or read.get("llm_at") == stored.get("llm_at"):
                        return                      # not read (cap, failure) or already current
                    stats["read"] += 1
                    changed = recompute(row, DescriptionFacts.from_json(read), today_rate=fx.rate if fx else None,
                                        catalog=catalog, derive_body_color=False)
                    if not changed:
                        return
                    async with db.connection() as cx:
                        await repo.update_listing(cx, row["id"], changed, seen=False)
                    stats["updated"] += 1
                    changed_ids.append(row["id"])
                except Exception:
                    await log_error("description_reads", f"listing:{row.get('id')}", traceback.format_exc())

        await asyncio.gather(*(one(r) for r in rows))
        stats["capped"] = int(helper.budget_hit)
        if changed_ids:
            # The price, version or km a reading gave changes their matches' score: re-scored, not notified.
            stats["rescored"] = await rescore_listings(changed_ids)
        done = stats
        if stats["read"] or stats["capped"]:
            log.info("description reads: %s", stats)
    except Exception:
        await log_error("description_reads", "pass", traceback.format_exc())
    return done


async def run_loop(stop: asyncio.Event, seconds: float) -> None:
    """description_reads_pass now and every `seconds` until stopped (started by
    scheduler.run_loop). Off in app_config, each round is one config read."""
    while not stop.is_set():
        try:
            await description_reads_pass(stop)
        except Exception:
            log.exception("description reads pass failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass
