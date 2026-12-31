"""F3 notification engine against the local Supabase Postgres (docs/TECHNICAL_PLAN.md, sección 7).

Channels are fakes (a Telegram bot that records, Resend behind httpx's
MockTransport); the decision, the notifications log, the daily cap, dedupe,
the digest, click tracking and the Telegram buttons run for real. Run with
    TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:54322/postgres pytest
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest
from psycopg.types.json import Jsonb

import db
from db.repos import config as app_config
from db.repos import matches as matches_repo
from db.repos import notifications as repo
from db.repos.listings import rows_for_scoring
from notifications import service, templates
from notifications.channels.email import ResendEmailChannel
from notifications.channels.telegram import TelegramChannel
from notifications.channels.web import WebChannel
from notifications.digest import run_digest
from notifications.links import Links
from notifications.service import MatchCandidate, Notifier
from pgcase import PostgresTestCase, requires_db
from pipeline.ingest import ListingEvent

pytestmark = [pytest.mark.db, requires_db]

TG_USER = 864987866
EMAIL = "ana@automotive.test"
LINKS = Links("https://automotive.app")


class FakeBot:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_message(self, **kwargs):
        self.sent.append(kwargs)
        return type("Message", (), {"message_id": len(self.sent)})()


class NotificationsCase(PostgresTestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self._n = 0
        self.bot = FakeBot()
        self.emails: list[dict] = []

        def resend(request: httpx.Request) -> httpx.Response:
            self.emails.append(json.loads(request.content))
            return httpx.Response(200, json={"id": f"email_{len(self.emails)}"})

        client = httpx.AsyncClient(transport=httpx.MockTransport(resend))
        self.addAsyncCleanup(client.aclose)
        self.notifier = Notifier({
            "telegram": TelegramChannel(self.bot, LINKS),
            "email": ResendEmailChannel("re_test", "Automotive <alertas@automotive.test>", LINKS, client=client),
            "web": WebChannel(LINKS),
        })
        self.profile = await self.alert()
        self.user = await self.user_of(self.profile)

    # -- helpers -----------------------------------------------------------

    async def alert(self, *, user: int = TG_USER, channels=("telegram", "email", "web"),
                    frequency: str = "immediate", min_level: str = "good", email: str | None = EMAIL) -> int:
        [pid] = await db.create_alert(user_id=user, chat_id=user, name="Fiesta Titanium AMBA",
                                      filters={"marcas": ["Ford"], "modelos": ["Fiesta"],
                                               "sources": ["mercadolibre"]})
        async with db.connection() as cx:
            await cx.execute("UPDATE search_profiles SET channels = %s, notification_frequency = %s, "
                             "  notify_min_level = %s, bootstrapped_at = now() WHERE id = %s",
                             (list(channels), frequency, min_level, pid))
            await cx.execute("UPDATE profiles SET email = %s WHERE telegram_user_id = %s", (email, user))
        return pid

    async def user_of(self, profile_id: int) -> str:
        [r] = await self.rows("SELECT user_id::text AS id FROM search_profiles WHERE id = %s", profile_id)
        return r["id"]

    async def listing(self, **kw) -> int:
        self._n += 1
        row = dict(source="mercadolibre", external_id=f"n{self._n}", url=f"https://example.test/n{self._n}",
                   title="Ford Fiesta Titanium", make="Ford", model="Fiesta", trim="Titanium", year=2017,
                   price=10_300, currency="USD", price_usd=10_300, mileage_km=112_000)
        row.update(kw)
        cols = list(row)
        async with db.connection() as cx:
            r = await (await cx.execute(
                f"INSERT INTO listings ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id",
                list(row.values()))).fetchone()
        return r["id"]

    async def match(self, profile_id: int, listing_id: int, level: str, score: int, *,
                    backfill: bool = False, diff_pct: float | None = 8.0,
                    margin_ref: dict | None = None) -> MatchCandidate:
        ev = {"score": score, "level": level, "score_breakdown": {}, "match_reasons": {},
              "price_ref": {"n": 7, "median": 11_200, "diff_pct": diff_pct, "level_used": "model"},
              "red_flags": [], "scoring_version": "test", "margin_ref": margin_ref}
        async with db.connection() as cx:
            ids = await matches_repo.upsert_scored(cx, profile_id, [(listing_id, ev)], backfill=backfill)
        return MatchCandidate(profile_id, listing_id, ids.get(listing_id), ev)

    async def matched(self, *candidates: MatchCandidate) -> list[int]:
        async with db.connection() as cx:
            rows = await rows_for_scoring(cx, [c.listing_id for c in candidates])
        return await self.notifier.on_matches(list(candidates), rows)

    def drop(self, listing_id: int, snapshot_id: int = 1, **kw) -> ListingEvent:
        base = dict(snapshot_id=snapshot_id, old_price=11_500, new_price=10_800, currency="USD",
                    old_currency="USD", drop_pct=6.09)
        base.update(kw)
        return ListingEvent("price_drop", listing_id, "mercadolibre", f"n{listing_id}", **base)

    async def rows(self, sql: str, *params) -> list[dict]:
        async with db.connection() as cx:
            return await (await cx.execute(sql, params)).fetchall()

    async def notifications(self, channel: str | None = None) -> list[dict]:
        where = "WHERE channel = %s" if channel else ""
        return await self.rows(
            "SELECT id, kind::text AS kind, channel::text AS channel, status::text AS status, dedupe_key, "
            f"       listing_id, payload, digested_in FROM notifications {where} ORDER BY id",
            *([channel] if channel else []))

    async def set_config(self, key: str, value) -> None:
        [old] = await self.rows("SELECT value FROM app_config WHERE key = %s", key)

        async def restore() -> None:
            async with db.connection() as cx:
                await cx.execute("UPDATE app_config SET value = %s WHERE key = %s", (Jsonb(old["value"]), key))
            app_config.clear_config_cache()

        self._restore = restore
        async with db.connection() as cx:
            await cx.execute("UPDATE app_config SET value = %s WHERE key = %s", (Jsonb(value), key))
        app_config.clear_config_cache()

    async def asyncTearDown(self) -> None:
        if getattr(self, "_restore", None):
            await self._restore()
        await super().asyncTearDown()


class PlanCapTests(NotificationsCase):
    """plan_limits.immediate_alerts_per_day: each plan sets the user's daily cap."""

    LIMITS = {"enforced": True,
              "free": {"max_profiles": 1, "max_visible_results": 100, "immediate_alerts_per_day": 3},
              "pass": {"max_profiles": 3, "immediate_alerts_per_day": 10},
              "pro": {"max_profiles": 20, "immediate_alerts_per_day": 50}}

    async def high_matches(self, n: int) -> None:
        await self.matched(*[await self.match(self.profile, await self.listing(), "high", 90) for _ in range(n)])

    async def emailed(self) -> list[dict]:
        return [r for r in await self.notifications("email") if r["listing_id"] is not None]

    async def test_a_trial_gets_three_immediate_alerts_and_the_fourth_goes_to_the_digest(self):
        await self.set_config("plan_limits", self.LIMITS)
        async with db.connection() as cx:
            await cx.execute("UPDATE profiles SET free_trial_started_at = now() WHERE id = %s", (self.user,))
        await self.high_matches(4)
        rows = await self.emailed()
        self.assertEqual([r["status"] for r in rows], ["queued", "queued", "queued", "digest"])
        self.assertEqual(rows[3]["payload"]["degraded"], "daily_cap")

    async def test_what_the_trial_hides_is_never_announced_nor_takes_an_alert(self):
        # docs/PRUEBA_HONESTA.md: one slot left in the quota; the hidden matches never reach the engine.
        await self.set_config("plan_limits", self.LIMITS)
        async with db.connection() as cx:
            await cx.execute("UPDATE profiles SET free_trial_started_at = now() WHERE id = %s", (self.user,))
            await cx.execute("INSERT INTO free_trial_results (user_id, listing_id) "
                             "SELECT %s, -g FROM generate_series(1, 49) g", (self.user,))
        await self.high_matches(4)
        rows = await self.emailed()
        self.assertEqual([r["status"] for r in rows], ["queued"])
        [admitted] = await self.rows("SELECT listing_id FROM free_trial_results WHERE user_id = %s AND listing_id > 0",
                                     self.user)
        self.assertEqual(rows[0]["listing_id"], admitted["listing_id"])

    async def agency_with_48_alerts_today(self) -> None:
        async with db.connection() as cx:
            await cx.execute("UPDATE profiles SET plan = 'pro', plan_expires_at = now() + interval '20 days' "
                             " WHERE id = %s", (self.user,))
            for i in range(48):  # immediate alerts already sent today
                await cx.execute("INSERT INTO notifications (user_id, search_profile_id, kind, channel, status, "
                                 "  dedupe_key) VALUES (%s, %s, 'new_match', 'email', 'sent', %s)",
                                 (self.user, self.profile, f"match:earlier-{i}"))

    async def test_a_number_caps_a_paid_plan(self):
        await self.set_config("plan_limits", self.LIMITS)
        await self.agency_with_48_alerts_today()
        await self.high_matches(3)
        self.assertEqual([r["status"] for r in await self.emailed()], ["queued", "queued", "digest"])

    async def test_a_paid_plan_without_a_cap_gets_every_alert_at_once(self):
        # Juan, 30/12/2026: null in plan_limits (migration 20270217120000).
        await self.set_config("plan_limits", {**self.LIMITS, "pro": {"max_profiles": 20, "immediate_alerts_per_day": None}})
        await self.agency_with_48_alerts_today()
        await self.high_matches(5)
        rows = await self.emailed()
        self.assertEqual([r["status"] for r in rows], ["queued"] * 5)
        self.assertFalse([r for r in rows if "degraded" in r["payload"]])


