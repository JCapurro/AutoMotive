"""The description reads' coverage (offline): the tokens each call keeps in the ledger, the cap's reach and the
pass that reads what the enrichment never did. The queue's SQL order is in test_description_reads_postgres.py."""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx

from collectors.base import Listing
from llm.openai_api import OpenAIApiProvider
from llm.provider import capture_usage, record_usage
from pipeline import description_reads
from pipeline.enrich import DescriptionLLM
from test_description_intelligence import answer

FACTS = answer(single_owner=True, evidence=[{"field": "single_owner", "quote": "Único dueño"}])


def openai(text: str | None = None, *, usage: dict | None = None, status: str = "completed") -> OpenAIApiProvider:
    body = {"id": "resp_test", "status": status,
            "output": [{"type": "message", "status": "completed", "role": "assistant",
                        "content": [{"type": "output_text", "text": text or FACTS.model_dump_json()}]}]}
    if usage is not None:
        body["usage"] = usage
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=body)))
    return OpenAIApiProvider(api_key="sk-test-private", client=client, timeout=2)


def item(title="Ford Fiesta", text="Único dueño.", n=1) -> Listing:
    return Listing(source="v6", listing_id=str(n), url=f"https://example.test/{n}", titulo=title, descripcion=text)


def ledger(reserve=1):
    return (patch("pipeline.enrich.repo.stored_description", AsyncMock(return_value=None)),
            patch("pipeline.enrich.repo.reserve_description_run", AsyncMock(return_value=reserve)),
            patch("pipeline.enrich.repo.finish_description_run", AsyncMock()))


class Patched:
    """Enter several patches at once and give back the finish_description_run mock."""

    def __init__(self, *patches):
        self.patches = patches

    def __enter__(self):
        mocks = [p.__enter__() for p in self.patches]
        return mocks

    def __exit__(self, *exc):
        for p in reversed(self.patches):
            p.__exit__(*exc)


# -- tokens -----------------------------------------------------------------

def test_the_tokens_the_provider_reports_go_to_the_ledger():
    async def run():
        helper = DescriptionLLM(openai(usage={"input_tokens": 900, "output_tokens": 120}), daily_cap=5)
        listing = item()
        with Patched(*ledger()) as (_, _, finish):
            await helper.refine(1, listing)
        assert listing.extra["description_facts"]["claims"]["single_owner"] is True
        finish.assert_awaited_once_with(1, error=None, input_tokens=900, output_tokens=120)
    asyncio.run(run())


def test_a_read_that_fails_after_the_response_still_counts_its_tokens():
    async def run():
        helper = DescriptionLLM(openai("no es json", usage={"input_tokens": 700, "output_tokens": 15}), daily_cap=5)
        listing = item()
        with Patched(*ledger()) as (_, _, finish):
            await helper.refine(1, listing)
        assert "description_facts" not in listing.extra
        finish.assert_awaited_once_with(1, error="LLMError", input_tokens=700, output_tokens=15)
    asyncio.run(run())


def test_a_provider_without_usage_keeps_the_ledger_as_it_was():
    async def run():
        provider = AsyncMock()
        provider.extract_listing_facts.return_value = FACTS
        helper = DescriptionLLM(provider, daily_cap=5)
        with Patched(*ledger()) as (_, _, finish):
            await helper.refine(1, item())
        finish.assert_awaited_once_with(1, error=None)
        no_usage = DescriptionLLM(openai(), daily_cap=5)        # the API answered without a usage block
        with Patched(*ledger()) as (_, _, finish):
            await no_usage.refine(1, item())
        finish.assert_awaited_once_with(1, error=None)
    asyncio.run(run())


def test_concurrent_reads_do_not_mix_their_tokens():
    async def run():
        helper = DescriptionLLM(openai(usage={"input_tokens": 100, "output_tokens": 10}), daily_cap=5)
        with Patched(*ledger()) as (_, _, finish):
            await asyncio.gather(*(helper.refine(i, item(n=i)) for i in range(1, 5)))
        assert [c.kwargs for c in finish.await_args_list] == [{"error": None, "input_tokens": 100,
                                                                "output_tokens": 10}] * 4
    asyncio.run(run())


