"""«¿Está bien de precio?», fase 2 on Postgres: a queued link is read,
ingested as old stock that nobody is notified of, marked for re-reading, and
ended when Mercado Libre says so; a paused source answers 'paused'."""
from __future__ import annotations

import pytest
from psycopg.types.json import Jsonb

import db
from collectors.base import CollectorBlocked, ListingDetail
from db.repos import config as app_config
from pgcase import requires_db
from pipeline import breaker, price_lookup

from test_ingest_postgres import FakeSource, IngestCase, card

pytestmark = [pytest.mark.db, requires_db]

ID = "MLA1436925521"
URL = f"https://auto.mercadolibre.com.ar/MLA-1436925521-_JM"


class PriceLookupCase(IngestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        breaker.clear()
        self.addCleanup(breaker.clear)
        [row] = await self.rows("SELECT value FROM app_config WHERE key = 'price_lookup'")
        self.saved = row["value"]
        await self.execute("UPDATE app_config SET value = value || '{\"enabled\": true}' WHERE key = 'price_lookup'")
        app_config.clear_config_cache()

    async def asyncTearDown(self) -> None:
        await self.execute("UPDATE app_config SET value = %s WHERE key = 'price_lookup'", Jsonb(self.saved))
        await super().asyncTearDown()

    async def execute(self, sql: str, *params) -> None:
        async with db.connection() as cx:
            await cx.execute(sql, params)

    async def ask(self, external_id: str = ID, url: str = URL):
        [row] = await self.rows("SELECT price_lookup_request(%s, %s) AS id", external_id, url)
        return row["id"]

    async def request(self, request_id) -> dict:
        [row] = await self.rows("SELECT * FROM price_lookup_requests WHERE id = %s", request_id)
        return row

    def page(self, url: str = URL, **kw) -> None:
        FakeSource.details[url] = ListingDetail(url, listing=card(ID, url=url, **kw))

    async def test_a_new_ad_is_ingested_matched_quietly_and_marked(self):
        alert = await self.fiesta_alert()
        self.page()
        request_id = await self.ask()
        self.assertTrue(await price_lookup.handle_next(None))
        listing = await self.listing(ID)
        done = await self.request(request_id)
        self.assertEqual((done["status"], done["listing_id"]), ("done", listing["id"]))
        self.assertIn("_on_demand", listing["attributes"])
        self.assertEqual((listing["make"], listing["model"]), ("Ford", "Fiesta"))
        self.assertFalse(await price_lookup.handle_next(None))
        self.assertEqual(await self.rows("SELECT id FROM notifications"), [])
        self.assertIsNotNone(alert)

    async def test_the_searches_of_the_model_get_it_as_old_stock(self):
        alert = await self.fiesta_alert()
        self.page()
        await self.ask()
        notifier = price_lookup.Notifier({})
        self.assertTrue(await price_lookup.handle_next(notifier))
        matches = await self.rows("SELECT is_backfill FROM matches WHERE search_profile_id = %s", alert)
        self.assertEqual([m["is_backfill"] for m in matches], [True])

    async def test_an_ended_ad_never_stored(self):
        FakeSource.details[URL] = ListingDetail(URL, gone=True, gone_reason="404")
        request_id = await self.ask()
        await price_lookup.handle_next(None)
        self.assertEqual((await self.request(request_id))["status"], "gone")
        self.assertEqual(await self.rows("SELECT id FROM listings"), [])

    async def test_not_a_car(self):
        self.page(anio=None)
        request_id = await self.ask()
        await price_lookup.handle_next(None)
        self.assertEqual((await self.request(request_id))["status"], "not_car")
        self.assertEqual(await self.rows("SELECT id FROM listings"), [])

    async def test_a_block_pauses_the_source_and_the_next_one_is_not_fetched(self):
        FakeSource.details[URL] = CollectorBlocked("login required")
        first = await self.ask()
        await price_lookup.handle_next(None)
        self.assertEqual((await self.request(first))["status"], "paused")
        self.assertTrue(breaker.paused("mercadolibre"))
        second = await self.ask("MLA1436925522", URL.replace("521", "522"))     # no page: fetching would fail
        await price_lookup.handle_next(None)
        self.assertEqual((await self.request(second))["status"], "paused")

    async def test_a_request_nobody_waits_for_anymore_fails_unread(self):
        request_id = await self.ask()
        await self.execute("UPDATE price_lookup_requests SET created_at = now() - interval '5 minutes'")
        self.assertFalse(await price_lookup.handle_next(None))
        self.assertEqual((await self.request(request_id))["status"], "failed")

    async def test_recheck_reads_the_unseen_ones_and_ends_them(self):
        self.page()
        await self.ask()
        await price_lookup.handle_next(None)
        self.assertEqual((await price_lookup.recheck()).events, [])           # just read: nothing to do
        await self.execute("UPDATE listings SET last_seen_at = now() - interval '3 days', "
                           "detail_checked_at = now() - interval '3 days'")
        FakeSource.details[URL] = ListingDetail(URL, gone=True, gone_reason="publicacion finalizada")
        result = await price_lookup.recheck()
        self.assertEqual([e.kind for e in result.events], ["listing_gone"])
        self.assertEqual((await self.listing(ID))["status"], "gone")