class OpportunityThresholdTests(NotificationsCase):
    """Pro (3.2): the search's threshold, only while the plan includes it."""

    LIMITS = PlanCapTests.LIMITS
    emailed = PlanCapTests.emailed

    async def plan(self, plan: str, threshold: int | None) -> None:
        await self.set_config("plan_limits", {**self.LIMITS, "pro": {**self.LIMITS["pro"], "threshold_alerts": True}})
        async with db.connection() as cx:
            await cx.execute("UPDATE profiles SET plan = %s, plan_expires_at = now() + interval '20 days' "
                             " WHERE id = %s", (plan, self.user))
            await cx.execute("UPDATE search_profiles SET opportunity_threshold_pct = %s WHERE id = %s",
                             (threshold, self.profile))
            for i in range(50):  # the daily cap is already used up
                await cx.execute("INSERT INTO notifications (user_id, search_profile_id, kind, channel, status, "
                                 "  dedupe_key) VALUES (%s, %s, 'new_match', 'email', 'sent', %s)",
                                 (self.user, self.profile, f"match:earlier-{i}"))

    async def test_what_reaches_it_is_immediate_past_the_cap_and_does_not_count(self):
        await self.plan("pro", 10)
        reached = await self.match(self.profile, await self.listing(), "high", 90, diff_pct=12.0)
        short = await self.match(self.profile, await self.listing(), "high", 90, diff_pct=4.0)
        await self.matched(reached, short)
        rows = await self.emailed()
        self.assertEqual([(r["listing_id"], r["status"], r["payload"].get("threshold_pct"), r["payload"].get("degraded"))
                          for r in rows],
                         [(reached.listing_id, "queued", 10, None), (short.listing_id, "digest", None, None)])
        since = datetime.now(timezone.utc) - timedelta(days=1)
        self.assertEqual(await repo.sent_today([self.user], since), {self.user: 50})

    async def test_another_plan_ignores_it(self):
        await self.plan("pass", 10)
        self.assertIsNone((await repo.profile_audiences([self.profile]))[self.profile]["threshold_pct"])
        await self.matched(await self.match(self.profile, await self.listing(), "high", 90, diff_pct=30.0))
        [row] = await self.emailed()
        self.assertEqual((row["status"], row["payload"].get("degraded")), ("digest", "daily_cap"))


