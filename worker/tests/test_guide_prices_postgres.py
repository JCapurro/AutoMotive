"""The daily refresh of the guides' price tables against Postgres: the published guides, the
record of the run and once a day (pipeline/guide_prices.py, migration 20270202120000)."""
from datetime import datetime, timedelta, timezone
from unittest import mock

import pytest
from psycopg.types.json import Jsonb

import db
from db.repos.config import clear_config_cache
from pgcase import PostgresTestCase, requires_db
from pipeline import guide_prices as job

pytestmark = [pytest.mark.db, requires_db]


class GuidePricesTests(PostgresTestCase):
    async def rows(self, sql, *params):
        async with db.connection() as cx:
            cur = await cx.execute(sql, params)
            return await cur.fetchall() if cur.description else []

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.before = (await self.rows("SELECT value FROM app_config WHERE key = 'guide_prices'"))[0]["value"]
        await self.switch({"enabled": True, "min_n": 8, "min_years": 2})

    async def asyncTearDown(self):
        await self.switch(self.before)
        await super().asyncTearDown()

    async def switch(self, value):
        await self.rows("UPDATE app_config SET value = %s WHERE key = 'guide_prices'", Jsonb(value))
        clear_config_cache()

    async def go(self, html, now, **kw):
        async def fetch(url):
            return html
        return await job.run_guide_prices(now=now, fetch=fetch, base="https://example.test", pause=0, wait=0, **kw)

    async def test_records_the_run_and_does_not_repeat_it_that_day(self):
        published = await job.repo.published_models()
        now = datetime.now(timezone.utc).astimezone(job.AR).replace(hour=23, minute=59)
        with mock.patch.object(job.config, "GUIDE_PRICES_REFRESH_HOUR", "00:00"):
            result = await self.go("sin bloque", now)
            self.assertEqual(result["status"], "ok")               # no listings: no guide has a table
            self.assertEqual(result["without_data"], len(published))
            self.assertIsNone(await self.go("sin bloque", now))
        runs = await self.rows("SELECT status, pages, problems FROM guide_price_refresh_runs")
        self.assertEqual(runs, [{"status": "ok", "pages": len(published), "problems": []}])

    async def test_has_table_asks_the_database_function(self):
        self.assertFalse(await job.repo.has_table("Nadie", "Nada", None, None))

    async def test_a_failed_run_is_recorded_with_its_error(self):
        with mock.patch.object(job.repo, "published_models", mock.AsyncMock(side_effect=RuntimeError("boom"))):
            result = await self.go("", datetime.now(timezone.utc) + timedelta(days=1), force=True)
        self.assertEqual(result["status"], "failed")
        run = (await self.rows("SELECT status, error FROM guide_price_refresh_runs"))[0]
        self.assertEqual(run["status"], "failed")
        self.assertIn("boom", run["error"])
        self.assertTrue(await self.rows("SELECT 1 FROM pipeline_errors WHERE stage = 'guide_prices'"))