def test_usage_outside_a_capture_is_ignored_and_bad_values_are_dropped():
    record_usage({"input_tokens": 5})                               # nobody listens: no error
    with capture_usage() as usage:
        record_usage({"input_tokens": 7, "output_tokens": True})    # a bool is not a count
        record_usage({"input_tokens": 3, "output_tokens": "x"})
        record_usage(None)
    assert usage == {"input_tokens": 10}


# -- the cap -----------------------------------------------------------------

def test_the_worker_accepts_a_daily_cap_of_5000():
    async def run():
        with patch("pipeline.enrich.db.get_config", AsyncMock(return_value={"llm": True, "llm_daily_cap": 5000})), \
             patch("pipeline.enrich.build_provider", return_value=AsyncMock()):
            helper = await DescriptionLLM.create()
        assert helper is not None and helper.daily_cap == 5000
    asyncio.run(run())


def test_a_spent_ledger_marks_the_budget_as_hit():
    async def run():
        helper = DescriptionLLM(AsyncMock(), daily_cap=1)
        with Patched(*ledger(reserve=None)):
            await helper.refine(1, item())
        assert helper.budget_hit is True
        helper.provider.extract_listing_facts.assert_not_awaited()
    asyncio.run(run())


# -- the pass ----------------------------------------------------------------

def row(n: int, **kw) -> dict:
    base = {"id": n, "source": "v6", "external_id": f"x{n}", "url": f"https://example.test/{n}",
            "title": f"Ford Fiesta {n}", "description": "Único dueño.", "description_facts": None,
            "price": 10_000.0, "currency": "USD", "price_usd": 10_000.0, "make": "ford", "model": "fiesta",
            "attributes": {}, "body_type": "hatchback"}
    base.update(kw)
    return base


ON = {"llm": True, "llm_daily_cap": 50, "read_stored": True}


@asynccontextmanager
async def fake_connection():
    yield SimpleNamespace()


def the_pass(rows, provider, *, cfg=None, cap=50, reserves=None, left=50):
    """Run description_reads_pass over `rows`; returns (stats, update_listing mock, rescore mock, helper)."""
    async def run():
        helper = DescriptionLLM(provider, daily_cap=cap)
        slots = iter(reserves) if reserves is not None else iter(range(1, 1000))
        update, rescore = AsyncMock(), AsyncMock(return_value=2)
        with patch("pipeline.description_reads.db.get_config",
                   AsyncMock(return_value=cfg if cfg is not None else ON)), \
             patch("pipeline.description_reads.db.connection", fake_connection), \
             patch("pipeline.description_reads.quote_for_today", AsyncMock(return_value=None)), \
             patch("pipeline.description_reads.load_models", AsyncMock(return_value=[])), \
             patch("pipeline.description_reads.repo.description_attempts_left", AsyncMock(return_value=left)), \
             patch("pipeline.description_reads.repo.unread_description_queue",
                   AsyncMock(return_value=[r["id"] for r in rows])) as queue, \
             patch("pipeline.description_reads.repo.description_rows", AsyncMock(return_value=rows)), \
             patch("pipeline.description_reads.repo.update_listing", update), \
             patch("pipeline.description_reads.rescore_listings", rescore), \
             patch("pipeline.enrich.repo.stored_description", AsyncMock(return_value=None)), \
             patch("pipeline.enrich.repo.reserve_description_run", AsyncMock(side_effect=lambda *a: next(slots, None))), \
             patch("pipeline.enrich.repo.finish_description_run", AsyncMock()), \
             patch("pipeline.description_reads.log_error", AsyncMock()):
            stats = await description_reads.description_reads_pass(helper=helper)
        return stats, update, rescore, helper, queue
    return asyncio.run(run())