class UsdThresholdTests(NotificationsCase):
    """PRO-02: the threshold by margin in USD, only with dealer_margin and at
    least the plan's min_threshold_usd; its alerts don't count either."""

    LIMITS = PlanCapTests.LIMITS
    emailed = PlanCapTests.emailed

    @staticmethod
    def margin(low: float) -> dict:
        return {"v": 1, "dealer_median": 18_000.0, "dealer_n": 6, "n": 10, "level_used": "model",
                "asking_usd": 15_000.0, "reconditioning": {"pct": 5, "min_usd": 300, "usd": 750.0},
                "transfer": {"status": "no_zone", "usd": None}, "est_costs_usd": {"min": 750.0, "max": 750.0},
                "gross_margin_usd": {"min": low, "max": low + 10}, "gross_margin_pct": {"min": 5.0, "max": 6.0},
                "as_of": {"dealer_margin": "2026-11-02"}}

    async def plan(self, plan: str, threshold_usd: int | None) -> None:
        await self.set_config("plan_limits", {**self.LIMITS, "pro": {**self.LIMITS["pro"], "dealer_margin": True,
                                                                     "min_threshold_usd": 500}})
        async with db.connection() as cx:
            await cx.execute("UPDATE profiles SET plan = %s, plan_expires_at = now() + interval '20 days' "
                             " WHERE id = %s", (plan, self.user))
            await cx.execute("UPDATE search_profiles SET opportunity_threshold_usd = %s WHERE id = %s",
                             (threshold_usd, self.profile))
            for i in range(50):  # the daily cap is already used up
                await cx.execute("INSERT INTO notifications (user_id, search_profile_id, kind, channel, status, "
                                 "  dedupe_key) VALUES (%s, %s, 'new_match', 'email', 'sent', %s)",
                                 (self.user, self.profile, f"match:earlier-{i}"))

    async def test_what_reaches_it_is_immediate_past_the_cap_and_does_not_count(self):
        await self.plan("pro", 800)
        reached = await self.match(self.profile, await self.listing(), "high", 90, margin_ref=self.margin(1_000))
        short = await self.match(self.profile, await self.listing(), "high", 90, margin_ref=self.margin(300))
        await self.matched(reached, short)
        rows = await self.emailed()
        self.assertEqual([(r["listing_id"], r["status"], r["payload"].get("threshold_usd")) for r in rows],
                         [(reached.listing_id, "queued", 800), (short.listing_id, "digest", None)])
        self.assertEqual(rows[0]["payload"]["margin"]["usd_min"], 1_000)
        since = datetime.now(timezone.utc) - timedelta(days=1)
        self.assertEqual(await repo.sent_today([self.user], since), {self.user: 50})

    async def test_below_the_plan_s_minimum_it_is_ignored(self):
        await self.plan("pro", 400)
        self.assertIsNone((await repo.profile_audiences([self.profile]))[self.profile]["threshold_usd"])

    async def test_another_plan_ignores_it(self):
        await self.plan("pass", 800)
        audience = (await repo.profile_audiences([self.profile]))[self.profile]
        self.assertEqual((audience["threshold_usd"], audience["dealer_margin"]), (None, False))
        await self.matched(await self.match(self.profile, await self.listing(), "high", 90, margin_ref=self.margin(5_000)))
        [row] = await self.emailed()
        self.assertNotIn("margin", row["payload"])


