"""The plan emails against an isolated local database (docs/MAILS_DE_PLAN.md).

Audiences, claims, the ledger and the events run for real; Resend is httpx's
MockTransport. The database clock decides who is due, so the tests move the
trials in time (profiles.free_trial_started_at) and pass `now` only for the
Argentine send hours and the daily cap. Run with
    TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:54322/<name>_test pytest
"""
from __future__ import annotations

import json
import re
from datetime import datetime, time, timedelta
from uuid import uuid4

import httpx
import pytest
from psycopg.types.json import Jsonb

import db
from db.repos import config as app_config
from db.repos import lifecycle_emails as repo
from notifications.channels.email import ResendEmailChannel
from notifications.lifecycle import DEFAULTS, run_lifecycle_emails
from notifications.links import Links
from notifications.service import AR
from pgcase import PostgresTestCase, requires_db

pytestmark = [pytest.mark.db, requires_db]

LINKS = Links("https://automotive.app")
SENDER = "Ese Auto <hola@automotive.test>"
CONFIG_KEYS = ("plan_limits", "commercial_pilot", "lifecycle_emails", "pro_offer", "trial_reserve")


def art(hour: int, minute: int = 0, *, days: int = 0) -> datetime:
    """Today in Argentina (plus `days`) at hour:minute, Argentine time."""
    return datetime.combine(datetime.now(AR).date() + timedelta(days=days), time(hour, minute), tzinfo=AR)