def test_the_pass_reads_in_the_queues_order_writes_the_facts_and_rescores():
    provider = AsyncMock()
    provider.extract_listing_facts.return_value = FACTS
    rows = [row(3), row(1), row(2)]
    stats, update, rescore, _, _ = the_pass(rows, provider)
    assert [c.args[0] for c in provider.extract_listing_facts.await_args_list] == ["Ford Fiesta 3", "Ford Fiesta 1",
                                                                                   "Ford Fiesta 2"]
    assert (stats["queued"], stats["read"], stats["updated"], stats["capped"]) == (3, 3, 3, 0)
    assert sorted(c.args[1] for c in update.await_args_list) == [1, 2, 3]
    written = update.await_args_list[0].args[2]
    assert written["description_facts"]["source"] == "llm" and written["description_facts"]["claims"] == {
        "single_owner": True}
    assert update.await_args_list[0].kwargs == {"seen": False}          # a stored text is no sighting
    rescore.assert_awaited_once()
    assert sorted(rescore.await_args.args[0]) == [1, 2, 3]


def test_the_pass_stops_when_the_ledger_has_no_attempt_left():
    provider = AsyncMock()
    provider.extract_listing_facts.return_value = FACTS
    stats, update, _, helper, _ = the_pass([row(i) for i in range(1, 8)], provider, reserves=[1, 2])
    assert provider.extract_listing_facts.await_count == 2
    assert stats["read"] == 2 and stats["capped"] == 1 and helper.budget_hit
    assert update.await_count == 2


def test_a_failed_read_leaves_the_listing_and_the_others_alone():
    provider = AsyncMock()
    provider.extract_listing_facts.side_effect = [RuntimeError("secret"), FACTS]
    stats, update, rescore, _, _ = the_pass([row(1), row(2)], provider)
    assert stats["read"] == 1 and stats["updated"] == 1
    assert [c.args[1] for c in update.await_args_list] == [2]
    assert rescore.await_args.args[0] == [2]


def test_a_current_reading_costs_nothing_and_writes_nothing():
    provider = AsyncMock()
    provider.extract_listing_facts.return_value = FACTS
    current = description_facts_of("Ford Fiesta 1", "Único dueño.")
    stored = row(1, description_facts=current)

    async def run():
        helper = DescriptionLLM(provider, daily_cap=5)
        with patch("pipeline.enrich.repo.stored_description", AsyncMock(return_value=stored)), \
             patch("pipeline.enrich.repo.reserve_description_run", AsyncMock(return_value=1)) as reserve, \
             patch("pipeline.description_reads.db.get_config", AsyncMock(return_value=ON)), \
             patch("pipeline.description_reads.repo.description_attempts_left", AsyncMock(return_value=10)), \
             patch("pipeline.description_reads.db.connection", fake_connection), \
             patch("pipeline.description_reads.quote_for_today", AsyncMock(return_value=None)), \
             patch("pipeline.description_reads.load_models", AsyncMock(return_value=[])), \
             patch("pipeline.description_reads.repo.unread_description_queue", AsyncMock(return_value=[1])), \
             patch("pipeline.description_reads.repo.description_rows", AsyncMock(return_value=[stored])), \
             patch("pipeline.description_reads.repo.update_listing", AsyncMock()) as update, \
             patch("pipeline.description_reads.rescore_listings", AsyncMock()):
            stats = await description_reads.description_reads_pass(helper=helper)
        return stats, reserve, update
    stats, reserve, update = asyncio.run(run())
    reserve.assert_not_awaited()
    provider.extract_listing_facts.assert_not_awaited()
    assert stats["read"] == 0 and update.await_count == 0


def description_facts_of(title: str, text: str) -> dict:
    from normalization.description_facts import from_llm, parse
    return from_llm(FACTS, parse(text, title), llm_at="2026-11-01T00:00:00+00:00",
                    title=title, description=text).to_json()