class AlertTypesTests(NotificationsCase):
    """Acceptance: the three types of §22 reach Telegram and email with the right copy."""

    async def test_opportunity_new_match_and_price_drop_on_telegram_and_email(self):
        deal = await self.listing(published_at=datetime.now(timezone.utc) - timedelta(minutes=4))
        normal = await self.listing(price=11_000, price_usd=11_000, mileage_km=128_000)
        followed = await self.listing(price=10_800, price_usd=10_800)
        await self.matched(await self.match(self.profile, deal, "high", 88),
                           await self.match(self.profile, normal, "good", 74))
        await self.match(self.profile, followed, "good", 81, backfill=True)
        await self.notifier.on_listing_events([self.drop(followed)])

        self.assertEqual(await self.notifier.deliver(), 9)          # 3 alerts × 3 channels

        tg = [m["text"] for m in self.bot.sent]
        self.assertTrue(tg[0].startswith(
            "<b>🔥 Nueva oportunidad</b>\n<b>Ford Fiesta Titanium 2017</b>\n112.000 km\nUSD 10.300\n"
            "Opportunity Score 88/100\n8% debajo de publicaciones comparables.\nPublicado hace 4 minutos.\n"))
        self.assertTrue(tg[1].startswith(
            "<b>🚗 Nuevo vehículo encontrado</b>\n<b>Ford Fiesta Titanium 2017</b>\n128.000 km\nUSD 11.000\n"))
        self.assertTrue(tg[2].startswith(
            "<b>📉 Bajó de precio</b>\n<b>Ford Fiesta Titanium 2017</b>\nAntes: USD 11.500\n"
            "Ahora: USD 10.800\n-6,1%\n"))
        self.assertEqual({m["chat_id"] for m in self.bot.sent}, {TG_USER})

        mails = {m["subject"].split(":")[0]: m for m in self.emails}
        self.assertEqual(set(mails), {"🔥 Nueva oportunidad", "🚗 Nuevo vehículo encontrado", "📉 Bajó de precio"})
        self.assertTrue(mails["🔥 Nueva oportunidad"]["text"].startswith(
            "🔥 Nueva oportunidad\nFord Fiesta Titanium 2017\n112.000 km\nUSD 10.300\nOpportunity Score 88/100\n"
            "8% debajo de publicaciones comparables.\nPublicado hace 4 minutos.\n"))
        self.assertTrue(mails["📉 Bajó de precio"]["text"].startswith(
            "📉 Bajó de precio\nFord Fiesta Titanium 2017\nAntes: USD 11.500\nAhora: USD 10.800\n-6,1%\n"))
        self.assertEqual({tuple(m["to"]) for m in self.emails}, {(EMAIL,)})

        rows = await self.notifications()
        self.assertEqual({r["status"] for r in rows}, {"sent"})
        self.assertEqual(sorted({r["kind"] for r in rows}), ["new_match", "opportunity", "price_drop"])
        web = [r for r in rows if r["channel"] == "web"]
        self.assertEqual(web[0]["payload"]["web"]["title"], "🔥 Nueva oportunidad")
        [n] = await self.rows("SELECT count(*) AS n FROM events WHERE name = 'alert_sent'")
        self.assertEqual(n["n"], 9)

    async def test_below_min_level_is_silent(self):
        await self.matched(await self.match(self.profile, await self.listing(), "match", 60))
        self.assertEqual(await self.notifications(), [])

    async def test_without_email_or_telegram_only_the_web_inbox(self):
        pid = await self.alert(user=1, email=None)
        async with db.connection() as cx:
            await cx.execute("UPDATE profiles SET telegram_chat_id = NULL WHERE telegram_user_id = 1")
        await self.matched(await self.match(pid, await self.listing(), "high", 90))
        self.assertEqual([r["channel"] for r in await self.notifications()], ["web"])


class DedupeTests(NotificationsCase):
    """Acceptance: the same listing never generates two alerts of the same type."""

    async def test_the_same_match_twice_and_through_another_profile(self):
        lid = await self.listing()
        other = await self.alert()                                  # same user, second profile
        await self.matched(await self.match(self.profile, lid, "good", 75))
        await self.matched(await self.match(self.profile, lid, "good", 75))
        await self.matched(await self.match(other, lid, "high", 92))  # now 🔥 elsewhere: still one
        await self.notifier.deliver()
        rows = await self.notifications("telegram")
        self.assertEqual([(r["kind"], r["dedupe_key"]) for r in rows], [("new_match", f"match:{lid}")])
        self.assertEqual(len(self.bot.sent), 1)

    async def test_one_alert_per_user_with_the_highest_level(self):
        lid = await self.listing()
        other = await self.alert()
        await self.matched(await self.match(self.profile, lid, "good", 75),
                           await self.match(other, lid, "high", 92))
        rows = await self.notifications("telegram")
        self.assertEqual([(r["kind"], r["payload"]["match"]["level"]) for r in rows], [("opportunity", "high")])

    async def test_a_price_drop_once_per_snapshot(self):
        lid = await self.listing()
        await self.match(self.profile, lid, "good", 75, backfill=True)
        await self.notifier.on_listing_events([self.drop(lid, 10)])
        await self.notifier.on_listing_events([self.drop(lid, 10)])
        await self.notifier.on_listing_events([self.drop(lid, 11, old_price=10_800, new_price=10_000,
                                                         drop_pct=7.4)])
        keys = [r["dedupe_key"] for r in await self.notifications("telegram")]
        self.assertEqual(keys, [f"price_drop:{lid}:10", f"price_drop:{lid}:11"])

    async def test_two_users_are_independent(self):
        lid = await self.listing()
        other = await self.alert(user=2, email="beto@automotive.test")
        await self.matched(await self.match(self.profile, lid, "high", 90),
                           await self.match(other, lid, "high", 90))
        self.assertEqual(len(await self.notifications("telegram")), 2)


