"""Real isolated PostgreSQL checks for automatic access and hostile/repeated money events."""
import asyncio
import pytest
from psycopg.types.json import Jsonb
from pgcase import PostgresTestCase, requires_db
import test_commercial_postgres as commercial
import db

pytestmark = [pytest.mark.db, requires_db]

# The founder link config in tests (agency_founders, 20261213120000_pro_founder_link.sql).
FOUNDER = {"slots": 10, "months": 3, "amount": 50000, "code": "abc123def456"}

class MercadoPagoTests(PostgresTestCase):
    account = commercial.CommercialTests.account
    rows = commercial.CommercialTests.rows
    access = commercial.CommercialTests.access

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.config = await self.rows("SELECT key,value FROM app_config WHERE key IN ('plan_limits','commercial_pilot','agency_founders')")
        await self.rows("UPDATE billing_checkouts SET founder_number=NULL, founder_price_until=NULL")
        await self.rows("UPDATE app_config SET value=jsonb_set(value,'{enforced}','true') WHERE key='plan_limits'")
        await self.rows("UPDATE app_config SET value='{\"enabled\":true}' WHERE key='commercial_pilot'")
        self.user = await self.account()
        # The offer in force (pro_offer: 20261026120000_pro_price.sql moved Pro to its own version).
        self.offer = (await self.rows("SELECT value FROM app_config WHERE key='pro_offer'"))[0]['value']

    async def asyncTearDown(self):
        await self.rows("UPDATE billing_checkouts SET status='cancelled'")
        for row in self.config:
            await self.rows("UPDATE app_config SET value=%s WHERE key=%s", Jsonb(row['value']), row['key'])
        await super().asyncTearDown()

    async def checkout(self, offer='pass_30'):
        return (await self.rows("SELECT begin_billing_checkout(%s,%s,'buyer@automotive.test',%s,%s) AS v", self.user, offer,
                                self.offer['version'], self.offer[offer]['amount']))[0]['v']

    async def apply(self, checkout, ref='123', status='approved', amount=None, start="now()", end="now()+interval '30 days'"):
        return (await self.rows(f"SELECT apply_mercadopago_payment(%s,%s,%s,%s::numeric,'ARS',now(),{start},{end}) AS id", checkout['id'], ref, status, amount or checkout['amount']))[0]['id']

    async def test_atomic_checkout_privileges_paid_access_and_terminal_refund(self):
        attempts = await asyncio.gather(self.checkout(), self.checkout())
        self.assertEqual(attempts[0]['id'], attempts[1]['id'])
        self.assertEqual(sum(row['new'] for row in attempts), 1)
        checkout = attempts[0]
        other = await self.account()
        self.assertEqual(await self.rows("SELECT * FROM billing_checkouts", actor=other), [])
        with self.assertRaisesRegex(Exception, 'permission denied'):
            await self.rows("SELECT begin_billing_checkout(%s,'pass_30','buyer@automotive.test',%s,%s)", self.user,
                            self.offer['version'], self.offer['pass_30']['amount'], actor=self.user)
        with self.assertRaisesRegex(Exception, 'offer_changed'):
            await self.rows("SELECT begin_billing_checkout(%s,'pass_30','buyer@automotive.test',%s,1)", self.user, self.offer['version'])
        with self.assertRaisesRegex(Exception, 'permission denied'):
            await self.rows("UPDATE billing_checkouts SET status='paid' WHERE id=%s", checkout['id'], actor=self.user)
        with self.assertRaisesRegex(Exception, 'payment_mismatch'):
            await self.apply(checkout, amount=1)
        await self.apply(checkout, status='pending')
        self.assertEqual((await self.access())['plan'], 'free')
        paid = await self.apply(checkout)
        expiry = (await self.access())['expires_at']
        self.assertEqual((await self.access())['plan'], 'pass')
        self.assertEqual(await self.apply(checkout), paid)
        self.assertEqual((await self.access())['expires_at'], expiry)
        await self.apply(checkout, status='refunded')
        await self.apply(checkout)  # Stale/replayed approval cannot restore access.
        self.assertEqual((await self.access())['plan'], 'free')
        await self.apply(checkout, ref='124', status='charged_back')  # Terminal event arrived before approval.
        await self.apply(checkout, ref='124')
        self.assertEqual((await self.access())['plan'], 'free')

    async def test_recurring_invoice_order_cancel_retains_paid_period_and_guards_delete(self):
        checkout = await self.checkout('pro_monthly')
        await self.apply(checkout, status='authorized')
        self.assertEqual((await self.access())['plan'], 'free')
        with self.assertRaisesRegex(Exception, 'cancel_subscription_before_deleting'):
            await self.rows("DELETE FROM profiles WHERE id=%s", self.user)
        await self.apply(checkout, end="now()+interval '1 month'")
        expiry = (await self.access())['expires_at']
        await self.apply(checkout, ref='125', start="now()-interval '1 month'", end="now()")
        self.assertEqual((await self.access())['expires_at'], expiry)
        await self.rows("UPDATE billing_checkouts SET status='cancelled' WHERE id=%s", checkout['id'])
        self.assertEqual((await self.access())['plan'], 'pro')
        await self.rows("DELETE FROM profiles WHERE id=%s", self.user)
        self.assertEqual(await self.rows("SELECT * FROM billing_checkouts WHERE user_id=%s", self.user), [])

    async def test_telegram_merge_keeps_checkout_payment_and_subscription_owner(self):
        target = self.user
        [search] = await db.create_alert(user_id=865004999, chat_id=865004999, name='Fiesta', filters={'marcas':['Ford'],'modelos':['Fiesta']})
        self.user = (await self.rows("SELECT user_id FROM search_profiles WHERE id=%s", search))[0]['user_id']
        checkout = await self.checkout('pro_monthly')
        paid = await self.apply(checkout, end="now()+interval '1 month'")
        code = (await self.rows("SELECT telegram_link_code FROM profiles WHERE id=%s", target))[0]['telegram_link_code']
        self.assertEqual(await db.link_telegram(code, 865004999, 865004999), target)
        self.user = target
        self.assertEqual(str((await self.rows("SELECT user_id FROM billing_checkouts WHERE id=%s", checkout['id']))[0]['user_id']), target)
        self.assertEqual((await self.access())['plan'], 'pro')
        self.assertEqual(await self.apply(checkout), paid)

    # -- precio fundador (docs/PLANES_2026-10.md) ----------------------------

    async def begin_founder(self, user, ref, code=None, amount=None):
        """A Pro checkout from the private founder link (20261213120000_pro_founder_link.sql)."""
        return (await self.rows("SELECT begin_billing_checkout(%s,'pro_monthly',%s,%s,%s,%s) AS v", user, f"buyer{ref}@automotive.test",
                                self.offer['version'], amount or FOUNDER['amount'], code or FOUNDER['code']))[0]['v']

    async def subscribe(self, ref, status='approved', founder=True):
        """A new account's Pro subscription and its first Mercado Pago payment; from the founder link unless `founder` is False."""
        user = await self.account()
        if founder:
            checkout = await self.begin_founder(user, ref)
        else:
            checkout = (await self.rows("SELECT begin_billing_checkout(%s,'pro_monthly',%s,%s,%s) AS v", user, f"buyer{ref}@automotive.test",
                                        self.offer['version'], self.offer['pro_monthly']['amount']))[0]['v']
        await self.apply(checkout, ref=ref, status=status)
        return checkout

    async def founder(self, checkout):
        return (await self.rows("SELECT founder_number, founder_price_until, user_id::text AS user_id FROM billing_checkouts WHERE id=%s", checkout['id']))[0]

    async def founder_slots(self, value):
        await self.rows("UPDATE app_config SET value=%s WHERE key='agency_founders'", Jsonb(value))

    async def offer_left(self):
        return (await self.rows("SELECT founder_offer(%s) AS v", FOUNDER['code']))[0]['v']

    async def test_founder_link_subscriptions_keep_their_price_for_three_months(self):
        await self.founder_slots({**FOUNDER, "slots": 10})
        first = await self.subscribe('901')
        self.assertEqual(first['amount'], FOUNDER['amount'])
        row = await self.founder(first)
        self.assertEqual(row['founder_number'], 1)
        [paid] = await self.rows("SELECT paid_at + interval '3 months' AS until, amount FROM commercial_payments WHERE checkout_id=%s", first['id'])
        self.assertEqual((row['founder_price_until'], paid['amount']), (paid['until'], FOUNDER['amount']))
        [event] = await self.rows("SELECT props FROM events WHERE name='agency_founder_marked' AND user_id=%s", row['user_id'])
        self.assertEqual((event['props']['founder_number'], event['props']['amount']), (1, FOUNDER['amount']))
        [started] = await self.rows("SELECT props FROM events WHERE name='checkout_started' AND user_id=%s", row['user_id'])
        self.assertEqual((started['props']['founder'], started['props']['amount']), (True, FOUNDER['amount']))
        # Later payments neither move the date nor take another slot.
        await self.apply(first, ref='902', start="now()-interval '30 days'", end="now()")
        self.assertEqual(await self.founder(first), row)
        self.assertEqual((await self.founder(await self.subscribe('903')))['founder_number'], 2)
        # Pro at the normal price, without the link, is not a founder.
        regular = await self.subscribe('906', founder=False)
        self.assertEqual((regular['amount'], (await self.founder(regular))['founder_number']),
                         (self.offer['pro_monthly']['amount'], None))
        # A pass is not a subscription.
        particular = await self.checkout()
        await self.apply(particular, ref='904')
        self.assertIsNone((await self.founder(particular))['founder_number'])
        # An authorized subscription without an approved payment has not started.
        self.assertIsNone((await self.founder(await self.subscribe('905', status='authorized')))['founder_number'])

    async def test_the_founder_link_needs_its_code_its_price_and_a_free_place(self):
        await self.founder_slots({**FOUNDER, "slots": 1})
        self.assertEqual(await self.offer_left(), {"amount": 50000, "months": 3, "slots": 1, "left": 1,
                                                   "regular": self.offer['pro_monthly']['amount']})
        for code in ('ffffffffffff', 'abc', None):
            [none] = await self.rows("SELECT founder_offer(%s) AS v", code)
            self.assertIsNone(none['v'])
        user = await self.account()
        with self.assertRaisesRegex(Exception, 'founder_invalid'):
            await self.begin_founder(user, '941', code='ffffffffffff')
        with self.assertRaisesRegex(Exception, 'offer_changed'):          # the link's price, not the normal one
            await self.begin_founder(user, '941', amount=self.offer['pro_monthly']['amount'])
        with self.assertRaisesRegex(Exception, 'invalid_checkout'):       # Pro only
            await self.rows("SELECT begin_billing_checkout(%s,'pass_30','b@automotive.test',%s,%s,%s)", user,
                            self.offer['version'], self.offer['pass_30']['amount'], FOUNDER['code'])
        # A founder checkout waiting for its first payment holds the place.
        await self.begin_founder(user, '941')
        self.assertEqual((await self.offer_left())['left'], 0)
        with self.assertRaisesRegex(Exception, 'founder_full'):
            await self.begin_founder(await self.account(), '942')
        # After two days it no longer does.
        await self.rows("UPDATE billing_checkouts SET created_at = now() - interval '3 days' WHERE user_id=%s", user)
        self.assertEqual((await self.offer_left())['left'], 1)
        # No code configured, or no places: the link is closed.
        for closed in ({**FOUNDER, "code": None}, {**FOUNDER, "slots": 0}):
            await self.founder_slots(closed)
            self.assertIsNone(await self.offer_left())

    async def test_founder_slots_run_out_and_a_bad_config_never_blocks_a_payment(self):
        await self.founder_slots({**FOUNDER, "slots": 2})
        numbers = [(await self.founder(await self.subscribe(ref)))['founder_number'] for ref in ('911', '912')]
        self.assertEqual(numbers, [1, 2])
        with self.assertRaisesRegex(Exception, 'founder_full'):
            await self.subscribe('913')
        for i, broken in enumerate(({"slots": "diez", "months": 6}, {"slots": 2.5, "months": 6}, {"slots": 10, "months": 0}, {})):
            await self.founder_slots({**FOUNDER, "slots": 10})
            late = await self.begin_founder(await self.account(), f"92{i}")
            await self.founder_slots(broken)                               # broken between the checkout and its payment
            await self.apply(late, ref=f"92{i}")
            row = await self.founder(late)
            self.assertIsNone(row['founder_number'])
            self.assertEqual((await self.rows("SELECT plan FROM profiles WHERE id=%s", row['user_id']))[0]['plan'], 'pro')

    async def test_a_fully_refunded_subscription_frees_its_founder_slot(self):
        await self.founder_slots({**FOUNDER, "slots": 1})
        first = await self.subscribe('931')
        self.assertEqual((await self.founder(first))['founder_number'], 1)
        # One of two payments refunded: the subscription did start.
        await self.apply(first, ref='932', start="now()-interval '30 days'", end="now()")
        await self.apply(first, ref='932', status='refunded')
        self.assertEqual((await self.founder(first))['founder_number'], 1)
        with self.assertRaisesRegex(Exception, 'founder_full'):
            await self.subscribe('933')
        # Every payment refunded: it never started, and the next founder checkout takes the slot.
        await self.apply(first, ref='931', status='charged_back')
        row = await self.founder(first)
        self.assertEqual((row['founder_number'], row['founder_price_until']), (None, None))
        self.assertEqual(len(await self.rows("SELECT 1 FROM events WHERE name='agency_founder_released' AND user_id=%s", row['user_id'])), 1)
        self.assertEqual((await self.founder(await self.subscribe('934')))['founder_number'], 1)
        # A refund that arrives before its approval never makes a founder.
        await self.founder_slots({**FOUNDER, "slots": 5})
        self.assertIsNone((await self.founder(await self.subscribe('935', status='refunded')))['founder_number'])

    # -- 2.4: extending Particular (docs/PLANES_2026-10.md) -----------------

    async def pass_period(self, checkout, start, end):
        """Move a paid pass in time: its period and the profile's expiry."""
        [t] = await self.rows(f"SELECT {start} AS start, {end} AS end")
        await self.rows("UPDATE commercial_payments SET period_start = %s, period_end = %s WHERE checkout_id = %s",
                        t['start'], t['end'], checkout['id'])
        await self.rows("UPDATE profiles SET plan_expires_at = %s WHERE id = %s", t['end'], self.user)

    async def expiry(self):
        return (await self.rows("SELECT plan::text AS plan, plan_expires_at FROM profiles WHERE id=%s", self.user))[0]

    async def paused_search(self, name, paused_hours_ago):
        """A search the expiry paused, with its search_paused_by_plan event. Its
        model is its name: identical active searches are refused (20261101120000)."""
        async with db.connection() as cx:
            await cx.execute("SET LOCAL session_replication_role = replica")
            [row] = await (await cx.execute(
                "INSERT INTO search_profiles (user_id, name, filters, enabled) VALUES (%s, %s, %s, false) RETURNING id",
                (self.user, name, Jsonb({"make": "Pgtap", "model": name})))).fetchall()
            await cx.execute("INSERT INTO events (user_id, name, props, created_at) VALUES (%s, 'search_paused_by_plan', %s, now() - make_interval(hours => %s))",
                             (self.user, Jsonb({"search_profile_id": row['id']}), paused_hours_ago))
        return row['id']

    async def test_a_pass_extended_before_it_ends_adds_30_days_to_its_end(self):
        """Acceptance: a pass ending on 20/11 extended on 15/11 ends on 20/12."""
        first = await self.checkout()
        await self.apply(first, ref='301')
        await self.pass_period(first, "now() - interval '25 days'", "now() + interval '5 days'")
        before = (await self.expiry())['plan_expires_at']
        second = await self.checkout()
        await self.apply(second, ref='302')
        [extension] = await self.rows("SELECT period_start, period_end FROM commercial_payments WHERE reference='302'")
        self.assertEqual((extension['period_start'], (extension['period_end'] - before).days), (before, 30))
        self.assertEqual(await self.expiry(), {'plan': 'pass', 'plan_expires_at': extension['period_end']})
        [event] = await self.rows("SELECT props FROM events WHERE name='pass_extended' AND user_id=%s", self.user)
        self.assertTrue(event['props']['before_expiry'])
        self.assertEqual(await self.apply(second, ref='302'), (await self.rows("SELECT id FROM commercial_payments WHERE reference='302'"))[0]['id'])
        self.assertEqual(len(await self.rows("SELECT 1 FROM events WHERE name='pass_extended' AND user_id=%s", self.user)), 1)

    async def test_a_pass_bought_after_it_ended_runs_from_the_approval_and_brings_back_three_searches(self):
        """Acceptance: a pass that ended on 1/11 and is renewed on 10/11 ends on 10/12, with its searches."""
        first = await self.checkout()
        await self.apply(first, ref='311')
        await self.pass_period(first, "now() - interval '39 days'", "now() - interval '9 days'")
        oldest = await self.paused_search('Gol', 300)
        newer = [await self.paused_search(name, hours) for name, hours in (('Cruze', 220), ('Focus', 218), ('Corolla', 216))]
        renewal = await self.checkout()
        await self.apply(renewal, ref='312')
        [period] = await self.rows("SELECT paid_at, period_start, period_end FROM commercial_payments WHERE reference='312'")
        self.assertEqual((period['period_start'], (period['period_end'] - period['paid_at']).days), (period['paid_at'], 30))
        self.assertEqual((await self.access())['state'], 'paid')
        enabled = {r['id'] for r in await self.rows("SELECT id FROM search_profiles WHERE user_id=%s AND enabled", self.user)}
        self.assertEqual(enabled, set(newer))
        self.assertNotIn(oldest, enabled)
        [event] = await self.rows("SELECT props FROM events WHERE name='pass_extended' AND user_id=%s", self.user)
        self.assertFalse(event['props']['before_expiry'])
        self.assertEqual(len(await self.rows("SELECT 1 FROM events WHERE name='searches_reactivated' AND user_id=%s", self.user)), 1)

    async def test_a_trial_that_buys_particular_gets_its_search_back_without_a_pass_extended(self):
        search = await self.paused_search('Fiesta', 5)
        await self.rows("UPDATE profiles SET free_trial_started_at = now() - interval '80 hours' WHERE id=%s", self.user)
        await self.apply(await self.checkout(), ref='321')
        self.assertTrue((await self.rows("SELECT enabled FROM search_profiles WHERE id=%s", search))[0]['enabled'])
        self.assertEqual(await self.rows("SELECT 1 FROM events WHERE name='pass_extended' AND user_id=%s", self.user), [])

    async def test_agencia_and_a_pass_still_block_each_other(self):
        await self.apply(await self.checkout('pro_monthly'), ref='331', end="now()+interval '1 month'")
        # A cancelled subscription keeps its paid month: still no pass on top.
        await self.rows("UPDATE billing_checkouts SET status='cancelled' WHERE user_id=%s", self.user)
        with self.assertRaisesRegex(Exception, 'paid_plan_already_active'):
            await self.checkout()
        self.user = await self.account()
        await self.apply(await self.checkout(), ref='332')
        with self.assertRaisesRegex(Exception, 'paid_plan_already_active'):
            await self.checkout('pro_monthly')

    async def test_refunding_the_extension_or_the_running_pass(self):
        first = await self.checkout()
        await self.apply(first, ref='341')
        await self.pass_period(first, "now() - interval '25 days'", "now() + interval '5 days'")
        running_end = (await self.expiry())['plan_expires_at']
        second = await self.checkout()
        await self.apply(second, ref='342')
        extension_end = (await self.expiry())['plan_expires_at']
        await self.apply(second, ref='342', status='refunded')
        self.assertEqual(await self.expiry(), {'plan': 'pass', 'plan_expires_at': running_end})
        third = await self.checkout()
        await self.apply(third, ref='343')
        self.assertEqual((await self.expiry())['plan_expires_at'], extension_end)
        # The running pass refunded and its extension kept: access until the extension ends.
        await self.apply(first, ref='341', status='refunded')
        self.assertEqual(await self.expiry(), {'plan': 'pass', 'plan_expires_at': extension_end})
        self.assertEqual((await self.access())['state'], 'paid')

    # -- Pase de 7 días (20261211120000_pass_7.sql) ---------------------------

    async def test_the_7_day_pass_buys_particular_for_7_days(self):
        checkout = await self.checkout('pass_7')
        self.assertEqual((checkout['offer'], checkout['amount']), ('pass_7', 5000))
        with self.assertRaisesRegex(Exception, 'invalid_payment_period'):
            await self.apply(checkout, ref='401')  # 30 days for a 7-day pass
        await self.apply(checkout, ref='401', end="now()+interval '7 days'")
        [period] = await self.rows("SELECT period_start, period_end FROM commercial_payments WHERE reference='401'")
        self.assertEqual((period['period_end'] - period['period_start']).days, 7)
        self.assertEqual((await self.access())['plan'], 'pass')
        self.assertEqual((await self.rows("SELECT status FROM billing_checkouts WHERE id=%s", checkout['id']))[0]['status'], 'paid')

    async def test_the_7_day_pass_and_the_30_day_one_extend_each_other(self):
        first = await self.checkout('pass_7')
        await self.apply(first, ref='411', end="now()+interval '7 days'")
        end_7 = (await self.expiry())['plan_expires_at']
        second = await self.checkout()
        await self.apply(second, ref='412')
        self.assertEqual(((await self.expiry())['plan_expires_at'] - end_7).days, 30)
        third = await self.checkout('pass_7')
        before = (await self.expiry())['plan_expires_at']
        await self.apply(third, ref='413', end="now()+interval '7 days'")
        self.assertEqual(((await self.expiry())['plan_expires_at'] - before).days, 7)
        self.assertEqual(len(await self.rows("SELECT 1 FROM events WHERE name='pass_extended' AND user_id=%s", self.user)), 2)
        # Refunded newest first, the access goes back to the 30-day pass's end.
        await self.apply(third, ref='413', status='refunded')
        self.assertEqual(await self.expiry(), {'plan': 'pass', 'plan_expires_at': before})

    async def test_no_five_days_left_email_for_a_7_day_pass(self):
        await self.apply(await self.checkout('pass_7'), ref='421', end="now()+interval '7 days'")
        await self.rows("UPDATE commercial_payments SET period_start=now()-interval '2 days 1 hour', "
                        "period_end=now()+interval '4 days 23 hours' WHERE reference='421'")
        await self.rows("UPDATE profiles SET plan_expires_at=now()+interval '4 days 23 hours' WHERE id=%s", self.user)
        [due] = await self.rows("SELECT extract(epoch from plan_expires_at)::bigint::text AS k FROM profiles WHERE id=%s", self.user)
        [row] = await self.rows("SELECT pass_expiry_eligible(%s,'pass_expiring',%s) AS v", self.user, due['k'])
        self.assertFalse(row['v'])
        # Its own notice is 2 days before the end (20270211120000_pass_renewal.sql), and only then.
        for left, expected in (("2 days 1 hour", False), ("1 day 23 hours", True), ("1 day 1 hour", True), ("23 hours", False)):
            await self.rows(f"UPDATE commercial_payments SET period_start=now()+interval '{left}'-interval '7 days', "
                            f"period_end=now()+interval '{left}' WHERE reference='421'")
            await self.rows(f"UPDATE profiles SET plan_expires_at=now()+interval '{left}' WHERE id=%s", self.user)
            [key] = await self.rows("SELECT extract(epoch from plan_expires_at)::bigint::text AS k FROM profiles WHERE id=%s", self.user)
            [row] = await self.rows("SELECT pass_expiry_eligible(%s,'pass_expiring',%s) AS v", self.user, key['k'])
            self.assertEqual(row['v'], expected, left)
        await self.rows("UPDATE commercial_payments SET period_start=now()-interval '2 days 1 hour', "
                        "period_end=now()+interval '4 days 23 hours' WHERE reference='421'")
        await self.rows("UPDATE profiles SET plan_expires_at=now()+interval '4 days 23 hours' WHERE id=%s", self.user)
        # A 30-day pass at the same point still gets it.
        await self.rows("UPDATE commercial_payments SET period_start=now()-interval '25 days 1 hour' WHERE reference='421'")
        [row] = await self.rows("SELECT pass_expiry_eligible(%s,'pass_expiring',%s) AS v", self.user, due['k'])
        self.assertTrue(row['v'])

    async def test_the_expiry_screen_counts_what_the_paused_searches_found(self):
        await self.rows("UPDATE profiles SET free_trial_started_at = now() - interval '10 days' WHERE id=%s", self.user)
        self.assertIsNone((await self.rows("SELECT missed_since_expiry() AS v", actor=self.user))[0]['v'])
        first, second = await self.paused_search('Gol', 150), await self.paused_search('Cruze', 150)
        [t] = await self.rows("SELECT now() - interval '40 days' AS old, now() - interval '7 days' AS ended")
        old_end, end = t['old'], t['ended']
        listings = []
        for n in range(4):
            [row] = await self.rows("INSERT INTO listings (source, external_id, url, title, make, model, year, price, currency) "
                                    "VALUES ('mercadolibre', %s, %s, 'Pgtap Gol', 'Pgtap', 'Gol', 2015, 10000, 'USD') RETURNING id",
                                    f"p7-{self.user[:8]}-{n}", f"https://example.test/p7/{self.user}/{n}")
            listings.append(row['id'])
        for profile, listing, level, ended in ((first, listings[0], 'high', end), (first, listings[1], 'match', end),
                                               (second, listings[1], 'match', end), (second, listings[2], 'high', end),
                                               (second, listings[3], 'high', old_end)):
            await self.rows("INSERT INTO expired_search_matches (search_profile_id, listing_id, access_ended_at, level) "
                            "VALUES (%s, %s, %s, %s)", profile, listing, ended, level)
        [row] = await self.rows("SELECT missed_since_expiry() AS v", actor=self.user)
        self.assertEqual((row['v']['found'], row['v']['below']), (3, 2))
        # Another account sees nothing of it, and a running pass hides it.
        self.assertIsNone((await self.rows("SELECT missed_since_expiry() AS v", actor=await self.account()))[0]['v'])
        await self.apply(await self.checkout('pass_7'), ref='431', end="now()+interval '7 days'")
        self.assertIsNone((await self.rows("SELECT missed_since_expiry() AS v", actor=self.user))[0]['v'])