def test_the_pass_does_nothing_when_switched_off_or_without_ai():
    async def run():
        queue = AsyncMock(return_value=[row(1)])
        with patch("pipeline.description_reads.repo.unread_description_queue", queue):
            with patch("pipeline.description_reads.db.get_config",
                       AsyncMock(return_value={**ON, "read_stored": False})):
                assert await description_reads.description_reads_pass() == {}
            with patch("pipeline.description_reads.db.get_config", AsyncMock(return_value={**ON, "llm": False})), \
                 patch("pipeline.enrich.db.get_config", AsyncMock(return_value={"llm": False})):
                assert await description_reads.description_reads_pass() == {}
            with patch("pipeline.description_reads.db.get_config",
                       AsyncMock(return_value=ON)), \
                 patch("pipeline.enrich.db.get_config", AsyncMock(return_value=ON)), \
                 patch("pipeline.enrich.build_provider", side_effect=ValueError("sin proveedor")):
                assert await description_reads.description_reads_pass() == {}
        queue.assert_not_awaited()
    asyncio.run(run())


def test_the_switch_is_born_off_and_only_an_explicit_true_turns_it_on():
    provider = AsyncMock()
    provider.extract_listing_facts.return_value = FACTS
    for cfg in ({"llm": True, "llm_daily_cap": 50}, {**ON, "read_stored": "true"}, {**ON, "read_stored": 1}):
        stats, _, _, _, queue = the_pass([row(1)], provider, cfg=cfg)
        assert stats == {}
        queue.assert_not_awaited()
    stats, *_ = the_pass([row(1)], provider)
    assert stats["read"] == 1


def test_with_the_days_attempts_spent_the_queue_is_not_asked():
    provider = AsyncMock()
    stats, update, _, _, queue = the_pass([row(1)], provider, left=0)
    assert stats == {"capped": 1}
    queue.assert_not_awaited()
    provider.extract_listing_facts.assert_not_awaited()


def test_the_queue_is_asked_for_no_more_than_the_attempts_left_and_blank_texts_are_skipped():
    provider = AsyncMock()
    provider.extract_listing_facts.return_value = FACTS
    stats, _, _, _, queue = the_pass([row(1, description="   \n"), row(2)], provider, left=7)
    assert queue.await_args.kwargs["limit"] == 7
    assert stats["queued"] == 1 and provider.extract_listing_facts.await_count == 1


def test_a_reading_never_fills_the_body_type_or_the_color():
    from normalization.description_facts import DescriptionFacts
    from tools.reprocess import recompute
    text = "Único dueño. Color rojo. Caja manual."
    facts = DescriptionFacts.from_json(description_facts_of("Ford Fiesta 1", text))
    stored = row(1, body_type=None, color=None, description=text, transmission=None)
    with_all = recompute(dict(stored), facts, today_rate=None)
    reading_only = recompute(dict(stored), facts, today_rate=None, derive_body_color=False)
    assert "color" in with_all                                       # what tools.reprocess --facts still does
    assert "color" not in reading_only and "body_type" not in reading_only
    assert reading_only["description_facts"]["source"] == "llm"


def test_the_token_columns_check_keeps_a_true_and_asks_a_false_again_after_ten_minutes():
    from db.repos import listings as repo

    class Cx:
        def __init__(self, ok):
            self.ok, self.asked = ok, 0

        async def execute(self, *a):
            self.asked += 1
            return SimpleNamespace(fetchone=AsyncMock(return_value={"ok": self.ok}))

    async def run():
        repo._has_llm_tokens = None
        cx = Cx(False)
        with patch("db.repos.listings.time.monotonic", return_value=1000.0):
            assert await repo._llm_token_columns(cx) is False
            assert await repo._llm_token_columns(cx) is False and cx.asked == 1
        with patch("db.repos.listings.time.monotonic", return_value=1000.0 + 601):
            cx.ok = True                                             # the migration was applied meanwhile
            assert await repo._llm_token_columns(cx) is True and cx.asked == 2
        with patch("db.repos.listings.time.monotonic", return_value=1000.0 + 5000):
            assert await repo._llm_token_columns(cx) is True and cx.asked == 2
        repo._has_llm_tokens = None
    asyncio.run(run())