class DailyCapAndDigestTests(NotificationsCase):
    async def test_with_the_cap_at_2_the_third_alert_goes_to_the_digest(self):
        await self.set_config("alerts_max_per_user_day", 2)
        ids = [await self.listing() for _ in range(3)]
        for lid in ids:                                              # one per crawl batch
            await self.matched(await self.match(self.profile, lid, "high", 90))
        await self.notifier.deliver()

        rows = await self.notifications("telegram")
        self.assertEqual([r["status"] for r in rows], ["sent", "sent", "digest"])
        self.assertEqual(rows[2]["payload"]["degraded"], "daily_cap")
        self.assertEqual(len(self.bot.sent), 2)

        self.assertEqual(await run_digest(self.notifier), 3)         # telegram, email, web
        [digest] = [r for r in await self.notifications("telegram") if r["kind"] == "digest"]
        self.assertEqual(digest["status"], "sent")
        self.assertEqual(digest["payload"]["degraded"], 1)
        self.assertEqual([i["listing_id"] for i in digest["payload"]["items"]], [ids[2]])
        [carried] = [r for r in await self.notifications("telegram") if r["listing_id"] == ids[2]]
        self.assertEqual(carried["digested_in"], digest["id"])
        self.assertTrue(self.bot.sent[-1]["text"].startswith("<b>🗓 Tu resumen del día</b>\n"
                                                             "1 alerta superó el tope diario"))
        # Running again the same day (a restart) creates nothing.
        self.assertEqual(await run_digest(self.notifier), 0)

    async def test_daily_profiles_top_matches_and_gone_listings(self):
        pid = await self.alert(user=3, email=None, channels=("telegram",), frequency="daily")
        user = await self.user_of(pid)
        good = await self.listing(price=10_900, price_usd=10_900)
        low = await self.listing(price=12_900, price_usd=12_900)
        saved = await self.listing()
        async with db.connection() as cx:
            await cx.execute("INSERT INTO user_listing_interactions (user_id, listing_id, saved) "
                             "VALUES (%s, %s, true)", (user, saved))
        await self.matched(await self.match(pid, good, "good", 76),
                           await self.match(pid, low, "low", 35))
        await self.notifier.on_listing_events([ListingEvent("listing_gone", saved, "mercadolibre", "x")])
        self.assertEqual(await self.notifier.deliver(), 0)           # all waits for the digest

        await run_digest(self.notifier)
        [digest] = [r for r in await self.notifications("telegram") if r["kind"] == "digest"]
        items = [(i["section"], i["listing_id"]) for i in digest["payload"]["items"]]
        self.assertEqual(items, [("matches", good), ("matches", low), ("gone", saved)])
        text = self.bot.sent[-1]["text"]
        self.assertIn("<b>Publicaciones nuevas</b>", text)
        self.assertIn("🟢 76 · ", text)
        self.assertIn("⚪ 35 · ", text)                                # below min level: digest only
        self.assertIn("<b>Ya no están disponibles</b>", text)

    async def test_a_saved_listing_price_drop_is_immediate_even_on_a_daily_profile(self):
        pid = await self.alert(user=4, email=None, channels=("telegram",), frequency="daily")
        user = await self.user_of(pid)
        lid = await self.listing()
        async with db.connection() as cx:
            await cx.execute("INSERT INTO user_listing_interactions (user_id, listing_id, saved) "
                             "VALUES (%s, %s, true)", (user, lid))
        await self.notifier.on_listing_events([self.drop(lid)])
        self.assertEqual(await self.notifier.deliver(), 1)
        self.assertIn("Bajó de precio", self.bot.sent[0]["text"])


