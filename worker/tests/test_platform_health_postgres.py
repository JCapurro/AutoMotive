from datetime import datetime, timezone
from uuid import uuid4

import pytest

import db
from pgcase import PostgresTestCase, requires_db
from tools.platform_health import (COLLECTORS_SQL, SEARCH_WAIT_MINUTES, WAITING_SEARCHES_SQL, collector_checks,
                                   waiting_check)

pytestmark = [pytest.mark.db, requires_db]


class HealthDatabaseTests(PostgresTestCase):
    async def test_shared_inventory_targets_are_monitored_for_selected_profiles(self):
        async with db.connection() as cx:
            user = await (await cx.execute(
                "INSERT INTO auth.users(id,email,created_at,updated_at) VALUES (gen_random_uuid(),%s,now(),now()) RETURNING id",
                (f'{uuid4()}@automotive.test',))).fetchone()
            await cx.execute(
                "INSERT INTO search_profiles(user_id,name,filters) VALUES (%s,'Inventory health',"
                "'{\"make\":\"Ford\",\"model\":\"Fiesta\",\"sources\":[\"onlycarsusados\"]}')", (user['id'],))
            for source in ('onlycarsusados', 'sc_clasificados'):
                await cx.execute(
                    'INSERT INTO sources(id,name,crawl_interval_seconds) VALUES (%s,%s,7200) '
                    'ON CONFLICT(id) DO NOTHING', (source, source))
                await cx.execute(
                    "INSERT INTO crawl_targets(source,query) VALUES (%s,'{\"inventory\":true}')", (source,))
            rows = await (await cx.execute(COLLECTORS_SQL, {'history':3})).fetchall()
            self.assertEqual([row['source'] for row in rows], ['onlycarsusados'])

    async def test_only_enabled_accessible_search_targets_are_monitored(self):
        async with db.connection() as cx:
            user = await (await cx.execute("INSERT INTO auth.users(id,email,created_at,updated_at) VALUES (gen_random_uuid(),%s,now(),now()) RETURNING id",
                                          (f'{uuid4()}@automotive.test',))).fetchone()
            await cx.execute("INSERT INTO search_profiles(user_id,name,filters) VALUES (%s,'Health fixture','{\"make\":\"Ford\",\"model\":\"Fiesta\",\"sources\":[\"kavak\"]}')", (user['id'],))
            for source in ('kavak', 'facebook'):
                await cx.execute("INSERT INTO crawl_targets(source,make,model) VALUES (%s,'Ford','Fiesta')", (source,))
            target = await (await cx.execute("SELECT id FROM crawl_targets WHERE source='kavak'")).fetchone()
            for _ in range(3):
                await cx.execute("INSERT INTO collector_runs(source,target_id,status,finished_at,error) VALUES ('kavak',%s,'failed',now(),'RuntimeError: login wall')", (target['id'],))
            rows = await (await cx.execute(COLLECTORS_SQL, {'history':3})).fetchall()
            self.assertEqual([r['source'] for r in rows], ['kavak'])
            self.assertIn('login wall', collector_checks(rows, datetime.now(timezone.utc))['collector:kavak'])
            await cx.execute("UPDATE search_profiles SET enabled=false WHERE user_id=%s", (user['id'],))
            self.assertEqual(await (await cx.execute(COLLECTORS_SQL, {'history':3})).fetchall(), [])

    async def test_a_search_that_waits_too_long_for_its_results_is_reported(self):
        async with db.connection() as cx:
            user = await (await cx.execute(
                "INSERT INTO auth.users(id,email,created_at,updated_at) VALUES (gen_random_uuid(),%s,now(),now()) RETURNING id",
                (f'{uuid4()}@automotive.test',))).fetchone()
            sp = await (await cx.execute(
                "INSERT INTO search_profiles(user_id,name,filters) VALUES (%s,'Waiting','{\"make\":\"Ford\",\"model\":\"Fiesta\"}') "
                "RETURNING id", (user['id'],))).fetchone()

            async def waiting():
                return [r['id'] for r in await (await cx.execute(
                    WAITING_SEARCHES_SQL, (SEARCH_WAIT_MINUTES,))).fetchall()]

            async def change(assignments):
                await cx.execute(f"UPDATE search_profiles SET {assignments} WHERE id=%s", (sp['id'],))

            self.assertEqual(await waiting(), [])                              # just created
            await change("created_at = now() - interval '21 minutes'")
            self.assertEqual(await waiting(), [sp['id']])
            await change("bootstrapped_at = now(), rematch_requested_at = NULL")
            self.assertEqual(await waiting(), [])
            await change("rematch_requested_at = now()")                       # an old search just edited
            self.assertEqual(await waiting(), [])
            await change("rematch_requested_at = now() - interval '21 minutes'")
            self.assertEqual(await waiting(), [sp['id']])
            await change("enabled = false")
            self.assertEqual(await waiting(), [])

    def test_the_message_names_the_oldest_search(self):
        self.assertIsNone(waiting_check([]))
        since = datetime(2026, 12, 13, 2, 45, tzinfo=timezone.utc)
        self.assertIn("la primera es la 1318, desde el 12/12 23:45", waiting_check([{'id': 1318, 'since': since}]))

    async def test_browser_roles_cannot_read_health_snapshot(self):
        async with db.connection() as cx:
            grants = await (await cx.execute("SELECT has_table_privilege('anon','public.platform_health_checks','SELECT') AS anonymous, has_table_privilege('authenticated','public.platform_health_checks','SELECT') AS signed_in, has_table_privilege('service_role','public.platform_health_checks','SELECT') AS server")).fetchone()
            self.assertEqual(grants, {'anonymous':False, 'signed_in':False, 'server':True})
            security = await (await cx.execute("SELECT relrowsecurity FROM pg_class WHERE oid='public.platform_health_checks'::regclass")).fetchone()
            self.assertTrue(security['relrowsecurity'])