class LifecycleCase(PostgresTestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        async with db.connection() as cx:
            self.saved = await (await cx.execute(
                "SELECT key, value FROM app_config WHERE key = ANY(%s)", (list(CONFIG_KEYS),))).fetchall()
            await cx.execute("UPDATE app_config SET value = jsonb_set(value, '{enforced}', 'true') "
                             " WHERE key = 'plan_limits'")
            await cx.execute("UPDATE app_config SET value = '{\"enabled\": true}' WHERE key = 'commercial_pilot'")
            await cx.execute("INSERT INTO app_config (key, value) VALUES ('lifecycle_emails', %s) "
                             "ON CONFLICT (key) DO UPDATE SET value = excluded.value", (Jsonb(DEFAULTS),))
            await cx.execute("DELETE FROM lifecycle_emails")
        app_config.clear_config_cache()

        self.requests: list[httpx.Request] = []
        self.statuses: list[int] = []

        def resend(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            status = self.statuses.pop(0) if self.statuses else 200
            if status == 200:
                return httpx.Response(200, json={"id": f"email_{len(self.requests)}"})
            return httpx.Response(status, json={"message": "nope"})

        client = httpx.AsyncClient(transport=httpx.MockTransport(resend))
        self.addAsyncCleanup(client.aclose)
        self.channel = ResendEmailChannel("re_test", SENDER, LINKS, client=client)
        self.admin = await self.account(trial_ended_hours_ago=None, admin=True)

    async def asyncTearDown(self) -> None:
        async with db.connection() as cx:
            for row in self.saved:
                await cx.execute("UPDATE app_config SET value = %s WHERE key = %s", (Jsonb(row["value"]), row["key"]))
        app_config.clear_config_cache()
        await super().asyncTearDown()

    # -- helpers -----------------------------------------------------------

    async def rows(self, sql: str, *params, actor: str | None = None) -> list[dict]:
        async with db.connection() as cx:
            if actor:
                await cx.execute("SELECT set_config('request.jwt.claim.sub', %s, true)", (actor,))
                await cx.execute("SET LOCAL ROLE authenticated")
            cursor = await cx.execute(sql, params)
            return await cursor.fetchall() if cursor.description else []

    async def account(self, *, trial_ended_hours_ago: float | None = 1, admin: bool = False) -> str:
        """A user (profile through handle_new_user) whose 72 h trial ended that long ago."""
        [row] = await self.rows(
            "INSERT INTO auth.users (instance_id, id, aud, role, email, created_at, updated_at) "
            "VALUES ('00000000-0000-0000-0000-000000000000', gen_random_uuid(), 'authenticated', "
            "        'authenticated', %s, now(), now()) RETURNING id::text AS id", f"{uuid4()}@automotive.test")
        if admin:
            await self.rows("UPDATE profiles SET role = 'admin' WHERE id = %s", row["id"])
        if trial_ended_hours_ago is not None:
            await self.started(row["id"], 72 + trial_ended_hours_ago)
        return row["id"]

    async def started(self, user: str, hours_ago: float) -> None:
        """The trial started that long ago (72 h later it ends)."""
        await self.rows("UPDATE profiles SET free_trial_started_at = now() - make_interval(secs => %s) "
                        " WHERE id = %s", hours_ago * 3600, user)

    async def search(self, user: str, model: str = "Fiesta", make: str = "Ford") -> int:
        """An enabled search, created without the plan triggers (the trial clock is set by the test)."""
        async with db.connection() as cx:
            await cx.execute("SET LOCAL session_replication_role = replica")
            [row] = await (await cx.execute(
                "INSERT INTO search_profiles (user_id, name, filters, enabled) VALUES (%s, %s, %s, true) RETURNING id",
                (user, f"{make} {model}", Jsonb({"make": make, "model": model})))).fetchall()
        return row["id"]

    async def match(self, profile: int, *, level: str = "good", hours_ago: float = 1, backfill: bool = False,
                    admitted: bool = True) -> None:
        """A stored match, without the plan guard (its time is set by the test); `admitted`:
        in the trial's quota (free_trial_results), so the trial shows it."""
        async with db.connection() as cx:
            await cx.execute("SET LOCAL session_replication_role = replica")
            n = uuid4().hex[:10]
            [listing] = await (await cx.execute(
                "INSERT INTO listings (source, external_id, url, title, make, model) "
                "VALUES ('mercadolibre', %s, %s, 'Ford Fiesta', 'Ford', 'Fiesta') RETURNING id",
                (n, f"https://example.test/{n}"))).fetchall()
            await cx.execute(
                "INSERT INTO matches (search_profile_id, listing_id, score, level, score_breakdown, match_reasons, "
                "                     scoring_version, is_backfill, generated_at) "
                "VALUES (%s, %s, 80, %s, '{}', '{}', 'test', %s, now() - make_interval(secs => %s))",
                (profile, listing["id"], level, backfill, hours_ago * 3600))
            if admitted:
                await cx.execute("INSERT INTO free_trial_results (user_id, listing_id) "
                                 "SELECT user_id, %s FROM search_profiles WHERE id = %s", (listing["id"], profile))

    async def config(self, key: str = "lifecycle_emails", **values) -> None:
        await self.rows("UPDATE app_config SET value = value || %s WHERE key = %s", Jsonb(values), key)
        app_config.clear_config_cache()

    async def send(self, now: datetime | None = None, *, links: Links = LINKS, channel="default") -> int:
        return await run_lifecycle_emails(self.channel if channel == "default" else channel, links,
                                          now=now or art(15))

    async def ledger(self, user: str, kind: str = "trial_ended") -> dict | None:
        found = await self.rows("SELECT * FROM lifecycle_emails WHERE user_id = %s AND kind = %s", user, kind)
        return found[0] if found else None

    async def pay(self, user: str, ref: str = "tx-001", offer: str = "pass_30") -> int:
        [row] = await self.rows("SELECT record_commercial_payment(%s, %s, 'Mercado Pago', %s, now(), null) AS id",
                                user, offer, ref, actor=self.admin)
        return row["id"]

    async def checkout(self, user: str, status: str, *, age_hours: float = 1, sync_error: str | None = None) -> None:
        await self.rows("INSERT INTO billing_checkouts (user_id, offer, offer_version, amount, billing_email, "
                        "                               status, created_at, sync_error) "
                        "VALUES (%s, 'pass_30', 'ars-launch-2026-10', 15000, 'pago@automotive.test', %s, "
                        "        now() - make_interval(secs => %s), %s)",
                        user, status, age_hours * 3600, sync_error)

    async def events(self, user: str, name: str) -> list[dict]:
        return [r["props"] for r in await self.rows(
            "SELECT props FROM events WHERE user_id = %s AND name = %s ORDER BY id", user, name)]

    def emails(self) -> list[dict]:
        return [json.loads(r.content) for r in self.requests]

    def recipients(self) -> list[str]:
        return [e["to"][0] for e in self.emails()]

    async def email_of(self, user: str) -> str:
        [row] = await self.rows("SELECT email FROM profiles WHERE id = %s", user)
        return row["email"]


class TrialEndedTests(LifecycleCase):
    """2.2: when the 72 h trial ends without a purchase."""

    async def test_an_expired_trial_that_never_paid_gets_exactly_one_email(self):
        user = await self.account(trial_ended_hours_ago=1)
        [profile] = await self.rows("SELECT email, email_unsubscribe_token::text AS token FROM profiles "
                                    " WHERE id = %s", user)

        self.assertEqual(await self.send(), 1)

        row = await self.ledger(user)
        [req] = self.requests
        self.assertEqual(req.headers["Idempotency-Key"], f"lifecycle-{row['id']}")
        body = json.loads(req.content)
        self.assertEqual((body["to"], body["from"], body["subject"]), ([profile["email"]], SENDER, "Terminó tu prueba"))
        self.assertEqual(body["headers"], {
            "List-Unsubscribe": f"<https://automotive.app/api/baja?t={profile['token']}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"})
        self.assertIn(f"Seguir por $5.000: https://automotive.app/m/{row['id']}", body["text"])
        self.assertIn("Particular sale $5.000 por 7 días o $15.000 por 30, pago único.", body["text"])
        self.assertIn(f"Dejar de recibir estos emails: https://automotive.app/baja?t={profile['token']}", body["text"])

        self.assertEqual((row["status"], row["provider_id"], row["attempts"], row["error"], row["target"]),
                         ("sent", "email_1", 1, None, "/app/pro?plan=pass_7"))
        self.assertEqual(await self.events(user, "lifecycle_email_sent"),
                         [{"email_id": row["id"], "kind": "trial_ended", "search_profile_id": None}])

    async def test_what_the_trial_found_and_what_was_below_comparables(self):
        user = await self.account(trial_ended_hours_ago=2)
        profile = await self.search(user, "Focus")
        for level in ("high", "high", "good"):
            await self.match(profile, level=level, hours_ago=3)
        await self.match(profile, level="high", hours_ago=1)            # after the trial ended: not counted

        self.assertEqual(await self.send(), 1)
        row = await self.ledger(user)
        self.assertEqual((row["search_profile_id"], row["payload"]),
                         (profile, {"model": "Ford Focus", "found": 3, "below": 2, "hidden": 0, "offer": "pass_7"}))
        [body] = self.emails()
        self.assertEqual(body["subject"], "Terminó tu prueba: encontramos 3 autos para tu búsqueda")
        self.assertIn("En 3 días encontramos 3 autos para tu búsqueda de Ford Focus, y 2 estaban por debajo "
                      "de publicaciones comparables.", body["text"])

    async def test_counts_what_the_trial_showed_and_what_it_hid(self):
        # docs/PRUEBA_HONESTA.md: «found» is what the trial showed; the rest, «y N más con Particular».
        user = await self.account(trial_ended_hours_ago=2)
        shown = await self.search(user, "Focus")
        for level in ("high", "good"):
            await self.match(shown, level=level, hours_ago=3)
        for _ in range(4):
            await self.match(shown, level="high", hours_ago=3, admitted=False)
        hid_all = await self.search(user, "Ka")
        for _ in range(9):
            await self.match(hid_all, hours_ago=3, admitted=False)     # more matches, none shown

        self.assertEqual(await self.send(), 1)
        row = await self.ledger(user)
        self.assertEqual((row["search_profile_id"], row["payload"]),
                         (shown, {"model": "Ford Focus", "found": 2, "below": 1, "hidden": 4, "offer": "pass_7"}))
        [body] = self.emails()
        self.assertEqual(body["subject"], "Terminó tu prueba: encontramos 2 autos para tu búsqueda")
        self.assertIn("En 3 días encontramos 2 autos para tu búsqueda de Ford Focus, y 1 estaba por debajo de "
                      "publicaciones comparables.\nHay 4 más que coincidían y tu prueba no mostraba: podés verlas "
                      "con Particular.", body["text"])

    async def test_leads_to_the_7_day_pass_only_while_it_is_on_sale(self):
        # 20270212120000_post_trial_week.sql: without a usable 7-day pass, the 30-day copy and target.
        with_week = await self.account(trial_ended_hours_ago=2)
        self.assertEqual(await self.send(), 1)
        row = await self.ledger(with_week)
        self.assertEqual((row["target"], row["payload"]["offer"]), ("/app/pro?plan=pass_7", "pass_7"))
        self.assertIn("Particular sale $5.000 por 7 días o $15.000 por 30, pago único.", self.emails()[0]["text"])

        await self.rows("UPDATE app_config SET value = value - 'pass_7' WHERE key = 'pro_offer'")
        app_config.clear_config_cache()
        without = await self.account(trial_ended_hours_ago=1)
        self.assertEqual(await self.send(), 1)
        row = await self.ledger(without)
        self.assertEqual((row["target"], "offer" in row["payload"]), ("/app/pro?plan=pass_30", False))
        text = self.emails()[-1]["text"]
        self.assertIn("Particular sale $15.000 por 30 días, con 3 búsquedas y pago único.", text)
        self.assertIn(f"Seguir con Particular: https://automotive.app/m/{row['id']}", text)

    async def test_never_twice_not_even_after_a_restart(self):
        user = await self.account()
        self.assertEqual(await self.send(), 1)
        self.assertEqual(await self.send(), 0)
        app_config.clear_config_cache()
        await db.close_pool()
        from pgcase import TEST_DATABASE_URL
        await db.open_pool(TEST_DATABASE_URL, max_size=2)
        self.assertEqual(await self.send(art(10, days=1)), 0)
        self.assertEqual(len(self.requests), 1)
        self.assertEqual((await self.ledger(user))["status"], "sent")

    async def test_a_trial_still_running_gets_nothing(self):
        user = await self.account(trial_ended_hours_ago=-1)     # ends in an hour
        self.assertEqual(await self.send(), 0)
        self.assertIsNone(await self.ledger(user))

    async def test_paid_accounts_get_nothing(self):
        paid = await self.account()
        await self.pay(paid)
        granted = await self.account()      # a plan without a payment row (e.g. set by hand)
        await self.rows("UPDATE profiles SET plan = 'pass', plan_expires_at = now() + interval '10 days' "
                        " WHERE id = %s", granted)
        self.assertEqual(await self.send(), 0)
        self.assertEqual(self.requests, [])
        self.assertIsNone(await self.ledger(paid))
        self.assertIsNone(await self.ledger(granted))

    async def test_a_refunded_payment_still_counts_as_bought(self):
        user = await self.account()
        payment = await self.pay(user)
        await self.rows("SELECT refund_commercial_payment(%s, 'refund-001')", payment, actor=self.admin)
        self.assertEqual(await self.send(), 0)
        self.assertIsNone(await self.ledger(user))

    async def test_admins_and_opted_out_accounts_get_nothing(self):
        admin = await self.account(admin=True)
        opted_out = await self.account()
        await self.rows("UPDATE profiles SET default_channels = '{web}' WHERE id = %s", opted_out)
        no_email = await self.account()
        await self.rows("UPDATE profiles SET email = NULL WHERE id = %s", no_email)
        self.assertEqual(await self.send(), 0)
        for user in (admin, opted_out, no_email):
            self.assertIsNone(await self.ledger(user))

    async def test_nothing_in_the_open_pilot_or_with_checkout_closed(self):
        user = await self.account()
        await self.config("plan_limits", enforced=False)
        self.assertEqual(await self.send(), 0)
        await self.config("plan_limits", enforced=True)
        await self.config("commercial_pilot", enabled=False)
        self.assertEqual(await self.send(), 0)
        self.assertIsNone(await self.ledger(user))
        await self.config("commercial_pilot", enabled=True)
        self.assertEqual(await self.send(), 1)

    async def test_an_open_checkout_blocks_an_abandoned_one_does_not(self):
        pending = await self.account(trial_ended_hours_ago=3)
        await self.checkout(pending, "pending", age_hours=2)
        authorized = await self.account(trial_ended_hours_ago=3)
        await self.checkout(authorized, "authorized", age_hours=200)
        unsynced = await self.account(trial_ended_hours_ago=3)
        await self.checkout(unsynced, "pending", age_hours=100, sync_error="timeout")
        abandoned = await self.account(trial_ended_hours_ago=3)
        await self.checkout(abandoned, "pending", age_hours=73)
        failed = await self.account(trial_ended_hours_ago=3)
        await self.checkout(failed, "failed", age_hours=2, sync_error="rejected")

        self.assertEqual(await self.send(), 2)
        self.assertCountEqual(self.recipients(), [await self.email_of(abandoned), await self.email_of(failed)])
        for user in (pending, authorized, unsynced):
            self.assertIsNone(await self.ledger(user))

    async def test_long_expired_trials_are_never_mailed(self):
        """A rollout, or re-enabling plan_limits.enforced, must not mail old trials."""
        old = await self.account(trial_ended_hours_ago=49)
        recent = await self.account(trial_ended_hours_ago=47)
        self.assertEqual(await self.send(), 1)
        self.assertEqual(self.recipients(), [await self.email_of(recent)])
        self.assertIsNone(await self.ledger(old))


class TrialNoMatchesTests(LifecycleCase):
    """2.1: 24 h into the trial without a new match."""

    async def test_a_quiet_first_day_gets_the_email_with_a_link_to_its_filters(self):
        user = await self.account(trial_ended_hours_ago=None)
        profile = await self.search(user, "Cruze", "Chevrolet")
        await self.started(user, 25)
        await self.match(profile, level="high", hours_ago=24.5, backfill=True)    # stored at creation: not new

        self.assertEqual(await self.send(), 1)
        row = await self.ledger(user, "trial_no_matches")
        self.assertEqual((row["search_profile_id"], row["payload"], row["target"]),
                         (profile, {"model": "Chevrolet Cruze"}, f"/app/searches/{profile}/edit"))
        [body] = self.emails()
        self.assertEqual(body["subject"], "Tu búsqueda de Chevrolet Cruze todavía no tuvo coincidencias nuevas")
        self.assertIn(f"Ajustar filtros: https://automotive.app/m/{row['id']}", body["text"])
        self.assertEqual(await self.send(), 0)

    async def test_a_new_match_means_no_email(self):
        user = await self.account(trial_ended_hours_ago=None)
        profile = await self.search(user)
        await self.started(user, 25)
        await self.match(profile, hours_ago=2)
        self.assertEqual(await self.send(), 0)
        self.assertIsNone(await self.ledger(user, "trial_no_matches"))

    async def test_not_before_24_hours_nor_after_the_trial(self):
        early = await self.account(trial_ended_hours_ago=None)
        await self.search(early)
        await self.started(early, 23)
        ended = await self.account(trial_ended_hours_ago=None)
        await self.search(ended)
        await self.started(ended, 73)
        self.assertEqual(await self.send(), 1)                   # only the end of `ended`'s trial
        self.assertIsNone(await self.ledger(early, "trial_no_matches"))
        self.assertIsNone(await self.ledger(ended, "trial_no_matches"))
        self.assertEqual((await self.ledger(ended))["status"], "sent")

    async def test_each_kind_once_across_the_trial(self):
        user = await self.account(trial_ended_hours_ago=None)
        await self.search(user)
        await self.started(user, 25)
        self.assertEqual(await self.send(), 1)
        await self.started(user, 73)
        self.assertEqual(await self.send(art(16)), 1)
        self.assertEqual(await self.send(art(17)), 0)
        self.assertEqual([e["subject"].split(":")[0] for e in self.emails()],
                         ["Tu búsqueda de Ford Fiesta todavía no tuvo coincidencias nuevas", "Terminó tu prueba"])

    async def test_a_kind_can_be_turned_off(self):
        user = await self.account(trial_ended_hours_ago=None)
        await self.search(user)
        await self.started(user, 25)
        await self.config(kinds={"trial_no_matches": False, "trial_ended": True})
        self.assertEqual(await self.send(), 0)
        self.assertIsNone(await self.ledger(user, "trial_no_matches"))


class PassExpiryTests(LifecycleCase):
    """2.3: 5 days before a Particular pass ends, and on its last day."""

    async def pass_user(self, ends_sql: str) -> str:
        """A Particular pass set by hand, ending at `ends_sql` (it started 30 days before)."""
        user = await self.account(trial_ended_hours_ago=None)
        await self.rows(f"UPDATE profiles SET plan = 'pass', plan_expires_at = {ends_sql} WHERE id = %s", user)
        return user

    async def test_five_days_before_with_what_the_pass_found(self):
        user = await self.pass_user("now() + interval '4 days 20 hours'")
        profile = await self.search(user, "Corolla", "Toyota")
        for level, hours in (("high", 100), ("good", 50), ("high", 800)):     # the last one is before the pass
            await self.match(profile, level=level, hours_ago=hours)

        self.assertEqual(await self.send(), 1)
        row = await self.ledger(user, "pass_expiring")
        [ends] = await self.rows("SELECT extract(epoch from plan_expires_at)::bigint::text AS key FROM profiles WHERE id = %s", user)
        self.assertEqual((row["event_key"], row["target"], row["payload"]["found"], row["payload"]["below"], row["payload"]["ended"]),
                         (ends["key"], "/app/pro?plan=pass_30", 2, 1, False))
        self.assertEqual((row["payload"]["offer"], row["payload"]["days_left"]), ("pass_30", 5))
        [body] = self.emails()
        self.assertEqual(body["subject"], "Te quedan 5 días de Ese Auto")
        self.assertIn("Desde que activaste Particular encontramos 2 autos, 1 por debajo de comparables.", body["text"])
        self.assertIn(f"Extender 30 días: https://automotive.app/m/{row['id']}", body["text"])
        self.assertEqual(await self.send(), 0)

    async def week_pass(self, ends_sql: str) -> str:
        """A 7-day pass that was paid for, ending at `ends_sql`."""
        user = await self.pass_user(ends_sql)
        await self.rows("INSERT INTO commercial_payments (user_id, offer, offer_version, amount, currency, provider, "
                        "  reference, paid_at, period_start, period_end) "
                        f"SELECT id, 'pass_7', 'v', 5000, 'ARS', 'Mercado Pago', 'tx-' || id, plan_expires_at - interval '7 days', "
                        "        plan_expires_at - interval '7 days', plan_expires_at FROM profiles WHERE id = %s", user)
        return user

    async def test_a_7_day_pass_two_days_before_offers_7_more(self):
        user = await self.week_pass("now() + interval '1 day 20 hours'")
        profile = await self.search(user, "Corolla", "Toyota")
        for level, hours in (("high", 30), ("good", 20), ("high", 300)):      # the last one is before the pass
            await self.match(profile, level=level, hours_ago=hours)

        self.assertEqual(await self.send(), 1)
        row = await self.ledger(user, "pass_expiring")
        self.assertEqual((row["target"], row["payload"]["offer"], row["payload"]["days_left"], row["payload"]["found"],
                          row["payload"]["below"]), ("/app/pro?plan=pass_7", "pass_7", 2, 2, 1))
        [body] = self.emails()
        self.assertEqual(body["subject"], "Te quedan 2 días de Ese Auto")
        self.assertIn("extendé 7 días más por $5.000, o 30 por $15.000: se suman a tu vencimiento.", body["text"])
        self.assertIn(f"Extender 7 días: https://automotive.app/m/{row['id']}", body["text"])
        self.assertEqual(await self.send(), 0)

    async def test_a_7_day_pass_gets_it_neither_five_days_before_nor_on_its_last_full_day(self):
        early = await self.week_pass("now() + interval '4 days 20 hours'")
        late = await self.week_pass("now() + interval '23 hours'")
        await self.send()               # the late one may get «hoy vence», never this one
        for user in (early, late):
            self.assertIsNone(await self.ledger(user, "pass_expiring"))

    async def test_the_last_day_of_a_7_day_pass_leads_to_the_same_pass(self):
        user = await self.week_pass("(date_trunc('day', now() at time zone 'America/Argentina/Buenos_Aires') "
                                    " + interval '23 hours 59 minutes') at time zone 'America/Argentina/Buenos_Aires'")
        await self.send()
        row = await self.ledger(user, "pass_expires_today")
        self.assertEqual((row["target"], row["payload"]["offer"]), ("/app/pro?plan=pass_7", "pass_7"))
        self.assertNotIn("days_left", row["payload"])

    async def test_a_30_day_pass_extended_with_7_days_keeps_its_five_days_and_offers_7(self):
        user = await self.pass_user("now() + interval '4 days 20 hours'")
        await self.rows("INSERT INTO commercial_payments (user_id, offer, offer_version, amount, currency, provider, "
                        "  reference, paid_at, period_start, period_end) "
                        "SELECT id, o.offer, 'v', 1, 'ARS', 'Mercado Pago', 'tx-' || o.offer, o.s, o.s, o.e FROM profiles p, "
                        "LATERAL (VALUES ('pass_30', p.plan_expires_at - interval '37 days', p.plan_expires_at - interval '7 days'), "
                        "                ('pass_7', p.plan_expires_at - interval '7 days', p.plan_expires_at)) o(offer, s, e) "
                        "WHERE p.id = %s", user)
        self.assertEqual(await self.send(), 1)
        row = await self.ledger(user, "pass_expiring")
        self.assertEqual((row["target"], row["payload"]["offer"], row["payload"]["days_left"]), ("/app/pro?plan=pass_7", "pass_7", 5))

    async def test_not_too_early_nor_too_late_and_never_for_agencia(self):
        early = await self.pass_user("now() + interval '6 days'")
        late = await self.pass_user("now() + interval '3 days'")
        agency = await self.pass_user("now() + interval '4 days 20 hours'")
        await self.rows("UPDATE profiles SET plan = 'pro' WHERE id = %s", agency)
        self.assertEqual(await self.send(), 0)
        for user in (early, late, agency):
            self.assertIsNone(await self.ledger(user, "pass_expiring"))

    async def test_the_last_day(self):
        user = await self.pass_user("(date_trunc('day', now() at time zone 'America/Argentina/Buenos_Aires') "
                                    " + interval '23 hours 59 minutes') at time zone 'America/Argentina/Buenos_Aires'")
        self.assertEqual(await self.send(), 1)
        row = await self.ledger(user, "pass_expires_today")
        self.assertFalse(row["payload"]["ended"])
        [body] = self.emails()
        self.assertEqual(body["subject"], "Hoy vence tu acceso a Ese Auto")
        self.assertIn("Desde mañana dejamos de buscar y de avisarte.", body["text"])

    async def test_an_extension_moves_the_end_and_its_emails(self):
        user = await self.pass_user("now() + interval '4 days 20 hours'")
        [claimed] = await repo.claim("pass_expiring", 48, 10)
        # Extended before the email went out: that end no longer applies.
        await self.rows("UPDATE profiles SET plan_expires_at = plan_expires_at + interval '30 days' WHERE id = %s", user)
        self.assertEqual(await self.send(), 0)
        row = await self.ledger(user, "pass_expiring")
        self.assertEqual((row["id"], row["status"], row["error"]), (claimed["id"], "skipped", "not_eligible"))
        # Five days before the new end, its own email.
        await self.rows("UPDATE profiles SET plan_expires_at = now() + interval '4 days 21 hours' WHERE id = %s", user)
        self.assertEqual(await self.send(), 1)
        self.assertEqual(len(await self.rows("SELECT 1 FROM lifecycle_emails WHERE user_id = %s AND kind = 'pass_expiring'", user)), 2)


class CountAfterExpiryTests(LifecycleCase):
    """2.5: 7, 14 and 21 days after access ended, how many new listings matched
    the searches it paused. The crawl side is in test_ingest_postgres.py."""

    async def ended_trial(self, days_ago: float, model: str = "Fiesta", make: str = "Ford") -> tuple[str, int]:
        """An account whose trial ended `days_ago`, with the search that end paused."""
        user = await self.account(trial_ended_hours_ago=days_ago * 24)
        profile = await self.search(user, model, make)
        await self.rows("SELECT expire_commercial_access(%s)", user)
        return user, profile

    async def ended_plan(self, plan: str, days_ago: float) -> tuple[str, int]:
        """An account whose pass (or Agencia) ended `days_ago`, never on trial."""
        user = await self.account(trial_ended_hours_ago=None)
        await self.rows("UPDATE profiles SET plan = %s, plan_expires_at = now() - make_interval(secs => %s) "
                        " WHERE id = %s", plan, days_ago * 86400, user)
        profile = await self.search(user, "Corolla", "Toyota")
        await self.rows("SELECT expire_commercial_access(%s)", user)
        return user, profile

    async def counted(self, user: str, profile: int, n: int, *, high: int = 0, end=None) -> None:
        """n listings counted for the search since its access ended, `high` of them opportunities."""
        if end is None:
            [row] = await self.rows("SELECT count_after_expiry_end(%s) AS t", user)
            end = row["t"]
        for i in range(n):
            ref = uuid4().hex[:10]
            [listing] = await self.rows(
                "INSERT INTO listings (source, external_id, url, title, make, model) "
                "VALUES ('mercadolibre', %s, %s, 'Auto', 'Ford', 'Fiesta') RETURNING id", ref, f"https://example.test/{ref}")
            await self.rows("INSERT INTO expired_search_matches (search_profile_id, listing_id, access_ended_at, level) "
                            "VALUES (%s, %s, %s, %s)", profile, listing["id"], end, "high" if i < high else "good")

    async def event_key(self, user: str, stage: int) -> str:
        [row] = await self.rows("SELECT extract(epoch from count_after_expiry_end(%s))::bigint::text AS k", user)
        return f"{row['k']}:{stage}"

    async def test_day_seven_counts_what_appeared_since_the_end(self):
        user, profile = await self.ended_trial(7 + 2 / 24)
        await self.counted(user, profile, 3, high=1)

        self.assertEqual(await self.send(), 1)
        row = await self.ledger(user, "count_after_expiry")
        self.assertEqual((row["event_key"], row["search_profile_id"], row["target"]),
                         (await self.event_key(user, 7), profile, "/app/pro?plan=pass_7"))
        self.assertEqual({k: row["payload"][k] for k in ("model", "found", "below", "stage")},
                         {"model": "Ford Fiesta", "found": 3, "below": 1, "stage": 7})
        [body] = self.emails()
        self.assertEqual(body["subject"], "Aparecieron 3 autos nuevos para tu búsqueda de Ford Fiesta")
        self.assertIn("Desde que venció tu acceso aparecieron 3 autos nuevos que coinciden con tu búsqueda, "
                      "y 1 está por debajo de comparables.", body["text"])
        self.assertIn(f"Reactivar desde $5.000: https://automotive.app/m/{row['id']}", body["text"])
        self.assertEqual(await self.send(), 0)                  # once per stage

    async def test_nothing_counted_means_no_email_until_something_appears_that_day(self):
        user, profile = await self.ended_trial(7 + 2 / 24)
        self.assertEqual(await self.send(), 0)
        self.assertIsNone(await self.ledger(user, "count_after_expiry"))
        await self.counted(user, profile, 1)
        self.assertEqual(await self.send(), 1)
        self.assertEqual(self.emails()[0]["subject"], "Apareció 1 auto nuevo para tu búsqueda de Ford Fiesta")

    async def test_only_on_days_seven_fourteen_and_twenty_one(self):
        users = {}
        for days in (6.9, 7.1, 8.1, 14.1, 21.1, 22.1):
            user, profile = await self.ended_trial(days)
            await self.counted(user, profile, 2)
            users[days] = user
        self.assertEqual(await self.send(), 3)
        stages = {days: ((await self.ledger(user, "count_after_expiry")) or {}).get("payload", {}).get("stage")
                  for days, user in users.items()}
        self.assertEqual(stages, {6.9: None, 7.1: 7, 8.1: None, 14.1: 14, 21.1: 21, 22.1: None})

    async def test_once_per_account_ever(self):
        # Juan, 26/10/2026: one 2.5 email per account, not one per stage or per end.
        user, profile = await self.ended_trial(14.1)
        await self.counted(user, profile, 2)
        await self.rows("INSERT INTO lifecycle_emails (user_id, kind, event_key, target, status, sent_at) "
                        "VALUES (%s, 'count_after_expiry', 'older-end:7', '/app/pro?plan=pass_30', 'sent', "
                        "        now() - interval '7 days')", user)
        self.assertEqual(await self.send(), 0)
        # A failed or skipped one never arrived: it doesn't count.
        await self.rows("UPDATE lifecycle_emails SET status = 'failed' WHERE user_id = %s", user)
        self.assertEqual(await self.send(), 1)

    async def test_the_search_that_found_the_most_and_only_this_end(self):
        user, fiesta = await self.ended_trial(7.1)
        corolla = await self.search(user, "Corolla", "Toyota")
        await self.rows("SELECT expire_commercial_access(%s)", user)
        await self.counted(user, fiesta, 1)
        await self.counted(user, corolla, 2, high=2)
        # Counted for an older end: not this email's.
        await self.counted(user, fiesta, 5, end=datetime(2026, 1, 1, tzinfo=AR))
        self.assertEqual(await self.send(), 1)
        row = await self.ledger(user, "count_after_expiry")
        self.assertEqual((row["search_profile_id"], row["payload"]["found"], row["payload"]["below"]), (corolla, 2, 2))

    async def test_an_expired_pass_too_but_not_agencia(self):
        pass_user, pass_search = await self.ended_plan("pass", 7.1)
        agency, agency_search = await self.ended_plan("pro", 7.1)
        await self.counted(pass_user, pass_search, 2)
        [end] = await self.rows("SELECT plan_expires_at AS t FROM profiles WHERE id = %s", agency)
        await self.counted(agency, agency_search, 2, end=end["t"])

        self.assertEqual(await self.send(), 1)
        self.assertIsNone(await self.ledger(agency, "count_after_expiry"))
        self.assertEqual(self.emails()[0]["subject"], "Aparecieron 2 autos nuevos para tu búsqueda de Toyota Corolla")
        self.assertEqual([r["search_profile_id"] for r in await self.rows("SELECT * FROM count_after_expiry_searches()")],
                         [pass_search])

    async def test_who_is_counted(self):
        counted, counted_search = await self.ended_trial(3)
        await self.search(counted, "Corolla", "Toyota")           # enabled after the end: not one it paused
        manual, manual_search = await self.ended_trial(3)
        await self.rows("DELETE FROM events WHERE user_id = %s AND name = 'search_paused_by_plan'", manual)
        old, _ = await self.ended_trial(22.1)
        unsubscribed, _ = await self.ended_trial(3)
        await self.rows("UPDATE profiles SET default_channels = '{web}' WHERE id = %s", unsubscribed)
        buyer, _ = await self.ended_trial(3)
        await self.rows("INSERT INTO commercial_payments (user_id, offer, offer_version, amount, currency, provider, "
                        "  reference, paid_at, period_start, period_end, refunded_at) "
                        "VALUES (%s, 'pass_30', 'v', 15000, 'ARS', 'Mercado Pago', 'tx-refunded', now() - interval '20 days', "
                        "        now() - interval '20 days', now() + interval '10 days', now() - interval '19 days')", buyer)

        searches = await self.rows("SELECT search_profile_id, user_id::text AS user_id FROM count_after_expiry_searches()")
        self.assertEqual([(r["search_profile_id"], r["user_id"]) for r in searches], [(counted_search, counted)])
        # Turning the kind off stops the counting (and its crawling) too.
        await self.config(kinds={"count_after_expiry": "false"})
        self.assertEqual(await self.rows("SELECT * FROM count_after_expiry_searches()"), [])
        await self.config(kinds={"count_after_expiry": True})
        await self.config("commercial_pilot", enabled=False)
        self.assertEqual(await self.rows("SELECT * FROM count_after_expiry_searches()"), [])

    async def test_not_while_a_checkout_is_in_progress(self):
        user, profile = await self.ended_trial(7.1)
        await self.counted(user, profile, 2)
        await self.checkout(user, "pending")
        self.assertEqual(await self.send(), 0)
        await self.rows("UPDATE billing_checkouts SET created_at = now() - interval '73 hours' WHERE user_id = %s", user)
        self.assertEqual(await self.send(), 1)

    async def test_buying_stops_them_and_records_the_reactivation(self):
        user, profile = await self.ended_trial(7.1)
        await self.counted(user, profile, 2)
        self.assertEqual(await self.send(), 1)
        row = await self.ledger(user, "count_after_expiry")
        await self.rows("SELECT track_lifecycle_click(%s)", row["id"])
        silent, _ = await self.ended_trial(7.1)                    # never got a count email

        await self.pay(user)
        await self.pay(silent, "tx-silent")
        [event] = await self.events(user, "reactivated_from_count_email")
        self.assertEqual((event["email_id"], event["stage"], event["clicked"], event["days_after_email"]),
                         (row["id"], 7, True, 0))
        self.assertEqual(await self.events(silent, "reactivated_from_count_email"), [])
        [search] = await self.rows("SELECT enabled FROM search_profiles WHERE id = %s", profile)
        self.assertTrue(search["enabled"])                         # 2.4 brings the search back
        self.assertEqual(await self.rows("SELECT * FROM count_after_expiry_searches()"), [])
        # Extending later is not another reactivation.
        await self.pay(user, "tx-002")
        self.assertEqual(len(await self.events(user, "reactivated_from_count_email")), 1)

    async def test_a_count_email_waiting_is_skipped_after_a_purchase(self):
        user, profile = await self.ended_trial(7.1)
        await self.counted(user, profile, 2)
        await repo.claim("count_after_expiry", 48, 10)
        await self.pay(user)
        self.assertEqual(await self.send(), 0)
        row = await self.ledger(user, "count_after_expiry")
        self.assertEqual((row["status"], row["error"]), ("skipped", "not_eligible"))


class SendingTests(LifecycleCase):
    """When and how: send hours, the daily cap, failures."""

    async def test_only_inside_the_send_hours(self):
        user = await self.account()
        for now in (art(8, 59), art(21), art(23, 30), art(3)):
            with self.subTest(now=now):
                self.assertEqual(await self.send(now), 0)
        self.assertIsNone(await self.ledger(user))
        self.assertEqual(await self.send(art(9)), 1)

    async def test_daily_cap_and_the_rest_the_next_day(self):
        await self.config(max_per_day=2)
        users = [await self.account(trial_ended_hours_ago=h) for h in (5, 4, 3)]
        self.assertEqual(await self.send(art(10)), 2)
        self.assertEqual(self.recipients(), [await self.email_of(users[0]), await self.email_of(users[1])])
        self.assertEqual(await self.send(art(18)), 0)          # same Argentine day: cap reached
        self.assertIsNone(await self.ledger(users[2]))
        self.assertEqual(await self.send(art(9, 30, days=1)), 1)
        self.assertEqual(self.recipients()[-1], await self.email_of(users[2]))

    async def test_disabled_without_web_base_url_or_channel_nothing_is_claimed(self):
        """No WEB_BASE_URL means no unsubscribe link: never a plan email without opt-out."""
        user = await self.account()
        await self.config(enabled=False)
        self.assertEqual(await self.send(), 0)
        await self.config(enabled=True)
        self.assertEqual(await self.send(links=Links("")), 0)
        self.assertEqual(await self.send(channel=None), 0)
        self.assertEqual(self.requests, [])
        self.assertIsNone(await self.ledger(user))

    async def test_no_longer_eligible_when_its_turn_comes_is_skipped(self):
        paid = await self.account(trial_ended_hours_ago=2)
        opted_out = await self.account(trial_ended_hours_ago=1)
        claimed = await repo.claim("trial_ended", 48, 10)
        self.assertCountEqual([r["user_id"] for r in claimed], [paid, opted_out])
        await self.pay(paid)
        [token] = await self.rows("SELECT email_unsubscribe_token AS t FROM profiles WHERE id = %s", opted_out)
        await self.rows("SELECT unsubscribe_email(%s)", token["t"])

        self.assertEqual(await self.send(), 0)
        self.assertEqual(self.requests, [])
        for user in (paid, opted_out):
            row = await self.ledger(user)
            self.assertEqual((row["status"], row["error"], row["sent_at"]), ("skipped", "not_eligible", None))

    async def test_pending_beyond_the_window_is_skipped(self):
        """Claimed, then the worker went down for longer than the window."""
        user = await self.account()
        await repo.claim("trial_ended", 48, 10)
        await self.rows("UPDATE lifecycle_emails SET created_at = now() - interval '49 hours' WHERE user_id = %s", user)
        self.assertEqual(await self.send(), 0)
        row = await self.ledger(user)
        self.assertEqual((row["status"], row["error"]), ("skipped", "outside_window"))

    async def test_resend_errors(self):
        transient = await self.account(trial_ended_hours_ago=2)
        self.statuses = [500]
        self.assertEqual(await self.send(), 0)
        row = await self.ledger(transient)
        self.assertEqual((row["status"], row["attempts"]), ("pending", 1))
        self.assertIn("resend 500", row["error"])
        self.assertEqual(await self.send(), 1)                  # the next tick, same key
        self.assertEqual([r.headers["Idempotency-Key"] for r in self.requests], [f"lifecycle-{row['id']}"] * 2)
        row = await self.ledger(transient)
        self.assertEqual((row["status"], row["attempts"], row["error"]), ("sent", 2, None))

        permanent = await self.account(trial_ended_hours_ago=1)
        self.statuses = [422]
        self.assertEqual(await self.send(), 0)
        row = await self.ledger(permanent)
        self.assertEqual((row["status"], row["attempts"]), ("failed", 1))
        [error] = await self.rows("SELECT ref FROM pipeline_errors WHERE stage = 'lifecycle_email'")
        self.assertEqual(error["ref"], f"lifecycle:{row['id']}")
        self.assertEqual(await self.send(), 0)
        self.assertEqual(len(self.requests), 3)

    async def test_three_transient_failures_give_up(self):
        user = await self.account()
        self.statuses = [503, 503, 429]
        for _ in range(4):
            self.assertEqual(await self.send(), 0)
        row = await self.ledger(user)
        self.assertEqual((row["status"], row["attempts"]), ("failed", 3))
        self.assertEqual(len(self.requests), 3)


class MeasuringTests(LifecycleCase):
    """The events the plans document asks for."""

    async def test_trial_ended_once_per_account_with_what_the_trial_got(self):
        user = await self.account(trial_ended_hours_ago=None)
        profile = await self.search(user)
        await self.started(user, 80)
        await self.match(profile, level="high", hours_ago=60)
        await self.match(profile, level="good", hours_ago=30)
        await self.match(profile, level="high", hours_ago=2)             # after the end
        async with db.connection() as cx:          # past alerts, without the access guard
            await cx.execute("SET LOCAL session_replication_role = replica")
            await cx.execute("INSERT INTO notifications (user_id, search_profile_id, kind, channel, status, dedupe_key, "
                             "                           created_at) "
                             "VALUES (%s, %s, 'opportunity', 'email', 'sent', 'match:1', now() - interval '60 hours'), "
                             "       (%s, %s, 'digest', 'email', 'sent', 'digest:1', now() - interval '50 hours')",
                             (user, profile, user, profile))
        running = await self.account(trial_ended_hours_ago=-5)

        self.assertGreaterEqual(await repo.record_trial_ends(), 1)
        [props] = await self.events(user, "trial_ended")
        self.assertEqual({k: props[k] for k in ("results", "opportunities", "immediate_alerts_sent", "converted")},
                         {"results": 2, "opportunities": 1, "immediate_alerts_sent": 1, "converted": False})
        self.assertEqual(await self.events(running, "trial_ended"), [])
        await repo.record_trial_ends()
        self.assertEqual(len(await self.events(user, "trial_ended")), 1)

    async def test_a_click_is_recorded_and_leads_to_the_email_target(self):
        user = await self.account()
        self.assertEqual(await self.send(), 1)
        row = await self.ledger(user)
        [click] = await self.rows("SELECT track_lifecycle_click(%s) AS target", row["id"])
        self.assertEqual(click["target"], "/app/pro?plan=pass_7")
        await self.rows("SELECT track_lifecycle_click(%s)", row["id"])
        self.assertIsNotNone((await self.ledger(user))["clicked_at"])
        self.assertEqual(await self.events(user, "lifecycle_email_clicked"),
                         [{"email_id": row["id"], "kind": "trial_ended", "search_profile_id": None}] * 2)
        [unknown] = await self.rows("SELECT track_lifecycle_click(%s) AS target", row["id"] + 1000)
        self.assertIsNone(unknown["target"])

    async def test_only_the_server_reads_the_ledger(self):
        user = await self.account()
        await self.send()
        with self.assertRaisesRegex(Exception, "permission denied"):
            await self.rows("SELECT * FROM lifecycle_emails", actor=user)
        with self.assertRaisesRegex(Exception, "permission denied"):
            await self.rows("SELECT track_lifecycle_click(1)", actor=user)


class SearchActivatedTests(LifecycleCase):
    """The welcome: 45 minutes after the account's first search."""

    async def first_search(self, user: str, *, minutes_ago: float, model: str = "Focus") -> int:
        profile = await self.search(user, model)
        await self.rows("UPDATE search_profiles SET created_at = now() - make_interval(secs => %s) WHERE id = %s",
                        minutes_ago * 60, profile)
        return profile

    async def test_once_per_account_with_what_its_search_already_found(self):
        user = await self.account(trial_ended_hours_ago=None)
        profile = await self.first_search(user, minutes_ago=50)
        for level in ("high", "good", "good"):
            await self.match(profile, level=level)

        self.assertEqual(await self.send(), 1)
        row = await self.ledger(user, "search_activated")
        self.assertEqual((row["status"], row["event_key"], row["search_profile_id"], row["target"], row["payload"]),
                         ("sent", "first", profile, f"/app/searches/{profile}",
                          {"model": "Ford Focus", "found": 3, "below": 1, "hidden": 0,
                           "trial_limit": 50, "trial_left": 47}))
        [body] = self.emails()
        self.assertEqual((body["to"], body["subject"]), ([await self.email_of(user)], "Tu búsqueda de Ford Focus ya está activa"))
        self.assertIn(f"Ver mis resultados: https://automotive.app/m/{row['id']}", body["text"])
        self.assertIn(f"/o/{row['id']}?k=m", body["html"])

        await self.first_search(user, minutes_ago=50, model="Ka")     # a second search: no second welcome
        self.assertEqual(await self.send(), 0)

    async def test_a_used_up_trial_is_told_so_with_what_it_hides(self):
        # docs/PRUEBA_HONESTA.md: the search that shows the most, never «nothing yet» over hidden matches.
        user = await self.account(trial_ended_hours_ago=None)
        hidden = await self.first_search(user, minutes_ago=50)
        for _ in range(6):
            await self.match(hidden, admitted=False)
        shown = await self.first_search(user, minutes_ago=50, model="Ka")
        await self.match(shown)
        await self.rows("INSERT INTO free_trial_results (user_id, listing_id) "
                        "SELECT %s, -g FROM generate_series(1, 49) g", user)     # the rest of the quota, elsewhere

        self.assertEqual(await self.send(), 1)
        row = await self.ledger(user, "search_activated")
        self.assertEqual((row["search_profile_id"], row["target"], row["payload"]),
                         (shown, f"/app/searches/{shown}",
                          {"model": "Ford Ka", "found": 1, "below": 0, "hidden": 0, "trial_limit": 50, "trial_left": 0}))
        [body] = self.emails()
        self.assertIn("Tu prueba ya usó sus 50 resultados, así que no vamos a avisarte de los nuevos.", body["text"])
        self.assertNotIn("apenas", body["text"])

    async def test_notice_mode_tells_the_trial_as_its_publicaciones(self):
        # docs/PRUEBA_COMPLETA.md: with notice_since the welcome says how many match and the 50, no hidden line.
        await self.rows("INSERT INTO app_config (key, value) VALUES ('trial_reserve', %s) "
                        "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                        Jsonb({"enabled": True, "backfill_max": 45, "notice_since": "2026-01-01T00:00:00Z"}))
        app_config.clear_config_cache()
        user = await self.account(trial_ended_hours_ago=None)
        # A footer token with «45» in it, so the check below always meets the case that once made it flaky.
        await self.rows("UPDATE profiles SET email_unsubscribe_token = %s WHERE id = %s",
                        f"{uuid4().hex[:8]}-4545-4545-4545-{uuid4().hex[:12]}", user)
        profile = await self.first_search(user, minutes_ago=50)
        for level in ("high", "good"):
            await self.match(profile, level=level)
        await self.match(profile, admitted=False)

        self.assertEqual(await self.send(), 1)
        row = await self.ledger(user, "search_activated")
        self.assertEqual(row["payload"], {"model": "Ford Focus", "found": 2, "below": 1, "hidden": 1,
                                          "trial_limit": 50, "trial_left": 48, "trial_notice": True})
        [body] = self.emails()
        self.assertIn("Ya encontramos 3 autos que coinciden con tu búsqueda de Ford Focus", body["text"])
        self.assertIn("Tu prueba incluye 50 publicaciones: de las nuevas que coincidan te avisamos por email.", body["text"])
        # The copy never states the stock cap; links carry tokens and ids, so only the sentences are checked.
        self.assertNotRegex(re.sub(r"https?://\S+", "", body["text"]), r"\b45\b")

    async def test_not_before_45_minutes_nor_for_a_paused_search_or_an_admin(self):
        early = await self.account(trial_ended_hours_ago=None)
        await self.first_search(early, minutes_ago=10)
        paused = await self.account(trial_ended_hours_ago=None)
        await self.rows("UPDATE search_profiles SET enabled = false WHERE id = %s",
                        await self.first_search(paused, minutes_ago=50))
        await self.first_search(self.admin, minutes_ago=50)

        self.assertEqual(await self.send(), 0)
        for user in (early, paused, self.admin):
            self.assertIsNone(await self.ledger(user, "search_activated"))

    async def test_skipped_if_the_search_was_paused_before_its_turn(self):
        user = await self.account(trial_ended_hours_ago=None)
        profile = await self.first_search(user, minutes_ago=50)
        [row] = await self.rows("SELECT id FROM claim_lifecycle_emails('search_activated', interval '48 hours', 5)")
        await self.rows("UPDATE search_profiles SET enabled = false WHERE id = %s", profile)

        self.assertEqual(await self.send(), 0)
        self.assertEqual((await self.ledger(user, "search_activated"))["id"], row["id"])
        self.assertEqual((await self.ledger(user, "search_activated"))["status"], "skipped")

    async def test_a_first_search_older_than_the_window_never_gets_one(self):
        user = await self.account(trial_ended_hours_ago=None)
        await self.first_search(user, minutes_ago=60 * 50)
        self.assertEqual(await self.send(), 0)
        self.assertIsNone(await self.ledger(user, "search_activated"))


class RemarketingTests(LifecycleCase):
    """Accounts without a search: 1A wrote one and never saved it, 1B never wrote one; the follow-up asks why."""

    KINDS_ON = {"search_abandoned": True, "search_not_started": True, "search_feedback": True}

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        async with db.connection() as cx:
            self.saved += await (await cx.execute(
                "SELECT key, value FROM app_config WHERE key = 'remarketing'")).fetchall()
        await self.config(kinds={**DEFAULTS["kinds"], **self.KINDS_ON})
        await self.config("remarketing", backfill_since=None, reply_to="juan@automotive.test")

    async def signed_up(self, *, hours_ago: float) -> str:
        user = await self.account(trial_ended_hours_ago=None)
        await self.rows("UPDATE profiles SET created_at = now() - make_interval(secs => %s) WHERE id = %s",
                        hours_ago * 3600, user)
        return user

    async def asked(self, user: str, text: str, *, hours_ago: float, model: str | None = "Hilux",
                    status: str = "done") -> int:
        output = {"drafts": [{"values": {"make": "Toyota", "model": model} if model else {}, "resolved": bool(model)}]}
        [row] = await self.rows(
            "INSERT INTO llm_jobs (user_id, kind, input, output, status, created_at) "
            "VALUES (%s, 'parse_search', %s, %s, %s::llm_job_status, now() - make_interval(secs => %s)) RETURNING id",
            user, Jsonb({"text": text}), Jsonb(output), status, hours_ago * 3600)
        return row["id"]

    async def test_an_abandoned_request_gets_its_own_search_back_ready_to_activate(self):
        user = await self.signed_up(hours_ago=30)
        await self.asked(user, "Toyota hilux 2013 a 2016", hours_ago=29)
        job = await self.asked(user, "Toyota hilux 2.5 de 2013 a 2016 & más", hours_ago=25)

        self.assertEqual(await self.send(), 1)
        row = await self.ledger(user, "search_abandoned")
        self.assertEqual((row["status"], row["event_key"], row["target"]),
                         ("sent", "first", "/app/searches/new?prompt=Toyota%20hilux%202.5%20de%202013%20a%202016"
                                           "%20%26%20m%C3%A1s"))
        self.assertEqual((row["payload"]["text"], row["payload"]["model"], row["payload"]["job_id"]),
                         ("Toyota hilux 2.5 de 2013 a 2016 & más", "Toyota Hilux", job))
        [body] = self.emails()
        self.assertEqual((body["reply_to"], body["subject"]),
                         ("juan@automotive.test", "Tu búsqueda de Toyota Hilux está lista"))
        self.assertIn("attachments", body)
        self.assertIn(f"Activar mi búsqueda: https://automotive.app/m/{row['id']}", body["text"])
        self.assertIn("List-Unsubscribe", body["headers"])
        # Not a second time, nor the 1B email.
        self.assertEqual(await self.send(), 0)
        self.assertIsNone(await self.ledger(user, "search_not_started"))

    async def test_who_never_wrote_anything_is_asked_what_car(self):
        user = await self.signed_up(hours_ago=25)
        self.assertEqual(await self.send(), 1)
        row = await self.ledger(user, "search_not_started")
        self.assertEqual((row["target"], row["payload"]), ("/app/searches/new", {}))
        [body] = self.emails()
        self.assertEqual(body["subject"], "¿Qué auto estás buscando?")
        self.assertNotIn("r=wrong_search", body["text"])

    async def test_not_before_24_hours_nor_with_a_search_nor_to_an_admin_or_an_opt_out(self):
        early = await self.signed_up(hours_ago=5)
        with_search = await self.signed_up(hours_ago=30)
        await self.rows("UPDATE search_profiles SET enabled = false WHERE id = %s", await self.search(with_search))
        opted_out = await self.signed_up(hours_ago=30)
        await self.rows("UPDATE profiles SET default_channels = '{web}' WHERE id = %s", opted_out)
        await self.rows("UPDATE profiles SET created_at = now() - interval '30 hours' WHERE id = %s", self.admin)
        fresh_request = await self.signed_up(hours_ago=30)
        await self.asked(fresh_request, "Gol trend", hours_ago=2)      # the request resets the clock

        self.assertEqual(await self.send(), 0)
        self.assertEqual(await self.rows("SELECT * FROM lifecycle_emails"), [])

    async def test_skipped_if_the_search_was_created_before_its_turn(self):
        user = await self.signed_up(hours_ago=30)
        await self.asked(user, "Gol trend", hours_ago=25)
        await self.rows("SELECT id FROM claim_lifecycle_emails('search_abandoned', interval '48 hours', 5)")
        await self.search(user, "Gol", "Volkswagen")

        self.assertEqual(await self.send(), 0)
        self.assertEqual((await self.ledger(user, "search_abandoned"))["status"], "skipped")

    async def test_the_backfill_reaches_accounts_older_than_the_window_once(self):
        old = await self.signed_up(hours_ago=24 * 20)
        await self.asked(old, "Chery Arrizo 8", hours_ago=24 * 19)
        older = await self.signed_up(hours_ago=24 * 40)

        self.assertEqual(await self.send(), 0)                          # no backfill: too old for the window
        await self.config("remarketing", backfill_since=(datetime.now(AR) - timedelta(days=30)).isoformat())
        self.assertEqual(await self.send(), 1)
        self.assertEqual((await self.ledger(old, "search_abandoned"))["status"], "sent")
        self.assertIsNone(await self.ledger(older, "search_not_started"))

    async def test_one_remarketing_email_per_account_no_follow_up(self):
        # Juan, 26/10/2026: one email, 1A or 1B; the follow-up never goes out.
        asked, answered = [await self.signed_up(hours_ago=30) for _ in range(2)]
        for user in (asked, answered):
            await self.asked(user, "Renault Sandero 2021", hours_ago=25, model="Sandero")
        self.assertEqual(await self.send(), 2)
        firsts = {u: (await self.ledger(u, "search_abandoned"))["id"] for u in (asked, answered)}
        await self.rows("UPDATE lifecycle_emails SET sent_at = now() - interval '4 days 1 hour'")
        [fb] = await self.rows("SELECT record_email_feedback(%s, 'browsing', '  solo miraba ') AS id", firsts[answered])
        self.assertIsNotNone(fb["id"])

        self.requests.clear()
        self.assertEqual(await self.send(), 0)
        self.assertIsNone(await self.ledger(asked, "search_feedback"))
        self.assertEqual(self.emails(), [])
        self.assertEqual(await self.events(answered, "email_feedback"),
                         [{"email_id": firsts[answered], "kind": "search_abandoned", "reason": "browsing",
                           "comment": True}])

    async def test_feedback_only_for_a_sent_remarketing_email_and_a_second_answer_replaces_it(self):
        user = await self.signed_up(hours_ago=25)
        self.assertEqual(await self.send(), 1)
        email = (await self.ledger(user, "search_not_started"))["id"]
        await self.rows("SELECT record_email_feedback(%s, 'unclear', 'no entendí')", email)
        await self.rows("SELECT record_email_feedback(%s, 'bought', null)", email)
        [fb] = await self.rows("SELECT reason, comment FROM email_feedback WHERE lifecycle_email_id = %s", email)
        self.assertEqual((fb["reason"], fb["comment"]), ("bought", "no entendí"))

        other = await self.account(trial_ended_hours_ago=1)
        await self.config(kinds={**DEFAULTS["kinds"], **self.KINDS_ON, "search_not_started": False})
        self.assertEqual(await self.send(), 1)
        trial = (await self.ledger(other, "trial_ended"))["id"]
        [row] = await self.rows("SELECT record_email_feedback(%s, 'bought', null) AS id", trial)
        self.assertIsNone(row["id"])
        with self.assertRaisesRegex(Exception, "email_feedback_reason_check"):
            await self.rows("SELECT record_email_feedback(%s, 'spam', null)", email)
        with self.assertRaisesRegex(Exception, "permission denied"):
            await self.rows("SELECT record_email_feedback(%s, 'other', null)", email, actor=user)


class BonusTrialTests(LifecycleCase):
    """The extra 7-day trial: offered on day 7 after the 72 h trial, started by the person (/app/bonus)."""

    KINDS_ON = {"bonus_trial_offer": True, "bonus_trial_ending": True, "bonus_trial_ended": True}

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        async with db.connection() as cx:
            self.saved += await (await cx.execute(
                "SELECT key, value FROM app_config WHERE key = 'bonus_trial'")).fetchall()
        await self.config(kinds={**DEFAULTS["kinds"], **self.KINDS_ON})
        await self.config("bonus_trial", backfill_since=None)

    async def ended_trial(self, days_ago: float, *, interested: bool = True) -> tuple[str, int]:
        """An account whose trial ended `days_ago`, with a search that found something and that the end paused;
        `interested`: it clicked an alert (showed_interest), which the offer needs."""
        user = await self.account(trial_ended_hours_ago=days_ago * 24)
        if interested:
            await self.event(user, "alert_clicked")
        profile = await self.search(user, "Ka")
        await self.match(profile, level="high", hours_ago=days_ago * 24 + 2)
        await self.match(profile, hours_ago=days_ago * 24 + 3)
        await self.rows("UPDATE listings SET year = 2018, price = 9800, currency = 'USD', mileage_km = 72000")
        await self.rows("SELECT expire_commercial_access(%s)", user)
        return user, profile

    async def counted(self, user: str, profile: int, n: int) -> None:
        [row] = await self.rows("SELECT count_after_expiry_end(%s) AS t", user)
        for _ in range(n):
            ref = uuid4().hex[:10]
            [listing] = await self.rows(
                "INSERT INTO listings (source, external_id, url, title, make, model) "
                "VALUES ('mercadolibre', %s, %s, 'Ford Ka', 'Ford', 'Ka') RETURNING id", ref, f"https://example.test/{ref}")
            await self.rows("INSERT INTO expired_search_matches (search_profile_id, listing_id, access_ended_at, level) "
                            "VALUES (%s, %s, %s, 'good')", profile, listing["id"], row["t"])

    async def event(self, user: str, name: str, *, at: str = "now()") -> None:
        await self.rows(f"INSERT INTO events (user_id, name, props, created_at) VALUES (%s, %s, '{{}}', {at})", user, name)

    async def offered(self, user: str) -> bool:
        await self.send()
        return await self.ledger(user, "bonus_trial_offer") is not None

    async def bonus(self, user: str, fn: str = "my_bonus_trial") -> dict:
        [row] = await self.rows(f"SELECT {fn}() AS v", actor=user)
        return row["v"]

    async def test_day_seven_offers_it_instead_of_the_count(self):
        user, profile = await self.ended_trial(7 + 2 / 24)
        await self.counted(user, profile, 4)

        self.assertEqual(await self.send(), 1)
        offer = await self.ledger(user, "bonus_trial_offer")
        self.assertEqual((offer["target"], offer["search_profile_id"], offer["event_key"]), ("/app/bonus", profile, "bonus"))
        self.assertEqual({k: offer["payload"][k] for k in ("model", "found", "new", "below")},
                         {"model": "Ford Ka", "found": 2, "new": 4, "below": 0})
        self.assertEqual(offer["payload"]["cars"][0],
                         {"title": "Ford Fiesta", "year": 2018, "price": 9800, "currency": "USD", "km": 72000,
                          "below": True})                                # the opportunity first
        [body] = self.emails()
        self.assertEqual(body["subject"], "Te damos 7 días más para tu búsqueda de Ford Ka")
        self.assertIn(f"Activar mis 7 días: https://automotive.app/m/{offer['id']}", body["text"])
        count = await self.ledger(user, "count_after_expiry")
        self.assertTrue(count is None or count["status"] == "skipped")

    async def test_not_before_day_seven_nor_to_a_payer_nor_without_results(self):
        early, _ = await self.ended_trial(5)
        payer, _ = await self.ended_trial(8)
        await self.pay(payer)
        empty = await self.account(trial_ended_hours_ago=8 * 24)
        await self.search(empty)
        self.assertEqual(await self.send(), 0)
        for user in (early, payer, empty):
            self.assertIsNone(await self.ledger(user, "bonus_trial_offer"))

    # Only to accounts that showed interest (Juan, 23/11/2026; 20270112120000_bonus_offer_interest.sql).

    async def test_no_interest_signal_no_offer(self):
        user, _ = await self.ended_trial(8, interested=False)
        self.assertFalse(await self.offered(user))
        [row] = await self.rows("SELECT showed_interest(%s) AS v", user)
        self.assertFalse(row["v"])

    async def test_looking_at_a_car_alone_makes_it_due(self):
        for name in ("alert_clicked", "listing_detail_viewed", "listing_outbound_clicked", "listing_saved",
                     "listing_discarded"):
            user, _ = await self.ended_trial(8, interested=False)
            await self.event(user, name)
            self.assertTrue(await self.offered(user), name)

    async def test_a_clicked_notification_alone_makes_it_due(self):
        user, _ = await self.ended_trial(8, interested=False)
        async with db.connection() as cx:        # an alert from its trial: the plan guard drops new ones now
            await cx.execute("SET LOCAL session_replication_role = replica")
            await cx.execute("INSERT INTO notifications (user_id, kind, channel, status, dedupe_key, clicked_at) "
                             "VALUES (%s, 'new_match', 'email', 'sent', %s, now() - interval '9 days')",
                             (user, uuid4().hex))
        self.assertTrue(await self.offered(user))

    async def test_a_clicked_plan_email_alone_makes_it_due(self):
        user, _ = await self.ended_trial(8, interested=False)
        await self.event(user, "lifecycle_email_clicked")
        self.assertTrue(await self.offered(user))

    async def test_an_own_event_on_a_later_day_alone_makes_it_due(self):
        user, _ = await self.ended_trial(8, interested=False)
        await self.event(user, "search_profile_updated")
        self.assertTrue(await self.offered(user))

    async def test_system_events_on_a_later_day_do_not(self):
        user, _ = await self.ended_trial(8, interested=False)
        for name in ("alert_sent", "lifecycle_email_sent", "search_results_viewed", "bonus_trial_ended",
                     "payment_confirmed", "searches_reactivated", "free_trial_enabled"):
            await self.event(user, name)
        self.assertFalse(await self.offered(user))

    async def test_an_own_event_on_the_day_the_trial_started_does_not(self):
        user, _ = await self.ended_trial(8, interested=False)
        tz = "'America/Argentina/Buenos_Aires'"
        same_day = (f"(SELECT (date_trunc('day', free_trial_started_at AT TIME ZONE {tz}) + interval '23 hours 59 minutes')"
                    f" AT TIME ZONE {tz} FROM profiles WHERE id = '{user}')")
        await self.event(user, "search_profile_updated", at=same_day)
        await self.event(user, "search_created", at=same_day)
        self.assertFalse(await self.offered(user))

    async def test_a_row_claimed_while_interested_stays_eligible_at_send_time(self):
        user, _ = await self.ended_trial(8)
        [row] = await self.rows("SELECT count(*) AS n FROM claim_lifecycle_emails('bonus_trial_offer', interval '48 hours', 50) c "
                                " WHERE c.user_id = %s", user)
        self.assertEqual(row["n"], 1)
        offer = await self.ledger(user, "bonus_trial_offer")
        [ok] = await self.rows("SELECT lifecycle_email_eligible(%s) AS v", offer["id"])
        self.assertTrue(ok["v"])
        self.assertEqual(await self.send(), 1)
        self.assertEqual((await self.ledger(user, "bonus_trial_offer"))["status"], "sent")

    async def test_showed_interest_is_the_servers_only(self):
        user, _ = await self.ended_trial(8)
        with self.assertRaisesRegex(Exception, "permission denied"):
            await self.rows("SELECT showed_interest(%s)", user, actor=user)

    async def test_the_backfill_reaches_trials_that_ended_long_ago(self):
        user, _ = await self.ended_trial(30)
        self.assertEqual(await self.send(), 0)
        await self.config("bonus_trial", backfill_since=(datetime.now(AR) - timedelta(days=60)).isoformat())
        self.assertEqual(await self.send(), 1)
        self.assertEqual((await self.ledger(user, "bonus_trial_offer"))["status"], "sent")

    async def test_the_click_starts_seven_days_once_and_brings_the_search_back(self):
        user, profile = await self.ended_trial(8)
        self.assertEqual((await self.bonus(user))["state"], "unavailable")    # no offer sent yet
        self.assertEqual(await self.send(), 1)
        self.assertEqual(await self.bonus(user), {"state": "available", "days": 7})

        started = await self.bonus(user, "start_my_bonus_trial")
        self.assertEqual((started["state"], started["started"], started["searches_reactivated"]), ("active", True, 1))
        [search] = await self.rows("SELECT enabled FROM search_profiles WHERE id = %s", profile)
        self.assertTrue(search["enabled"])
        [access] = await self.rows("SELECT plan_limits_for(%s) AS v", user)
        self.assertEqual((access["v"]["state"], access["v"]["bonus_trial"]), ("trial", True))
        [event] = await self.events(user, "bonus_trial_started")
        self.assertEqual((event["email_id"], event["searches_reactivated"]),
                         ((await self.ledger(user, "bonus_trial_offer"))["id"], 1))
        self.assertEqual(await self.events(user, "reactivated_from_count_email"), [])

        again = await self.bonus(user, "start_my_bonus_trial")
        self.assertEqual((again["state"], again["started"]), ("active", False))
        self.assertEqual(len(await self.events(user, "bonus_trial_started")), 1)
        with self.assertRaisesRegex(Exception, "authentication_required"):
            await self.rows("SELECT start_my_bonus_trial()")              # no signed-in account

    async def test_day_five_and_the_end_then_two_five_counts_from_the_new_end(self):
        user, profile = await self.ended_trial(8)
        self.assertEqual(await self.send(), 1)
        await self.bonus(user, "start_my_bonus_trial")
        await self.match(profile, level="high", hours_ago=1)

        await self.rows("UPDATE profiles SET bonus_trial_started_at = now() - interval '5 days 1 hour' WHERE id = %s",
                        user)
        self.requests.clear()
        self.assertEqual(await self.send(), 1)
        ending = await self.ledger(user, "bonus_trial_ending")
        self.assertEqual((ending["target"], ending["payload"]["found"], ending["payload"]["below"]),
                         (f"/app/searches/{profile}", 1, 1))
        self.assertEqual(self.emails()[0]["subject"], "Te quedan 2 días gratis para tu búsqueda de Ford Ka")

        await self.rows("UPDATE profiles SET bonus_trial_started_at = now() - interval '7 days 1 hour' WHERE id = %s",
                        user)
        await self.rows("SELECT expire_commercial_access(%s)", user)
        self.requests.clear()
        self.assertEqual(await self.send(), 1)
        ended = await self.ledger(user, "bonus_trial_ended")
        self.assertEqual((ended["target"], ended["payload"]["found"]), ("/app/pro?plan=pass_7", 1))
        self.assertEqual(self.emails()[0]["subject"], "Terminaron tus 7 días: encontramos 1 auto para tu búsqueda")
        [event] = await self.events(user, "bonus_trial_ended")
        self.assertEqual((event["results"], event["opportunities"], event["converted"]), (1, 1, False))
        [row] = await self.rows("SELECT count_after_expiry_end(%s) > now() - interval '2 hours' AS fresh, "
                                "       (SELECT count(*) FROM count_after_expiry_searches() c WHERE c.user_id = %s) AS n",
                                user, user)
        self.assertEqual((row["fresh"], row["n"]), (True, 1))
        self.assertEqual((await self.bonus(user))["state"], "unavailable")    # once per account


SECRET_LINKS = Links("https://automotive.app", "w" * 32)


class SellReferenceTests(LifecycleCase):
    """TPA-14: one email to each account that asked to be told when the reference existed."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        async with db.connection() as cx:
            self.saved += await (await cx.execute(
                "SELECT key, value FROM app_config WHERE key IN ('price_check', 'price_lookup')")).fetchall()
            for key in ("price_check", "price_lookup"):
                await cx.execute("INSERT INTO app_config (key, value) VALUES (%s, '{\"enabled\": true}') ON CONFLICT (key) "
                                 "DO UPDATE SET value = app_config.value || '{\"enabled\": true}'", (key,))
        await self.config(kinds={**{k: False for k in DEFAULTS["kinds"]}, "sell_reference_ready": True})

    async def asked(self, *, wants: bool = True) -> str:
        user = await self.account(trial_ended_hours_ago=None)
        await self.rows("INSERT INTO sell_intent (user_id, answer, source, wants_notice) VALUES (%s, 'yes', 'ficha', %s)",
                        user, wants)
        return user

    async def test_once_to_whoever_asked_and_never_again(self) -> None:
        user = await self.asked()
        await self.asked(wants=False)
        self.assertEqual(await run_lifecycle_emails(self.channel, LINKS, now=art(10)), 1)
        [row] = await self.rows("SELECT user_id::text AS user_id, kind, status, target FROM lifecycle_emails")
        self.assertEqual(row, {"user_id": user, "kind": "sell_reference_ready", "status": "sent",
                               "target": "/a-cuanto-publico-mi-auto"})
        body = json.loads(self.requests[0].content)
        self.assertEqual(body["subject"], "Ya podés ver a cuánto publicar tu auto")
        self.assertEqual(await run_lifecycle_emails(self.channel, LINKS, now=art(11)), 0)
        self.assertEqual(len(self.requests), 1)

    async def test_off_or_with_the_page_off_nothing_goes_out(self) -> None:
        await self.asked()
        await self.rows("UPDATE app_config SET value = value || '{\"enabled\": false}' WHERE key = 'price_lookup'")
        self.assertEqual(await run_lifecycle_emails(self.channel, LINKS, now=art(10)), 0)
        await self.rows("UPDATE app_config SET value = value || '{\"enabled\": true}' WHERE key = 'price_lookup'")
        await self.config(kinds={k: False for k in DEFAULTS["kinds"]})
        self.assertEqual(await run_lifecycle_emails(self.channel, LINKS, now=art(10)), 0)
        self.assertEqual(self.requests, [])


class WinbackTests(LifecycleCase):
    """Reactivación, campaigns 1 and 5 (docs/MAILS_DE_PLAN.md, «Reactivación»): one-off,
    app_config.winback's window, one of the two per account, re-checked before sending."""

    WINBACK_ON = {"winback_seen_car": True, "winback_found": True}

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        async with db.connection() as cx:
            self.saved += await (await cx.execute(
                "SELECT key, value FROM app_config WHERE key IN ('winback', 'remarketing')")).fetchall()
        # Only the winback kinds, so the other plan emails of these old trials stay out of the way.
        await self.config(kinds={**{k: False for k in DEFAULTS["kinds"]}, **self.WINBACK_ON})
        await self.window(hours_ago=1)

    async def window(self, *, hours_ago: float | None, hours: object = 24) -> None:
        """app_config.winback: send_at that long ago (None: null)."""
        if hours_ago is None:
            send_at = None
        else:
            [row] = await self.rows("SELECT to_char((now() - make_interval(secs => %s)) AT TIME ZONE "
                                    "'America/Argentina/Buenos_Aires', 'YYYY-MM-DD\"T\"HH24:MI:SS') || '-03:00' AS t",
                                    hours_ago * 3600)
            send_at = row["t"]
        await self.rows("INSERT INTO app_config (key, value) VALUES ('winback', %s) "
                        "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                        Jsonb({"send_at": send_at, "hours": hours}))
        app_config.clear_config_cache()

    async def old_trial(self, days: float = 30) -> str:
        """An account whose 72 h trial ended `days` ago and never paid."""
        return await self.account(trial_ended_hours_ago=days * 24)

    async def car(self, *, price: float = 17800, currency: str = "USD", seen_hours_ago: float = 2,
                  status: str = "active", partial: bool = False, source: str = "mercadolibre") -> int:
        ref = uuid4().hex[:10]
        async with db.connection() as cx:
            await cx.execute("SET LOCAL session_replication_role = replica")
            [row] = await (await cx.execute(
                "INSERT INTO listings (source, external_id, url, title, make, model, trim, year, price, currency, "
                "                      mileage_km, location_text, images, status, price_partial, last_seen_at, "
                "                      first_seen_at) "
                "VALUES (%s, %s, %s, 'Volkswagen Golf Comfortline 2018', 'Volkswagen', 'Golf', "
                "        'Comfortline', 2018, %s, %s, 98500, 'Capital Federal', '[\"https://img.example/golf-1.jpg\"]', "
                "        %s, %s, now() - make_interval(secs => %s), now() - interval '40 days') RETURNING id",
                (source, ref, f"https://example.test/{ref}", price, currency, status, partial,
                 seen_hours_ago * 3600))).fetchall()
        return row["id"]

    async def snapshot(self, listing: int, price: float, *, days_ago: float, currency: str = "USD") -> None:
        await self.rows("INSERT INTO listing_snapshots (listing_id, observed_at, price, currency, attrs_hash, change_kind) "
                        "VALUES (%s, now() - make_interval(secs => %s), %s, %s, 'h', 'price')",
                        listing, days_ago * 86400, price, currency)

    async def event(self, user: str, name: str, listing: object = None, *, days_ago: float = 3) -> None:
        props = {} if listing is None else {"listing_id": listing}
        async with db.connection() as cx:
            await cx.execute("SET LOCAL session_replication_role = replica")
            await cx.execute("INSERT INTO events (user_id, name, props, created_at) "
                             "VALUES (%s, %s, %s, now() - make_interval(secs => %s))",
                             (user, name, Jsonb(props), days_ago * 86400))

    async def viewed(self, user: str, *, then: float = 19500, now_price: float = 17800, days_ago: float = 3,
                     name: str = "listing_detail_viewed", **kw) -> int:
        """A car the account looked at `days_ago`, priced `then` at the time and `now_price` today."""
        listing = await self.car(price=now_price, **kw)
        await self.snapshot(listing, then, days_ago=days_ago + 5, currency=kw.get("currency", "USD"))
        await self.event(user, name, listing, days_ago=days_ago)
        return listing

    async def found_audience(self, user: str, *, model: str = "Golf") -> int:
        """Campaign 5: went out to a listing (one no longer active), a search that found something."""
        gone = await self.car(status="gone")
        await self.event(user, "listing_outbound_clicked", gone)
        profile = await self.search(user, model, "Volkswagen")
        await self.match(profile, hours_ago=30 * 24 + 5)
        return profile

    async def send(self, now: datetime | None = None, *, links: Links = SECRET_LINKS, channel="default") -> int:
        return await super().send(now, links=links, channel=channel)

    # -- the window and the switches ------------------------------------------

    async def test_nothing_without_an_open_window(self):
        user = await self.old_trial()
        await self.viewed(user)
        for hours_ago, hours in ((None, 24), (-2, 24), (30, 24), (1, 0), (1, 500), (1, "24")):
            with self.subTest(hours_ago=hours_ago, hours=hours):
                await self.window(hours_ago=hours_ago, hours=hours)
                self.assertEqual(await self.send(), 0)
        for send_at in ("now", "tomorrow", "2026-12-27 11:30", "no"):
            with self.subTest(send_at=send_at):
                await self.rows("UPDATE app_config SET value = %s WHERE key = 'winback'",
                                Jsonb({"send_at": send_at, "hours": 24}))
                self.assertEqual(await self.send(), 0)
        self.assertEqual(await self.rows("SELECT * FROM lifecycle_emails"), [])
        await self.window(hours_ago=1)
        self.assertEqual(await self.send(), 1)

    async def test_off_unless_each_kind_is_explicitly_on(self):
        user = await self.old_trial()
        await self.viewed(user)
        await self.config(kinds={k: False for k in DEFAULTS["kinds"]})
        self.assertEqual(await self.send(), 0)
        await self.rows("UPDATE app_config SET value = value #- '{kinds,winback_seen_car}' WHERE key = 'lifecycle_emails'")
        [row] = await self.rows("SELECT count(*) AS n FROM claim_lifecycle_emails('winback_seen_car', '48 hours', 10)")
        self.assertEqual(row["n"], 0)

    async def test_the_first_tick_after_send_at_sends(self):
        user = await self.old_trial()
        await self.viewed(user)
        await self.window(hours_ago=0.01)                     # 36 s ago
        self.assertEqual(await self.send(art(11, 31)), 1)
        self.assertEqual((await self.ledger(user, "winback_seen_car"))["status"], "sent")

    # -- campaign 1 ------------------------------------------------------------

    async def test_a_drop_since_they_looked_with_the_signed_public_page(self):
        user = await self.old_trial()
        listing = await self.viewed(user, then=19500, now_price=17800)
        self.assertEqual(await self.send(), 1)
        row = await self.ledger(user, "winback_seen_car")
        self.assertEqual((row["event_key"], row["target"]),
                         ("winback-2026-12", SECRET_LINKS.price_check_path(listing)))
        self.assertTrue(row["target"].startswith(f"/precio/{listing}-"))
        self.assertEqual(row["payload"], {
            "listing_id": listing, "make": "Volkswagen", "model": "Golf", "trim": "Comfortline", "year": 2018,
            "title": "Volkswagen Golf Comfortline 2018", "km": 98500, "location": "Capital Federal",
            "images": ["https://img.example/golf-1.jpg"], "price": 17800, "currency": "USD", "old_price": 19500})
        [body] = self.emails()
        self.assertEqual(body["subject"], "Bajó de precio el Golf Comfortline 2018 que miraste")
        self.assertIn("Bajó USD 1.700 desde que lo miraste.", body["text"])
        self.assertIn(f"Ver si está bien de precio: https://automotive.app/m/{row['id']}", body["text"])
        # The button records the click and leads to the public page.
        [click] = await self.rows("SELECT track_lifecycle_click(%s) AS target", row["id"])
        self.assertEqual(click["target"], row["target"])
        self.assertEqual(await self.events(user, "lifecycle_email_clicked"),
                         [{"email_id": row["id"], "kind": "winback_seen_car", "search_profile_id": None}])

    async def test_no_drop_says_it_is_still_published(self):
        for then, currency_then, label in ((17800, "USD", "same price"), (30000, "USD", "more than 35 %"),
                                           (18000, "USD", "less than 3 %"), (19500, "ARS", "another currency")):
            with self.subTest(label):
                user = await self.old_trial()
                listing = await self.car(price=17800)
                await self.snapshot(listing, then, days_ago=8, currency=currency_then)
                await self.event(user, "alert_clicked", listing)
                self.requests.clear()
                self.assertEqual(await self.send(), 1)
                row = await self.ledger(user, "winback_seen_car")
                self.assertNotIn("old_price", row["payload"])
                self.assertEqual(self.emails()[0]["subject"], "El Golf Comfortline 2018 que miraste sigue publicado")

    async def test_a_drop_beats_a_newer_view_then_the_newest_view(self):
        user = await self.old_trial()
        await self.viewed(user, then=17800, now_price=17800, days_ago=1, name="listing_saved")
        dropped = await self.viewed(user, then=20000, now_price=18000, days_ago=9, name="listing_outbound_clicked")
        await self.viewed(user, then=20000, now_price=19000, days_ago=5)            # a smaller drop
        [row] = await self.rows("SELECT winback_car(%s) AS car", user)
        self.assertEqual((row["car"]["listing_id"], row["car"]["old_price"]), (dropped, 20000))

        other = await self.old_trial()
        await self.viewed(other, then=17800, now_price=17800, days_ago=6)
        newest = await self.viewed(other, then=17800, now_price=17800, days_ago=2)
        [row] = await self.rows("SELECT winback_car(%s) AS car", other)
        self.assertEqual(row["car"]["listing_id"], newest)

    async def test_only_a_car_still_published_with_a_full_price(self):
        user = await self.old_trial()
        await self.viewed(user, status="gone")
        await self.viewed(user, partial=True)
        await self.viewed(user, seen_hours_ago=5 * 24)
        discarded = await self.viewed(user)
        await self.rows("INSERT INTO user_listing_interactions (user_id, listing_id, status) VALUES (%s, %s, 'discarded')",
                        user, discarded)
        await self.event(user, "listing_detail_viewed", "12abc")                     # not a numeric id
        await self.event(user, "listing_detail_viewed", {"id": 1})
        [row] = await self.rows("SELECT winback_car(%s) AS car", user)
        self.assertIsNone(row["car"])
        self.assertEqual(await self.send(), 0)

    async def test_who_gets_it(self):
        recent = await self.old_trial(days=10)                       # ended 10 days ago: too soon
        await self.viewed(recent)
        paid = await self.old_trial()
        await self.viewed(paid)
        await self.pay(paid)
        await self.rows("UPDATE profiles SET plan = 'free', plan_expires_at = null WHERE id = %s", paid)
        refunded = await self.old_trial()                            # a refund still counts as paid
        await self.viewed(refunded)
        await self.pay(refunded, "tx-002")
        await self.rows("UPDATE commercial_payments SET refunded_at = now() WHERE user_id = %s", refunded)
        await self.rows("UPDATE profiles SET plan = 'free', plan_expires_at = null WHERE id = %s", refunded)
        checkout = await self.old_trial()
        await self.viewed(checkout)
        await self.checkout(checkout, "pending")
        unsubscribed = await self.old_trial()
        await self.viewed(unsubscribed)
        await self.rows("UPDATE profiles SET default_channels = '{web}' WHERE id = %s", unsubscribed)
        mailed = await self.old_trial()
        await self.viewed(mailed)
        await self.rows("INSERT INTO lifecycle_emails (user_id, kind, event_key, target, status, sent_at, created_at) "
                        "VALUES (%s, 'count_after_expiry', 'x', '/app', 'sent', now() - interval '6 days', "
                        "        now() - interval '6 days')", mailed)
        bonus_recent = await self.old_trial(days=40)
        await self.rows("UPDATE profiles SET bonus_trial_started_at = now() - interval '20 days' WHERE id = %s", bonus_recent)
        await self.viewed(bonus_recent)
        admin = self.admin
        await self.started(admin, 40 * 24)
        await self.viewed(admin)
        ok = await self.old_trial()
        await self.viewed(ok)
        old_mail = await self.old_trial()
        await self.viewed(old_mail)
        await self.rows("INSERT INTO lifecycle_emails (user_id, kind, event_key, target, status, sent_at, created_at) "
                        "VALUES (%s, 'count_after_expiry', 'x', '/app', 'sent', now() - interval '8 days', "
                        "        now() - interval '8 days')", old_mail)

        self.assertEqual(await self.send(), 2)
        self.assertEqual(sorted(self.recipients()), sorted([await self.email_of(ok), await self.email_of(old_mail)]))

    async def test_skipped_when_the_price_changed_or_it_is_gone_before_sending(self):
        changed = await self.old_trial()
        changed_car = await self.viewed(changed)
        gone = await self.old_trial()
        gone_car = await self.viewed(gone)
        claimed = await repo.claim("winback_seen_car", 48, 10)
        self.assertEqual(len(claimed), 2)
        await self.rows("UPDATE listings SET price = 17500 WHERE id = %s", changed_car)
        await self.rows("UPDATE listings SET status = 'gone' WHERE id = %s", gone_car)
        self.assertEqual(await self.send(), 0)
        for user in (changed, gone):
            row = await self.ledger(user, "winback_seen_car")
            self.assertEqual((row["status"], row["error"]), ("skipped", "not_eligible"))
        self.assertEqual(self.requests, [])

    async def test_skipped_when_they_pay_or_unsubscribe_before_sending(self):
        payer = await self.old_trial()
        await self.viewed(payer)
        quitter = await self.old_trial()
        await self.viewed(quitter)
        self.assertEqual(len(await repo.claim("winback_seen_car", 48, 10)), 2)
        await self.pay(payer)
        await self.rows("UPDATE profiles SET default_channels = '{web}' WHERE id = %s", quitter)
        self.assertEqual(await self.send(), 0)
        self.assertEqual([(await self.ledger(u, "winback_seen_car"))["status"] for u in (payer, quitter)],
                         ["skipped", "skipped"])

    async def test_skipped_when_the_window_closes_before_sending(self):
        user = await self.old_trial()
        await self.viewed(user)
        self.assertEqual(len(await repo.claim("winback_seen_car", 48, 10)), 1)
        await self.window(hours_ago=None)
        self.assertEqual(await self.send(), 0)
        self.assertEqual((await self.ledger(user, "winback_seen_car"))["status"], "skipped")

    async def test_without_a_usable_secret_nothing_is_sent(self):
        user = await self.old_trial()
        await self.viewed(user)
        for links in (LINKS, Links("https://automotive.app", "short")):
            with self.subTest(secret=links.secret):
                await self.rows("DELETE FROM lifecycle_emails")
                self.assertEqual(await self.send(links=links), 0)
                row = await self.ledger(user, "winback_seen_car")
                self.assertEqual((row["status"], row["error"], row["target"]), ("skipped", "no_secret", "/precio"))
        self.assertEqual(self.requests, [])

    # -- campaign 5 and one of the two ------------------------------------------

    async def test_kavak_is_never_the_car_the_next_one_is(self):
        # Kavak's stored price is sometimes financed, sometimes cash (PR #274): its "drop" may be false.
        user = await self.old_trial()
        await self.viewed(user, then=25000, now_price=18000, days_ago=1, source="kavak")
        other = await self.viewed(user, then=17800, now_price=17800, days_ago=6)
        [row] = await self.rows("SELECT winback_car(%s) AS car", user)
        self.assertEqual(row["car"]["listing_id"], other)
        self.assertNotIn("old_price", row["car"])
        self.assertEqual(await self.send(), 1)
        self.assertEqual((await self.ledger(user, "winback_seen_car"))["payload"]["listing_id"], other)

    async def test_only_kavak_viewed_can_get_the_question(self):
        user = await self.old_trial()
        await self.found_audience(user)
        await self.viewed(user, then=25000, now_price=18000, days_ago=1, source="kavak",
                          name="listing_outbound_clicked")
        [row] = await self.rows("SELECT winback_car(%s) AS car", user)
        self.assertIsNone(row["car"])
        self.assertEqual(await self.send(), 1)
        self.assertIsNotNone(await self.ledger(user, "winback_found"))
        self.assertIsNone(await self.ledger(user, "winback_seen_car"))

    async def test_found_asks_and_leads_to_the_7_days(self):
        await self.rows("INSERT INTO app_config (key, value) VALUES ('remarketing', %s) "
                        "ON CONFLICT (key) DO UPDATE SET value = excluded.value", Jsonb({"reply_to": "juan@automotive.test"}))
        app_config.clear_config_cache()
        user = await self.old_trial()
        profile = await self.found_audience(user)
        self.assertEqual((await self.bonus(user))["state"], "unavailable")
        self.assertEqual(await self.send(), 1)
        row = await self.ledger(user, "winback_found")
        self.assertEqual((row["target"], row["payload"], row["search_profile_id"]), ("/app/bonus", {"model": "Golf"}, profile))
        [body] = self.emails()
        self.assertEqual((body["subject"], body["reply_to"]), ("¿Encontraste tu Golf?", "juan@automotive.test"))
        self.assertIn("Y si querés contarme cómo te fue, respondé este mail.", body["text"])
        self.assertIn(f"Ya compré: https://automotive.app/f/{row['id']}?r=bought&s=", body["text"])
        # «Sigo buscando»: /app/bonus offers the 7 days, once; the event names this email.
        self.assertEqual((await self.bonus(user))["state"], "available")
        self.assertEqual((await self.bonus(user, "start_my_bonus_trial"))["started"], True)
        [started] = await self.events(user, "bonus_trial_started")
        self.assertEqual(started["email_id"], row["id"])
        # «Ya compré»: the form's button records it.
        [answer] = await self.rows("SELECT record_email_feedback(%s, 'bought', 'Un Golf 2017') AS id", row["id"])
        self.assertIsNotNone(answer["id"])
        self.assertEqual(await self.events(user, "email_feedback"),
                         [{"email_id": row["id"], "kind": "winback_found", "reason": "bought", "comment": True}])

    async def test_found_needs_an_outbound_click_and_the_extra_trial_still_available(self):
        no_click = await self.old_trial()
        profile = await self.search(no_click, "Golf", "Volkswagen")
        await self.match(profile, hours_ago=30 * 24 + 5)
        await self.event(no_click, "listing_detail_viewed", 999999)
        took_it = await self.old_trial(days=40)
        await self.found_audience(took_it)
        await self.rows("UPDATE profiles SET bonus_trial_started_at = now() - interval '30 days' WHERE id = %s", took_it)
        nothing_found = await self.old_trial()
        gone = await self.car(status="gone")
        await self.event(nothing_found, "listing_outbound_clicked", gone)
        self.assertEqual(await self.send(), 0)
        self.assertEqual(await self.rows("SELECT * FROM lifecycle_emails"), [])

    async def test_one_of_the_two_per_account_and_never_twice(self):
        both = await self.old_trial()
        await self.found_audience(both)
        await self.viewed(both)
        only_found = await self.old_trial()
        await self.found_audience(only_found, model="Vento")
        self.assertEqual(await self.send(), 2)
        self.assertIsNotNone(await self.ledger(both, "winback_seen_car"))
        self.assertIsNone(await self.ledger(both, "winback_found"))
        self.assertIsNotNone(await self.ledger(only_found, "winback_found"))
        self.assertEqual(self.emails()[1]["subject"], "¿Encontraste tu Vento?")

        # The car goes away: still nothing more for either, on this tick or after a restart.
        await self.rows("UPDATE listings SET status = 'gone'")
        self.assertEqual(await self.send(), 0)
        await db.close_pool()
        from pgcase import TEST_DATABASE_URL
        await db.open_pool(TEST_DATABASE_URL, max_size=2)
        app_config.clear_config_cache()
        self.assertEqual(await self.send(), 0)
        [row] = await self.rows("SELECT count(*) AS n FROM lifecycle_emails")
        self.assertEqual((row["n"], len(self.requests)), (2, 2))

    async def test_a_skipped_car_does_not_turn_into_the_other_email(self):
        user = await self.old_trial()
        await self.found_audience(user)
        car = await self.viewed(user)
        self.assertEqual(len(await repo.claim("winback_seen_car", 48, 10)), 1)
        await self.rows("UPDATE listings SET price = 1 WHERE id = %s", car)
        self.assertEqual(await self.send(), 0)
        self.assertEqual(await self.send(), 0)
        self.assertIsNone(await self.ledger(user, "winback_found"))

    async def bonus(self, user: str, fn: str = "my_bonus_trial") -> dict:
        [row] = await self.rows(f"SELECT {fn}() AS v", actor=user)
        return row["v"]