class TrackingTests(NotificationsCase):
    """public.track_notification_click, what the web's /r/<id> calls (sección 7.3):
    click = opened. The web's route handler (web/app/r/) and its e2e cover HTTP."""

    async def sent(self) -> dict:
        lid = await self.listing()
        await self.matched(await self.match(self.profile, lid, "high", 90))
        [n] = await self.notifications("telegram")
        return n

    async def test_a_click_records_and_returns_the_listing(self):
        n = await self.sent()
        r = await repo.track_click(n["id"], "listing")
        self.assertEqual((r["listing_id"], r["url"]), (n["listing_id"], "https://example.test/n1"))
        [row] = await self.rows("SELECT clicked_at, opened_at FROM notifications WHERE id = %s", n["id"])
        self.assertIsNotNone(row["clicked_at"])
        self.assertEqual(row["clicked_at"], row["opened_at"])
        [ev] = await self.rows("SELECT props FROM events WHERE name = 'alert_clicked'")
        self.assertEqual((ev["props"]["notification_id"], ev["props"]["to"]), (n["id"], "listing"))

        # The first click stays the "opened" time; later clicks are events.
        await repo.track_click(n["id"], "detail")
        [again] = await self.rows("SELECT clicked_at FROM notifications WHERE id = %s", n["id"])
        self.assertEqual(again["clicked_at"], row["clicked_at"])
        self.assertEqual(len(await self.rows("SELECT 1 FROM events WHERE name = 'alert_clicked'")), 2)

    async def test_peek_does_not_count(self):
        n = await self.sent()
        r = await repo.peek_click(n["id"])
        self.assertEqual(r["url"], "https://example.test/n1")
        [row] = await self.rows("SELECT clicked_at FROM notifications WHERE id = %s", n["id"])
        self.assertIsNone(row["clicked_at"])
        self.assertEqual(await self.rows("SELECT 1 FROM events WHERE name = 'alert_clicked'"), [])

    async def test_unknown_ids_and_foreign_listings_return_nothing(self):
        n = await self.sent()
        other = await self.listing()
        self.assertIsNone(await repo.track_click(999999, "listing"))
        self.assertIsNone(await repo.track_click(n["id"], "listing", other))
        self.assertIsNone(await repo.peek_click(n["id"], other))

    async def test_a_digest_item_marks_the_row_it_carries(self):
        await self.set_config("alerts_max_per_user_day", 0)
        lid = await self.listing()
        await self.matched(await self.match(self.profile, lid, "high", 90))
        await run_digest(self.notifier)
        [digest] = [r for r in await self.notifications("telegram") if r["kind"] == "digest"]
        r = await repo.track_click(digest["id"], "listing", lid)
        self.assertEqual(r["listing_id"], lid)
        clicked = await self.rows("SELECT kind::text AS kind FROM notifications "
                                  "WHERE channel = 'telegram' AND clicked_at IS NOT NULL ORDER BY id")
        self.assertEqual([c["kind"] for c in clicked], ["opportunity", "digest"])


class TelegramActionTests(NotificationsCase):
    async def sent(self) -> dict:
        lid = await self.listing()
        await self.matched(await self.match(self.profile, lid, "high", 90))
        [n] = await self.notifications("telegram")
        return n

    async def interaction(self, listing_id: int) -> dict:
        [row] = await self.rows("SELECT status::text AS status FROM user_listing_interactions "
                                "WHERE listing_id = %s", listing_id)
        return row

    async def test_me_interesa_and_descartar(self):
        n = await self.sent()
        self.assertIsNotNone(await repo.apply_telegram_action(n["id"], TG_USER, "interested"))
        self.assertEqual((await self.interaction(n["listing_id"]))["status"], "interested")
        await repo.apply_telegram_action(n["id"], TG_USER, "discarded")
        self.assertEqual((await self.interaction(n["listing_id"]))["status"], "discarded")
        names = [r["name"] for r in await self.rows("SELECT name FROM events WHERE name LIKE 'listing_%%' ORDER BY id")]
        self.assertEqual(names, ["listing_status_changed", "listing_status_changed", "listing_discarded"])
        [row] = await self.rows("SELECT opened_at FROM notifications WHERE id = %s", n["id"])
        self.assertIsNotNone(row["opened_at"])

    async def test_only_the_owner(self):
        n = await self.sent()
        self.assertIsNone(await repo.apply_telegram_action(n["id"], 1, "interested"))
        self.assertEqual(await self.rows("SELECT 1 FROM user_listing_interactions"), [])

    async def test_never_downgrades_a_later_status(self):
        n = await self.sent()
        async with db.connection() as cx:
            await cx.execute("INSERT INTO user_listing_interactions (user_id, listing_id, status) "
                             "VALUES (%s, %s, 'contacted')", (self.user, n["listing_id"]))
        await repo.apply_telegram_action(n["id"], TG_USER, "interested")
        self.assertEqual((await self.interaction(n["listing_id"]))["status"], "contacted")

    async def test_a_discarded_listing_is_not_notified_again(self):
        n = await self.sent()
        await repo.apply_telegram_action(n["id"], TG_USER, "discarded")
        await self.notifier.on_listing_events([self.drop(n["listing_id"])])
        self.assertEqual([r["kind"] for r in await self.notifications("telegram")], ["opportunity"])


