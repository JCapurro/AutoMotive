"""The description reads' queue and ledger on Postgres (docs/DESCRIPTION_INTELLIGENCE.md, «Cobertura»).

Needs the test database with migration 20270117120000 (the tokens' columns) applied."""
from __future__ import annotations

import pytest

import db
from db.repos import listings as repo
from normalization.description_facts import VERSION
from pgcase import requires_db
from pipeline.ingest import ingest

from test_ingest_postgres import IngestCase, card

pytestmark = [pytest.mark.db, requires_db]

READ = {"source": "llm", "v": VERSION}


class DescriptionReadsQueueTests(IngestCase):
    async def execute(self, sql: str, *params) -> None:
        async with db.connection() as cx:
            await cx.execute(sql, params)

    async def ids(self, *external: str) -> dict[str, int]:
        return {r["external_id"]: r["id"] for r in await self.rows(
            "SELECT id, external_id FROM listings WHERE external_id = ANY(%s)", list(external))}

    async def queue(self) -> list[str]:
        ids = await repo.unread_description_queue(limit=50, version=VERSION)
        by_id = {r["id"]: r["external_id"] for r in await repo.description_rows(ids)}
        return [by_id[i] for i in ids]

    async def seed(self) -> dict[str, int]:
        aid = await self.fiesta_alert()
        names = ("old-partial", "dealer", "new", "mid", "nobody")
        await ingest([card(n) for n in names], geocode=None)
        await db.mark_seen(aid, [card(n).to_dict() for n in ("old-partial", "new", "mid")], backfill=False)
        await self.execute("UPDATE listings SET description = 'Único dueño, services oficiales.', status = 'active'")
        for days, name in ((30, "old-partial"), (20, "dealer"), (1, "new"), (10, "mid"), (2, "nobody")):
            await self.execute("UPDATE listings SET first_seen_at = now() - make_interval(days => %s) "
                               " WHERE external_id = %s", days, name)
        await self.execute("UPDATE listings SET price_partial = true WHERE external_id = 'old-partial'")
        [dealer] = await self.rows("INSERT INTO dealers (name, locality_label, lat, lon) "
                                   "VALUES ('Agencia', 'Quilmes', -34.7, -58.3) RETURNING id")
        await self.execute("UPDATE listings SET dealer_id = %s WHERE external_id = 'dealer'", dealer["id"])
        return await self.ids(*names)

    async def test_order_is_partial_price_then_agencies_then_the_newest_and_leaves_out_what_nobody_sees(self):
        await self.seed()
        self.assertEqual(await self.queue(), ["old-partial", "dealer", "new", "mid"])

    async def test_a_current_reading_a_recent_attempt_and_repeated_failures_leave_the_queue(self):
        ids = await self.seed()
        await self.execute("UPDATE listings SET description_facts = %s::jsonb WHERE external_id = 'new'",
                           '{"source": "llm", "v": %d}' % VERSION)
        await self.execute("UPDATE listings SET description_facts = %s::jsonb WHERE external_id = 'mid'",
                           '{"source": "llm", "v": %d}' % (VERSION - 1))        # an old version is read again
        await self.execute("INSERT INTO description_llm_runs (listing_id, input_hash, started_at, error) "
                           "VALUES (%s, 'v2:x', now() - interval '2 hours', 'LLMError')", ids["dealer"])
        self.assertEqual(await self.queue(), ["old-partial", "mid"])           # the dealer's attempt is a day's rest
        await self.execute("UPDATE description_llm_runs SET started_at = now() - interval '2 days'")
        await self.execute("INSERT INTO description_llm_runs (listing_id, input_hash, started_at, error) "
                           "SELECT %s, 'v2:y' || g, now() - interval '3 days', 'LLMTimeout' FROM generate_series(1, 2) g",
                           ids["dealer"])
        self.assertEqual(await self.queue(), ["old-partial", "mid"])           # three failures this week
        await self.execute("DELETE FROM description_llm_runs WHERE listing_id = %s AND input_hash = 'v2:y2'",
                           ids["dealer"])
        self.assertEqual(await self.queue(), ["old-partial", "dealer", "mid"])

    async def test_a_listing_without_a_description_or_gone_is_not_read(self):
        await self.seed()
        await self.execute("UPDATE listings SET description = '' WHERE external_id = 'new'")
        await self.execute("UPDATE listings SET status = 'gone' WHERE external_id = 'mid'")
        self.assertEqual(await self.queue(), ["old-partial", "dealer"])

    async def test_attempts_left_counts_the_last_day_of_the_ledger(self):
        ids = await self.seed()
        await self.execute("INSERT INTO description_llm_runs (listing_id, input_hash, started_at) VALUES "
                           "(%s, 'v2:a', now()), (%s, 'v2:b', now() - interval '2 days')", ids["new"], ids["new"])
        self.assertEqual(await repo.description_attempts_left(5), 4)
        self.assertEqual(await repo.description_attempts_left(1), 0)


class LedgerTokensTests(IngestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        repo._has_llm_tokens = None                         # asked again for this database
        self.addCleanup(setattr, repo, "_has_llm_tokens", None)
        self.addCleanup(setattr, repo, "_llm_tokens_checked_at", 0.0)
        await ingest([card("t1")], geocode=None)
        [row] = await self.rows("SELECT id FROM listings WHERE external_id = 't1'")
        self.lid = row["id"]

    async def test_the_tokens_of_a_call_are_kept_and_a_call_without_them_leaves_them_null(self):
        first = await repo.reserve_description_run(self.lid, "v2:a", 10)
        await repo.finish_description_run(first, error=None, input_tokens=900, output_tokens=120)
        second = await repo.reserve_description_run(self.lid, "v2:b", 10)
        await repo.finish_description_run(second, error="LLMError")
        rows = await self.rows("SELECT id, input_tokens, output_tokens, error, completed_at FROM description_llm_runs "
                               "ORDER BY id")
        self.assertEqual([(r["input_tokens"], r["output_tokens"], r["error"]) for r in rows],
                         [(900, 120, None), (None, None, "LLMError")])
        self.assertTrue(all(r["completed_at"] for r in rows))

    async def test_the_ledger_stays_closed_to_users_with_the_new_columns(self):
        [r] = await self.rows("SELECT has_table_privilege('authenticated', 'description_llm_runs', 'SELECT') AS u, "
                              "has_column_privilege('anon', 'description_llm_runs', 'input_tokens', 'SELECT') AS a")
        self.assertEqual((r["u"], r["a"]), (False, False))