class PriceTrackTests(NotificationsCase):
    """PAR-03: the drops come from public.listing_price_tracks() (migration 20261121120000)."""

    async def snapshots(self, listing_id: int, *points: tuple[int, float, str, float, float | None]) -> None:
        """(days ago, price, currency, price_usd, fx_rate), oldest first."""
        async with db.connection() as cx:
            for days, price, currency, usd, fx in points:
                await cx.execute(
                    "INSERT INTO listing_snapshots (listing_id, observed_at, price, currency, price_usd, fx_rate, "
                    "  attrs_hash, change_kind) VALUES (%s, now() - make_interval(days => %s), %s, %s, %s, %s, 'h', %s)",
                    (listing_id, days, price, currency, usd, fx, "new" if days == points[0][0] else "price"))

    async def test_the_repo_reads_the_function(self):
        usd = await self.listing(price=9_000, price_usd=9_000)
        ars = await self.listing(price=10_800_000, currency="ARS", price_usd=7_200)
        bare = await self.listing()
        await self.snapshots(usd, (10, 10_000, "USD", 10_000, None), (6, 9_500, "USD", 9_500, None),
                             (2, 9_000, "USD", 9_000, None))
        await self.snapshots(ars, (10, 12_000_000, "ARS", 10_000, 1_200), (5, 10_800_000, "ARS", 7_200, 1_500))
        tracks = await repo.price_tracks([usd, ars, bare, usd])
        self.assertEqual(set(tracks), {usd, ars})
        self.assertEqual((tracks[usd]["drops"], float(tracks[usd]["cum_pct"]), float(tracks[usd]["cum_usd"])),
                         (2, 10.0, 1_000.0))
        self.assertEqual((tracks[ars]["drops"], float(tracks[ars]["cum_pct"]), float(tracks[ars]["cum_usd"])),
                         (1, 10.0, 800.0))
        self.assertEqual(await repo.price_tracks([]), {})

    async def test_halves_come_rounded_as_the_web_shows_them(self):
        # 40.008 → 37.507,50: USD 2.500,50, exactly 6,25 %. The function rounds both
        # (web/e2e/price-tracks.spec.ts checks the same listing on the card and the page).
        halves = await self.listing(price=37_507.5, price_usd=37_507.5)
        await self.snapshots(halves, (7, 40_008, "USD", 40_008, None), (1, 37_507.5, "USD", 37_507.5, None))
        track = (await repo.price_tracks([halves]))[halves]
        self.assertEqual((track["cum_pct"], track["cum_usd"]), (Decimal("6.3"), Decimal("2501")))
        self.assertEqual(templates.price_track_line(service.price_track_payload(track)),
                         "Bajó 1 vez desde que la vimos: -USD 2.501 (-6,3%).")

    async def test_an_opportunity_carries_its_drops_and_the_digest_recomputes_them(self):
        deal = await self.listing(price=9_000, price_usd=9_000)
        await self.snapshots(deal, (10, 10_000, "USD", 10_000, None), (3, 9_000, "USD", 9_000, None))
        await self.matched(await self.match(self.profile, deal, "high", 90))
        [row] = [r for r in await self.notifications("email") if r["kind"] == "opportunity"]
        self.assertEqual(row["payload"]["price_track"]["drops"], 1)
        self.assertEqual(row["payload"]["price_track"]["cum_usd"], 1_000.0)
        await self.notifier.deliver()
        [mail] = [m for m in self.emails if m["subject"].startswith("🔥")]
        self.assertIn("Bajó 1 vez desde que la vimos: -USD 1.000 (-10,0%).", mail["text"])

        # A daily search: the digest reads the drops again when it is built.
        pid = await self.alert(user=5, email=None, channels=("telegram",), frequency="daily")
        await self.matched(await self.match(pid, deal, "high", 90))
        await self.snapshots(deal, (1, 8_500, "USD", 8_500, None))
        await run_digest(self.notifier)
        [digest] = [r for r in await self.notifications("telegram") if r["kind"] == "digest"]
        [item] = digest["payload"]["items"]
        self.assertEqual((item["price_track"]["drops"], item["price_track"]["cum_usd"]), (2, 1_500.0))


class TotalCostTests(NotificationsCase):
    """PAR-01: the audience brings the plan's total_cost flag and the search's
    zones; fx.latest_stored reads the stored quote (blue first) without the
    network; an opportunity of a Particular user carries payload['total_cost']."""

    async def plan(self, plan: str) -> None:
        async with db.connection() as cx:
            await cx.execute("UPDATE profiles SET plan = %s, plan_expires_at = now() + interval '20 days' WHERE id = %s",
                             (plan, self.user))
            await cx.execute("UPDATE search_profiles SET origin_lat = -34.5875, origin_lon = -58.42, radius_km = 20, "
                             "  filters = filters || %s WHERE id = %s",
                             (Jsonb({"location_label": "Palermo, CABA",
                                     "extra_locations": [{"label": "Córdoba", "lat": -31.4201, "lon": -64.1888,
                                                          "radius_km": 40}]}), self.profile))

    async def test_audiences_carry_the_flag_and_the_zones(self):
        await self.plan("pass")
        a = (await repo.profile_audiences([self.profile]))[self.profile]
        self.assertIs(a["total_cost"], True)
        self.assertEqual((a["origin_lat"], a["origin_lon"], a["location_label"]), (-34.5875, -58.42, "Palermo, CABA"))
        self.assertEqual(a["extra_locations"], [{"label": "Córdoba", "lat": -31.4201, "lon": -64.1888, "radius_km": 40}])
        await self.plan("pro")   # since 20270216120000
        self.assertIs((await repo.profile_audiences([self.profile]))[self.profile]["total_cost"], True)
        # The free plan has it during the pilot; the toggle takes it away without a deploy.
        async with db.connection() as cx:
            await cx.execute("UPDATE profiles SET plan = 'free', plan_expires_at = NULL WHERE id = %s", (self.user,))
        self.assertIs((await repo.profile_audiences([self.profile]))[self.profile]["total_cost"], True)
        [limits] = await self.rows("SELECT value FROM app_config WHERE key = 'plan_limits'")
        await self.set_config("plan_limits", {**limits["value"], "free": {**limits["value"]["free"], "total_cost": False}})
        self.assertIs((await repo.profile_audiences([self.profile]))[self.profile]["total_cost"], False)

    async def test_latest_stored_prefers_blue_without_the_network(self):
        from db.repos import fx as fx_repo
        async with db.connection() as cx:
            self.assertIsNone(await fx_repo.latest_stored(cx))
            await cx.execute("INSERT INTO fx_rates (date, kind, rate, source) VALUES "
                             " (current_date - 1, 'blue', 1300, 't'), (current_date, 'oficial', 1000, 't'), "
                             " (current_date - 5, 'blue', 1200, 't')")
            got = await fx_repo.latest_stored(cx)
            self.assertEqual((got["rate"], got["kind"]), (1300.0, "blue"))
            self.assertIsInstance(got["date"], str)
            await cx.execute("DELETE FROM fx_rates WHERE kind = 'blue'")
            self.assertEqual((await fx_repo.latest_stored(cx))["kind"], "oficial")

    async def test_an_opportunity_of_a_particular_user_carries_the_estimate(self):
        await self.plan("pass")
        # Golden case 28 (CABA and the rest of the country): ARS 20.000.000, its price_usd at 1.300.
        deal = await self.listing(price=20_000_000, currency="ARS", price_usd=15_384.62, body_type="sedan",
                                  seller_type="private")
        other = await self.listing(price=20_000_000, currency="ARS", price_usd=15_384.62, body_type="sedan")
        await self.matched(await self.match(self.profile, deal, "high", 90),
                           await self.match(self.profile, other, "good", 75))
        rows = {r["listing_id"]: r for r in await self.notifications("email")}
        self.assertEqual(rows[deal]["payload"]["total_cost"],
                         {"ars_min": 20527000, "ars_max": 21518000, "usd_min": 15790, "usd_max": 16560, "missing": [],
                          "jurisdiction": ["caba", "rest"], "as_of": "2026-10-30"})
        self.assertNotIn("total_cost", rows[other]["payload"])
        await self.notifier.deliver()
        [mail] = [m for m in self.emails if m["subject"].startswith("🔥")]
        self.assertIn("Costo total estimado: USD 15.790 – 16.560 (ARS 20.527.000 – 21.518.000). Parámetros al 30/10.",
                      mail["text"].splitlines())


@requires_db
class InMomentOfferTests(NotificationsCase):
    """Oferta en el momento, pieza A: the pass's line from the account's 2nd emailed alert, with the switch on."""

    async def two_alerts(self) -> list[dict]:
        await self.matched(await self.match(self.profile, await self.listing(), "good", 74))
        self.assertEqual(await self.notifier.deliver(), 3)
        await self.matched(await self.match(self.profile, await self.listing(price=11_000, price_usd=11_000), "good", 75))
        self.assertEqual(await self.notifier.deliver(), 3)
        return [m for m in self.emails]

    async def test_switch_off_nothing_changes(self):
        mails = await self.two_alerts()
        self.assertFalse(any("Activar por" in m["text"] for m in mails))
        [n] = await self.rows("SELECT count(*) AS n FROM events WHERE name = 'in_moment_offer_viewed'")
        self.assertEqual(n["n"], 0)

    async def test_from_the_second_email_with_the_pass_price_and_its_event(self):
        await self.set_config("in_moment_offer", {"email": True, "interstitial": False, "detail_card": False})
        first, second = await self.two_alerts()
        self.assertNotIn("Activar por", first["text"])
        self.assertIn("Activar por $5.000", second["text"])
        self.assertIn("/r/", second["text"].split("Activar por $5.000: ")[1])
        rows = [r for r in await self.notifications("email")]
        self.assertNotIn("in_moment_offer", rows[0]["payload"])
        self.assertEqual(rows[1]["payload"]["in_moment_offer"]["amount"], 5000)
        events = await self.rows("SELECT props FROM events WHERE name = 'in_moment_offer_viewed'")
        self.assertEqual([e["props"]["piece"] for e in events], ["email"])
        self.assertEqual(events[0]["props"]["notification_id"], rows[1]["id"])

    async def test_a_paid_plan_never_gets_it(self):
        await self.set_config("in_moment_offer", {"email": True, "interstitial": False, "detail_card": False})
        async with db.connection() as cx:
            await cx.execute("UPDATE profiles SET plan = 'pass', plan_expires_at = now() + interval '7 days' "
                             "WHERE id = %s", (self.user,))
        mails = await self.two_alerts()
        self.assertFalse(any("Activar por" in m["text"] for m in mails))
