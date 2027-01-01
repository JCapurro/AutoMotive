"""The plan emails (docs/MAILS_DE_PLAN.md): snapshots, the plans document's
copy and the settings the worker reads from app_config.lifecycle_emails.

The snapshots live in tests/snapshots/notifications/lifecycle_*.txt. After an
intended copy change, regenerate them with UPDATE_SNAPSHOTS=1 pytest and
review the diff.
"""
from __future__ import annotations

import os
import unittest
from html import escape
from datetime import datetime, time, timezone
from pathlib import Path

from intelligence.copy import FORBIDDEN_TERMS
from normalization.normalize import normalize_text
from notifications import templates
from notifications.lifecycle import DEFAULTS, settings
from notifications.links import Links


SNAPSHOTS = Path(__file__).parent / "snapshots" / "notifications"
LINKS = Links("https://automotive.app")
NOW = datetime(2026, 10, 20, 13, 0, tzinfo=timezone.utc)          # 10:00 in Argentina
OFFER = {"version": "ars-launch-2026-10",
         "pass_7": {"amount": 5000, "currency": "ARS", "days": 7},
         "pass_30": {"amount": 15000, "currency": "ARS", "days": 30},
         "pro_monthly": {"amount": 75000, "currency": "ARS", "days": 30}}
LIMITS = {"enforced": True, "free": {"max_profiles": 1}, "pass": {"max_profiles": 3}, "pro": {"max_profiles": 20}}
TOKEN = "3f0c1a52-6c55-4a43-9f39-0d8f3c7c2b11"
# The plans document forbids these in every plan email.
BANNED = ("en tiempo real", "todos los portales", "el mas barato")
# Every kind on, except remarketing and the extra trial: they start off.
ALL_ON = {"trial_no_matches": True, "trial_ended": True, "pass_expiring": True, "pass_expires_today": True,
          "count_after_expiry": True, "search_activated": True,
          "search_abandoned": False, "search_not_started": False, "search_feedback": False,
          "bonus_trial_offer": False, "bonus_trial_ending": False, "bonus_trial_ended": False,
          "trial_complete": False, "sell_reference_ready": False, "winback_seen_car": False, "winback_found": False}


def render(msg: templates.EmailMessage) -> str:
    return "\n".join(["=== email subject ===", msg.subject, "=== email text ===", msg.text,
                      "=== email html ===", msg.html, ""])


REMARKETING = {"reply_to": "juan@automotive.test"}


def email(kind: str, payload: dict, **kw) -> templates.EmailMessage:
    row = {"id": 41, "kind": kind, "payload": payload, "unsubscribe_token": TOKEN}
    return templates.lifecycle_email(row, LINKS, NOW, offer=kw.get("offer", OFFER), limits=kw.get("limits", LIMITS),
                                     remarketing=kw.get("remarketing", REMARKETING), sell_intent=kw.get("sell_intent"))


ABANDONED = {"text": "Toyota hilux 2.5 de 2013 a 2016", "model": "Toyota Hilux",
             "asked_at": "2026-10-24T02:30:00+00:00", "job_id": 7}


MISSED = {"model": "Ford Focus", "found": 9, "below": 2, "stage": 7, "ended_at": "2026-10-10T12:00:00+00:00",
          "car": {"listing_id": 2, "title": "Ford Focus SE 2017", "make": "Ford", "model": "Focus", "trim": "SE",
                  "year": 2017, "price": 15900, "currency": "USD", "km": 68000, "location": "San Isidro",
                  "images": ["https://img.example/focus-1.jpg", "https://img.example/focus-2.jpg"],
                  "below": True, "diff_pct": 18.4, "gone": True, "days_listed": 3}}


# payload.cars of the welcome (public.welcome_cars): the last one has no price and is left out.
WELCOME_CARS = [{"listing_id": 2, "title": "Ford Focus SE 2017", "make": "Ford", "model": "Focus", "trim": "SE",
                 "year": 2017, "price": 15900, "currency": "USD", "km": 68000, "location": "San Isidro",
                 "image": "https://img.example/focus-1.jpg", "level": "high", "diff_pct": 18.4},
                {"listing_id": 3, "title": "Ford Focus Titanium 2016", "make": "Ford", "model": "Focus",
                 "year": 2016, "price": 21500000, "currency": "ARS", "km": 91000, "level": "good"},
                {"listing_id": 4, "title": "Ford Focus S 2015", "level": "match"}]


# payload of winback_seen_car (public.winback_car): Juan's approved mock-up, with a drop.
SEEN_CAR = {"listing_id": 54891, "make": "Volkswagen", "model": "Golf", "trim": "Comfortline", "year": 2018,
            "title": "Volkswagen Golf Comfortline 2018", "km": 98500, "location": "Capital Federal",
            "images": ["https://img.example/golf-1.jpg", "https://img.example/golf-2.jpg"],
            "price": 17800, "currency": "USD", "old_price": 19500}
SEEN_CAR_SAME = {k: v for k, v in SEEN_CAR.items() if k != "old_price"}


BONUS = {"model": "Ford Ka", "found": 652, "new": 41, "below": 5,
         "cars": [{"title": "Ford Ka 1.5 S", "year": 2018, "price": 9800, "currency": "USD", "km": 72000, "below": True},
                  {"title": "Ford Ka SE 2019", "year": 2019, "price": 14500000, "currency": "ARS", "km": 51000}]}


class PlanEmailSnapshotTests(unittest.TestCase):
    maxDiff = None

    def test_snapshots(self):
        for name, msg in {"lifecycle_trial_no_matches": email("trial_no_matches", {"model": "Ford Focus"}),
                          "lifecycle_trial_ended": email("trial_ended",
                                                         {"model": "Ford Focus", "found": 12, "below": 3}),
                          "lifecycle_pass_expiring": email("pass_expiring", {"found": 18, "below": 4, "ended": False}),
                          "lifecycle_pass_expires_today": email("pass_expires_today",
                                                                {"found": 18, "below": 4, "ended": False}),
                          "lifecycle_count_after_expiry": email("count_after_expiry",
                                                                {"model": "Ford Focus", "found": 9, "below": 2,
                                                                 "stage": 7}),
                          "lifecycle_count_after_expiry_missed": email("count_after_expiry", MISSED),
                          "lifecycle_search_activated": email("search_activated",
                                                              {"model": "Ford Focus", "found": 14, "below": 2}),
                          "lifecycle_search_activated_trial_full": email(
                              "search_activated", {"model": "Ford Focus", "found": 50, "below": 2, "hidden": 17,
                                                   "trial_limit": 50, "trial_left": 0}),
                          "lifecycle_search_activated_cars": email(
                              "search_activated", {"model": "Ford Focus", "found": 14, "below": 2, "cars": WELCOME_CARS}),
                          "lifecycle_trial_ended_hidden": email("trial_ended",
                                                                {"model": "Ford Focus", "found": 30, "below": 3,
                                                                 "hidden": 37}),
                          "lifecycle_search_activated_sell_intent": email(
                              "search_activated", {"model": "Ford Focus", "found": 14, "below": 2},
                              sell_intent={"ask": True}),
                          "lifecycle_search_abandoned": email("search_abandoned", ABANDONED),
                          "lifecycle_search_not_started": email("search_not_started", {}),
                          "lifecycle_search_feedback": email("search_feedback",
                                                             {"model": "Toyota Hilux", "after": "search_abandoned"}),
                          "lifecycle_bonus_trial_offer": email("bonus_trial_offer", BONUS),
                          "lifecycle_bonus_trial_ending": email("bonus_trial_ending",
                                                                {"model": "Ford Ka", "found": 12, "below": 2,
                                                                 "ends_at": "2026-11-02T22:00:00+00:00"}),
                          "lifecycle_bonus_trial_ended": email("bonus_trial_ended",
                                                               {"model": "Ford Ka", "found": 12, "below": 1}),
                          "lifecycle_trial_complete": email("trial_complete",
                                                            {"model": "Ford Focus", "total": 50, "shown": 50, "hidden": 23}),
                          "lifecycle_winback_seen_car_drop": email("winback_seen_car", SEEN_CAR),
                          "lifecycle_winback_seen_car": email("winback_seen_car", SEEN_CAR_SAME),
                          "lifecycle_winback_found": email("winback_found", {"model": "Golf"}),
                          "lifecycle_sell_reference_ready": email("sell_reference_ready", {}),
                          "lifecycle_search_activated_trial_notice": email(
                              "search_activated", {"model": "Ford Focus", "found": 40, "below": 2, "hidden": 38,
                                                   "trial_limit": 50, "trial_left": 10, "trial_notice": True}),
                          }.items():
            with self.subTest(name=name):
                text = render(msg)
                path = SNAPSHOTS / f"{name}.txt"
                if os.getenv("UPDATE_SNAPSHOTS") or not path.exists():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(text, encoding="utf-8", newline="\n")
                self.assertEqual(text, path.read_text(encoding="utf-8"))


class SearchActivatedEmailTests(unittest.TestCase):
    """The welcome: 45 minutes after the account's first search."""

    def lines(self, msg: templates.EmailMessage) -> list[str]:
        return msg.text.split("\n—\n")[0].splitlines()

    def test_what_it_found_and_how_to_keep_the_alerts_out_of_spam(self):
        msg = email("search_activated", {"model": "Ford Focus", "found": 14, "below": 2})
        self.assertEqual(msg.subject, "Tu búsqueda de Ford Focus ya está activa")
        self.assertEqual(self.lines(msg), [
            "Tu búsqueda de Ford Focus ya está activa",
            "Ya encontramos 14 autos que coinciden con tu búsqueda de Ford Focus, y 2 están por debajo de "
            "publicaciones comparables.",
            "De los nuevos que coincidan te avisamos por email.",
            "Para que nuestras alertas no terminen en Spam o Promociones, agregá este remitente a tus contactos "
            "o mové este email a Principal.",
            "Ver mis resultados: https://automotive.app/m/41",
        ])

    def test_nothing_found_yet_and_no_model(self):
        msg = email("search_activated", {"found": 0, "below": 0})
        self.assertEqual(msg.subject, "Tu búsqueda ya está activa")
        self.assertEqual(self.lines(msg)[1:3], ["Ya estamos revisando las publicaciones para tu búsqueda. "
                                                "Todavía no apareció ninguno que coincida.",
                                                "De los nuevos que coincidan te avisamos por email."])
        self.assertEqual(email("search_activated", {"model": "Ford Ka", "found": 1})
                         .text.splitlines()[1], "Ya encontramos 1 auto que coincide con tu búsqueda de Ford Ka.")

    def test_a_free_trial_counts_what_it_shows_and_says_what_is_left(self):
        # payload.found is what the trial shows; trial_left what it still admits.
        left = email("search_activated", {"model": "Ford Ka", "found": 20, "hidden": 0,
                                          "trial_limit": 50, "trial_left": 30})
        self.assertEqual(self.lines(left)[1:3], [
            "Ya encontramos 20 autos que coinciden con tu búsqueda de Ford Ka.",
            "Tu prueba muestra hasta 50 resultados y te quedan 30: de los nuevos que coincidan te avisamos por email.",
        ])
        one = email("search_activated", {"found": 49, "trial_limit": 50, "trial_left": 1})
        self.assertIn("y te queda 1: de los nuevos", one.text)
        full = email("search_activated", {"model": "Ford Ka", "found": 50, "hidden": 17,
                                          "trial_limit": 50, "trial_left": 0})
        self.assertEqual(self.lines(full)[1:4], [
            "Ya encontramos 50 autos que coinciden con tu búsqueda de Ford Ka.",
            "Hay 17 más que coinciden y tu prueba no muestra.",
            "Tu prueba ya usó sus 50 resultados, así que no vamos a avisarte de los nuevos. "
            "Con Particular los ves todos y seguimos avisándote.",
        ])
        self.assertNotIn("apenas", full.text)

    def test_matches_the_trial_hides_are_never_none(self):
        # Another search used the quota: this one has matches, all hidden.
        msg = email("search_activated", {"model": "Ford Ka", "found": 0, "hidden": 1,
                                         "trial_limit": 50, "trial_left": 0})
        self.assertEqual(self.lines(msg)[1],
                         "Encontramos 1 auto que coincide con tu búsqueda de Ford Ka, pero tu prueba no lo muestra.")
        self.assertNotIn("Todavía no apareció", msg.text)
        self.assertIn("Encontramos 3 autos que coinciden con tu búsqueda, pero tu prueba no los muestra.",
                      email("search_activated", {"found": 0, "hidden": 3, "trial_limit": 50, "trial_left": 0}).text)


class SellIntentQuestionTests(unittest.TestCase):
    """PAR-05, Prueba B: «¿Tenés que vender tu auto actual para comprar?» in the welcome."""

    def test_the_welcome_asks_with_one_link_per_answer(self):
        msg = email("search_activated", {"model": "Ford Focus", "found": 14}, sell_intent={"ask": True})
        body = msg.text.split("\n—\n")[0]
        self.assertIn("¿Tenés que vender tu auto actual para comprar?\n"
                      "Sí: https://automotive.app/vender-mi-auto?e=41&r=si\n"
                      "No: https://automotive.app/vender-mi-auto?e=41&r=no", body)
        self.assertIn('href="https://automotive.app/vender-mi-auto?e=41&amp;r=si"', msg.html)
        self.assertIn('href="https://automotive.app/vender-mi-auto?e=41&amp;r=no"', msg.html)
        self.assertIn("¿Tenés que vender tu auto actual para comprar?", msg.html)

    def test_off_without_the_row_or_with_ask_off(self):
        for cfg in (None, {}, {"ask": False}, {"ask": "true"}, ["ask"]):
            with self.subTest(cfg=cfg):
                msg = email("search_activated", {"found": 1}, sell_intent=cfg)
                self.assertNotIn("vender-mi-auto", msg.text + msg.html)
                self.assertNotIn("vender tu auto", msg.text + msg.html)

    def test_only_the_welcome_asks(self):
        for kind, payload in (("trial_no_matches", {"model": "Ford Focus"}), ("search_not_started", {}),
                              ("trial_ended", {"found": 2})):
            with self.subTest(kind=kind):
                msg = email(kind, payload, sell_intent={"ask": True})
                self.assertNotIn("vender-mi-auto", msg.text + msg.html)

    def test_untracked_links_never_ask(self):
        row = {"id": 41, "kind": "search_activated", "payload": {}, "unsubscribe_token": TOKEN}
        msg = templates.lifecycle_email(row, Links(""), NOW, sell_intent={"ask": True})
        self.assertNotIn("vender tu auto", msg.text + msg.html)

    def test_sell_intent_stays_signed_while_navigation_is_unsigned(self):
        links = Links("https://automotive.app", "s" * 32)
        row = {"id": 41, "kind": "search_activated", "payload": {}, "unsubscribe_token": TOKEN, "user_id": "u-1"}
        msg = templates.lifecycle_email(row, links, NOW, sell_intent={"ask": True})
        self.assertEqual(links.lifecycle(41, owner="u-1"), "https://automotive.app/m/41")
        signature = links.sell_intent(41, "si", owner="u-1").split("s=")[1]
        self.assertIn(f"/vender-mi-auto?e=41&r=si&s={signature}", msg.text)
        self.assertIn(f"/vender-mi-auto?e=41&r=no&s={signature}", msg.text)

    def test_never_promises_a_price(self):
        msg = email("search_activated", {"model": "Ford Focus", "found": 14}, sell_intent={"ask": True})
        text = normalize_text(f"{msg.subject} {msg.text} {msg.html}")
        for term in BANNED + FORBIDDEN_TERMS + ("cuanto vale", "te pagamos", "ganar"):
            self.assertNotRegex(text, rf"\b{normalize_text(term)}\b", term)


class TrialNoMatchesEmailTests(unittest.TestCase):
    """2.1: 24 h into the trial without a new match."""

    def test_the_plans_document_copy(self):
        msg = email("trial_no_matches", {"model": "Ford Focus"})
        self.assertEqual(msg.subject, "Tu búsqueda de Ford Focus todavía no tuvo coincidencias nuevas")
        self.assertEqual(msg.text.splitlines()[:3], [
            "Tu búsqueda de Ford Focus todavía no tuvo coincidencias nuevas",
            "En las primeras 24 horas no apareció ningún auto nuevo con tus filtros. Si ampliás años, "
            "kilómetros o zona, vas a ver más opciones en lo que queda de la prueba.",
            "Ajustar filtros: https://automotive.app/m/41",
        ])
        self.assertIn(f"Dejar de recibir estos emails: https://automotive.app/baja?t={TOKEN}", msg.text)
        self.assertIn('href="https://automotive.app/m/41"', msg.html)

    def test_without_a_model_it_still_reads_well(self):
        self.assertEqual(email("trial_no_matches", {}).subject, "Tu búsqueda todavía no tuvo coincidencias nuevas")


class TrialEndedEmailTests(unittest.TestCase):
    """2.2: the 72 h trial ended without a purchase."""

    def lines(self, msg: templates.EmailMessage) -> list[str]:
        return msg.text.split("\n—\n")[0].splitlines()

    def test_the_plans_document_copy(self):
        msg = email("trial_ended", {"model": "Ford Focus", "found": 12, "below": 3})
        self.assertEqual(msg.subject, "Terminó tu prueba: encontramos 12 autos para tu búsqueda")
        self.assertEqual(self.lines(msg), [
            "Terminó tu prueba",
            "En 3 días encontramos 12 autos para tu búsqueda de Ford Focus, y 3 estaban por debajo "
            "de publicaciones comparables.",
            "Para seguir recibiendo avisos, Particular sale $15.000 por 30 días, con 3 búsquedas y pago único.",
            "Tu historial y tus favoritos quedan guardados.",
            "Seguir con Particular: https://automotive.app/m/41",
        ])

    def test_the_7_day_pass_first_when_the_button_leads_to_it(self):
        # payload.offer (20270212120000_post_trial_week.sql): both prices, and the button names the lower one.
        msg = email("trial_ended", {"model": "Ford Focus", "found": 12, "below": 3, "offer": "pass_7"})
        self.assertEqual(self.lines(msg)[2:], [
            "Para seguir recibiendo avisos, Particular sale $5.000 por 7 días o $15.000 por 30, pago único.",
            "Tu historial y tus favoritos quedan guardados.",
            "Seguir por $5.000: https://automotive.app/m/41",
        ])
        self.assertIn("Seguir por $5.000: https://automotive.app/m/41",
                      email("bonus_trial_ended", {"model": "Ford Ka", "found": 3, "offer": "pass_7"}).text)
        self.assertIn("Reactivar desde $5.000: https://automotive.app/m/41",
                      email("count_after_expiry", {"found": 3, "below": 0, "offer": "pass_7"}).text)
        self.assertIn("Reactivar desde $5.000: https://automotive.app/m/41",
                      email("count_after_expiry", {**MISSED, "offer": "pass_7"}).text)
        # Without a usable 7-day price, the 30-day copy: never a button that names a price it can't charge.
        no_week = {k: v for k, v in OFFER.items() if k != "pass_7"}
        old = email("trial_ended", {"found": 2, "offer": "pass_7"}, offer=no_week).text
        self.assertIn("Particular sale $15.000 por 30 días, con 3 búsquedas y pago único.", old)
        self.assertIn("Seguir con Particular: https://automotive.app/m/41", old)
        self.assertIn("Reactivar por $15.000: https://automotive.app/m/41",
                      email("count_after_expiry", {"found": 3, "below": 0, "offer": "pass_7"}, offer=no_week).text)

    def test_a_number_that_is_zero_takes_its_sentence_with_it(self):
        none_below = email("trial_ended", {"model": "Ford Focus", "found": 4, "below": 0})
        self.assertIn("En 3 días encontramos 4 autos para tu búsqueda de Ford Focus.", none_below.text)
        self.assertNotIn("por debajo", none_below.text)
        nothing = email("trial_ended", {"model": "Ford Focus", "found": 0, "below": 0})
        self.assertEqual(nothing.subject, "Terminó tu prueba")
        self.assertNotIn("encontramos", nothing.text)
        self.assertEqual(self.lines(nothing)[1], "Para seguir recibiendo avisos, Particular sale $15.000 por 30 días, "
                                                 "con 3 búsquedas y pago único.")

    def test_one_car_in_the_singular(self):
        msg = email("trial_ended", {"model": "Ford Focus", "found": 1, "below": 1})
        self.assertEqual(msg.subject, "Terminó tu prueba: encontramos 1 auto para tu búsqueda")
        self.assertIn("encontramos 1 auto para tu búsqueda de Ford Focus, y 1 estaba por debajo", msg.text)

    def test_price_and_searches_follow_the_configuration_never_a_wrong_price(self):
        offer = {**OFFER, "pass_30": {"amount": 18000, "currency": "ARS", "days": 30}}
        limits = {"pass": {"max_profiles": 4}}
        self.assertIn("Particular sale $18.000 por 30 días, con 4 búsquedas y pago único.",
                      email("trial_ended", {"found": 2}, offer=offer, limits=limits).text)
        for broken in (None, {}, {"pass_30": {"price_usd": 12}}, {"pass_30": {"amount": 15000, "currency": "USD", "days": 30}}):
            with self.subTest(offer=broken):
                text = email("trial_ended", {"found": 2}, offer=broken).text
                self.assertIn("Para seguir recibiendo avisos, elegí Particular.", text)
                self.assertNotIn("$", text)

    def test_without_a_model(self):
        self.assertIn("En 3 días encontramos 2 autos para tu búsqueda.", email("trial_ended", {"found": 2}).text)

    def test_trial_end_tells_what_the_trial_hid(self):
        msg = email("trial_ended", {"model": "Gol", "found": 30, "below": 0, "hidden": 37})
        self.assertIn("En 3 días encontramos 30 autos para tu búsqueda de Gol.\n"
                      "Hay 37 más que coincidían y tu prueba no mostraba: podés verlas con Particular.", msg.text)
        self.assertIn("Hay 1 más que coincidía y tu prueba no mostraba: podés verla con Particular.",
                      email("trial_ended", {"found": 3, "hidden": 1}).text)
        self.assertEqual(msg.subject, "Terminó tu prueba: encontramos 30 autos para tu búsqueda")
        only = email("trial_ended", {"model": "Gol", "found": 0, "hidden": 1})
        self.assertIn("En 3 días encontramos 1 auto para tu búsqueda de Gol que tu prueba no mostraba: "
                      "podés verlo con Particular.", only.text)
        self.assertEqual(only.subject, "Terminó tu prueba")
        self.assertIn("podés verlos con Particular.", email("trial_ended", {"found": 0, "hidden": 4}).text)


class PassExpiryEmailTests(unittest.TestCase):
    """2.3: before Particular ends."""

    def lines(self, msg: templates.EmailMessage) -> list[str]:
        return msg.text.split("\n—\n")[0].splitlines()

    def test_five_days_before(self):
        msg = email("pass_expiring", {"found": 18, "below": 4, "ended": False})
        self.assertEqual(msg.subject, "Te quedan 5 días de Ese Auto")
        self.assertEqual(self.lines(msg), [
            "Te quedan 5 días de Ese Auto",
            "Desde que activaste Particular encontramos 18 autos, 4 por debajo de comparables.",
            "Si todavía no lo encontraste, extendé 30 días más: se suman a tu vencimiento.",
            "Extender 30 días: https://automotive.app/m/41",
        ])

    def test_the_last_day_adds_what_happens_tomorrow(self):
        msg = email("pass_expires_today", {"found": 18, "below": 0, "ended": False})
        self.assertEqual(msg.subject, "Hoy vence tu acceso a Ese Auto")
        self.assertEqual(self.lines(msg)[1:4], [
            "Desde que activaste Particular encontramos 18 autos.",
            "Si todavía no lo encontraste, extendé 30 días más: se suman a tu vencimiento.",
            "Desde mañana dejamos de buscar y de avisarte. Tu historial y tus favoritos quedan guardados.",
        ])

    def test_a_7_day_pass_two_days_before_offers_the_same_pass_first(self):
        msg = email("pass_expiring", {"found": 6, "below": 1, "ended": False, "offer": "pass_7", "days_left": 2})
        self.assertEqual(msg.subject, "Te quedan 2 días de Ese Auto")
        self.assertEqual(self.lines(msg), [
            "Te quedan 2 días de Ese Auto",
            "Desde que activaste Particular encontramos 6 autos, 1 por debajo de comparables.",
            "Si todavía no lo encontraste, extendé 7 días más por $5.000, o 30 por $15.000: se suman a tu vencimiento.",
            "Extender 7 días: https://automotive.app/m/41",
        ])

    def test_a_7_day_pass_on_its_last_day_and_once_it_ended(self):
        msg = email("pass_expires_today", {"found": 6, "below": 0, "ended": False, "offer": "pass_7"})
        self.assertEqual(msg.subject, "Hoy vence tu acceso a Ese Auto")
        self.assertEqual(self.lines(msg)[2:], [
            "Si todavía no lo encontraste, extendé 7 días más por $5.000, o 30 por $15.000: se suman a tu vencimiento.",
            "Desde mañana dejamos de buscar y de avisarte. Tu historial y tus favoritos quedan guardados.",
            "Extender 7 días: https://automotive.app/m/41",
        ])
        ended = email("pass_expires_today", {"found": 0, "below": 0, "ended": True, "offer": "pass_7"})
        self.assertEqual(self.lines(ended)[1], "Si todavía no lo encontraste, extendé 7 días más por $5.000, o 30 por $15.000.")

    def test_the_30_day_pass_and_an_unusable_offer_keep_the_30_day_text(self):
        month = email("pass_expiring", {"found": 18, "below": 4, "ended": False, "offer": "pass_30", "days_left": 5})
        self.assertEqual(month.text, email("pass_expiring", {"found": 18, "below": 4, "ended": False}).text)
        self.assertEqual(month.subject, "Te quedan 5 días de Ese Auto")
        # Never a wrong price: without both passes readable, no price at all.
        for offer in (None, {"pass_30": OFFER["pass_30"]}, {**OFFER, "pass_7": {"amount": 0, "currency": "ARS", "days": 7}}):
            msg = email("pass_expiring", {"found": 6, "below": 0, "ended": False, "offer": "pass_7", "days_left": 2}, offer=offer)
            self.assertEqual(msg.subject, "Te quedan 2 días de Ese Auto")
            self.assertIn("extendé 30 días más: se suman a tu vencimiento.", msg.text)
            self.assertIn("Extender 30 días: ", msg.text)
            self.assertNotIn("$", msg.text.split("\n—\n")[0])
        # A days_left that isn't a count of days falls back to the fixed subject.
        for days in (True, "2", 1, 0, None):
            self.assertEqual(email("pass_expiring", {"found": 1, "days_left": days}).subject, "Te quedan 5 días de Ese Auto")

    def test_nothing_found_and_a_pass_that_already_ended_that_morning(self):
        msg = email("pass_expires_today", {"found": 0, "below": 0, "ended": True})
        self.assertEqual(self.lines(msg)[1:3], ["Si todavía no lo encontraste, extendé 30 días más.",
                                                 "Tu historial y tus favoritos quedan guardados."])
        self.assertNotIn("encontramos", msg.text)
        self.assertNotIn("Desde mañana", msg.text)


class CountAfterExpiryEmailTests(unittest.TestCase):
    """2.5 without a car to show: the count of what appeared since access ended."""

    def lines(self, msg: templates.EmailMessage) -> list[str]:
        return msg.text.split("\n—\n")[0].splitlines()

    def test_the_plans_document_copy(self):
        msg = email("count_after_expiry", {"model": "Ford Focus", "found": 9, "below": 2, "stage": 14})
        self.assertEqual(msg.subject, "Aparecieron 9 autos nuevos para tu búsqueda de Ford Focus")
        self.assertEqual(self.lines(msg), [
            "Aparecieron 9 autos nuevos para tu búsqueda de Ford Focus",
            "Desde que venció tu acceso aparecieron 9 autos nuevos que coinciden con tu búsqueda, "
            "y 2 están por debajo de comparables.",
            "Reactivá para verlos.",
            "Reactivar por $15.000: https://automotive.app/m/41",
        ])

    def test_one_car_none_below_and_no_model(self):
        msg = email("count_after_expiry", {"found": 1, "below": 0})
        self.assertEqual(msg.subject, "Apareció 1 auto nuevo para tu búsqueda")
        self.assertEqual(self.lines(msg)[1:3], [
            "Desde que venció tu acceso apareció 1 auto nuevo que coincide con tu búsqueda.",
            "Reactivá para verlo.",
        ])
        self.assertNotIn("comparables", msg.text)

    def test_without_a_usable_price_the_button_names_none(self):
        msg = email("count_after_expiry", {"model": "Ford Focus", "found": 3, "below": 3},
                    offer={"pass_30": {"amount": "gratis", "currency": "ARS", "days": 30}})
        self.assertIn("Reactivar: https://automotive.app/m/41", msg.text)
        self.assertNotIn("$", msg.text)
        self.assertIn("y 3 están por debajo de comparables", msg.text)

    def test_never_an_email_about_zero_cars(self):
        for payload in ({"model": "Ford Focus", "found": 0, "below": 0}, {}):
            with self.assertRaises(ValueError):
                email("count_after_expiry", payload)


class MissedCarEmailTests(unittest.TestCase):
    """2.5 with payload.car: the opportunity the paused search missed."""

    def lines(self, msg: templates.EmailMessage) -> list[str]:
        return msg.text.split("\n—\n")[0].splitlines()

    def missed(self, **car) -> templates.EmailMessage:
        return email("count_after_expiry", {**MISSED, "car": {**MISSED["car"], **car}})

    def test_a_gone_car_with_photo_price_and_how_long_it_lasted(self):
        msg = email("count_after_expiry", MISSED)
        self.assertEqual(msg.subject, "Te perdiste este Ford Focus SE 2017, 18% debajo de comparables")
        self.assertEqual(self.lines(msg), [
            "La oportunidad que te perdiste",
            "Ford Focus SE 2017",
            "USD 15.900",
            "18% debajo de publicaciones comparables.",
            "68.000 km · San Isidro",
            "Estuvo publicado 3 días y ya no está.",
            "Con tu búsqueda activa, te hubiéramos avisado.",
            "Y no fue el único: desde que venció tu acceso aparecieron 9 autos nuevos para tu búsqueda, "
            "2 por debajo de comparables.",
            "Reactivar por $15.000: https://automotive.app/m/41",
        ])
        self.assertIn('src="https://img.example/focus-1.jpg"', msg.html)
        self.assertIn("background:#ffe14d;font-weight:bold", msg.html)     # the % line, highlighted

    def test_a_car_still_published_is_not_called_lost(self):
        msg = self.missed(gone=False, days_listed=None)
        self.assertEqual(msg.subject, "Apareció este Ford Focus SE 2017 y tu búsqueda estaba pausada, "
                                      "18% debajo de comparables")
        self.assertIn("Esto apareció mientras tu búsqueda estaba pausada", msg.text)
        self.assertIn("Todavía está publicado: reactivá tu búsqueda para verlo.", msg.text)
        self.assertNotIn("perdiste", msg.text)
        self.assertNotIn("ya no está", msg.text)

    def test_zero_or_missing_numbers_leave_their_sentence_out(self):
        msg = email("count_after_expiry", {"found": 1, "below": 0, "car": {
            "title": "Ford Focus SE 2017", "price": 15900, "currency": "USD", "gone": True, "diff_pct": 0.3}})
        self.assertEqual(msg.subject, "Te perdiste este Ford Focus SE 2017")
        self.assertEqual(self.lines(msg)[3:], [
            "Ya no está publicado.",
            "Con tu búsqueda activa, te hubiéramos avisado.",
            "Reactivar por $15.000: https://automotive.app/m/41",
        ])
        self.assertNotIn("comparables", msg.text)
        self.assertIn("Foto no disponible", msg.html)

    def test_below_without_a_percentage(self):
        msg = self.missed(diff_pct=None)
        self.assertIn("Por debajo de publicaciones comparables.", msg.text)
        self.assertEqual(msg.subject, "Te perdiste este Ford Focus SE 2017")

    def test_without_a_showable_car_it_is_the_count(self):
        for car in (None, "x", {"title": "Ford Focus", "price": None}, {"price": 100}):
            with self.subTest(car=car):
                msg = email("count_after_expiry", {"model": "Ford Focus", "found": 9, "below": 2, "car": car})
                self.assertEqual(msg.subject, "Aparecieron 9 autos nuevos para tu búsqueda de Ford Focus")


class TrialCompleteEmailTests(unittest.TestCase):
    """Prueba de 50 publicaciones (docs/PRUEBA_COMPLETA.md): the quota is used."""

    def lines(self, msg: templates.EmailMessage) -> list[str]:
        return msg.text.split("\n—\n")[0].splitlines()

    def test_the_plans_document_copy(self):
        msg = email("trial_complete", {"model": "Ford Focus", "total": 50, "shown": 50, "hidden": 23})
        self.assertEqual(msg.subject, "Ya recibiste las 50 publicaciones de tu prueba")
        self.assertEqual(self.lines(msg), [
            "Ya recibiste las 50 publicaciones de tu prueba",
            "Hay 23 más que coinciden con tu búsqueda de Ford Focus.",
            "Para seguir recibiendo, Particular sale $5.000 por 7 días o $15.000 por 30, pago único.",
            "Seguir recibiendo: https://automotive.app/m/41"])
        self.assertIn("TU PRUEBA GRATIS", msg.html)
        self.assertIn(templates.LIFECYCLE_FOOTER["trial_ended"], msg.text)
        self.assertEqual(templates.LIFECYCLE_FOOTER["trial_complete"], templates.LIFECYCLE_FOOTER["trial_ended"])

    def test_nothing_hidden_no_model_and_one_hidden(self):
        lines = self.lines(email("trial_complete", {"total": 50, "shown": 50, "hidden": 0}))
        self.assertEqual(lines[1], "Para seguir recibiendo, Particular sale $5.000 por 7 días o $15.000 por 30, pago único.")
        self.assertFalse(any(line.startswith("Hay ") for line in lines))
        self.assertIn("Hay 1 más que coincide con tu búsqueda.", self.lines(email("trial_complete", {"total": 50, "hidden": 1})))

    def test_the_offer_reads_both_passes_from_the_config(self):
        payload = {"model": "Ford Ka", "total": 50, "hidden": 0}
        offer = {**OFFER, "pass_7": {"amount": 6500, "currency": "ARS", "days": 7},
                 "pass_30": {"amount": 18000, "currency": "ARS", "days": 30}}
        self.assertIn("Para seguir recibiendo, Particular sale $6.500 por 7 días o $18.000 por 30, pago único.",
                      self.lines(email("trial_complete", payload, offer=offer)))
        # Without a usable 7-day pass, the trial_ended line.
        today = "Para seguir recibiendo avisos, Particular sale $15.000 por 30 días, con 3 búsquedas y pago único."
        for week in (None, {"amount": 5000, "currency": "USD", "days": 7}, {"amount": 5000, "currency": "ARS", "days": 0},
                     {"amount": "x", "currency": "ARS", "days": 7}):
            offer = {k: v for k, v in OFFER.items() if k != "pass_7"}
            if week is not None:
                offer["pass_7"] = week
            self.assertIn(today, self.lines(email("trial_complete", payload, offer=offer)))
        # Only trial_complete names both passes.
        ended = email("trial_ended", MISSED)
        self.assertIn(today, ended.text)
        self.assertNotIn("por 7 días o", ended.text)

    def test_never_without_its_total(self):
        for payload in ({"model": "Ford Ka", "hidden": 4}, {"model": "Ford Ka", "total": 0, "hidden": 4},
                        {"model": "Ford Ka", "new": 5, "hidden": 4}):
            with self.assertRaises(ValueError):
                email("trial_complete", payload)

    def test_the_welcome_in_notice_mode_counts_everything_that_matches(self):
        welcome = lambda **kw: self.lines(email("search_activated", {"model": "Ford Ka", "trial_limit": 50, "trial_notice": True, **kw}))
        left = welcome(found=40, below=2, hidden=38, trial_left=10)
        self.assertEqual(left[1], "Ya encontramos 78 autos que coinciden con tu búsqueda de Ford Ka, y 2 están por debajo de publicaciones comparables.")
        self.assertEqual(left[2], "Tu prueba incluye 50 publicaciones: de las nuevas que coincidan te avisamos por email.")
        self.assertFalse(any("tu prueba no muestra" in line or "no los muestra" in line for line in left))
        self.assertEqual(welcome(found=0, hidden=3, trial_left=50)[1], "Ya encontramos 3 autos que coinciden con tu búsqueda de Ford Ka.")
        self.assertEqual(welcome(found=0, hidden=1, trial_left=50)[1], "Ya encontramos 1 auto que coincide con tu búsqueda de Ford Ka.")
        self.assertEqual(welcome(found=0, hidden=0, trial_left=50)[1],
                         "Ya estamos revisando las publicaciones para tu búsqueda de Ford Ka. Todavía no apareció ninguno que coincida.")
        self.assertIn("Ya recibiste las 50 publicaciones de tu prueba. Con Particular las ves todas y seguimos avisándote.",
                      welcome(found=50, hidden=4, trial_left=0))
        # Without trial_notice (or with it but no trial_limit): as on main.
        legacy = self.lines(email("search_activated", {"model": "Ford Ka", "found": 40, "hidden": 38, "trial_limit": 50, "trial_left": 10}))
        self.assertIn("Hay 38 más que coinciden y tu prueba no muestra.", legacy)
        self.assertIn("Tu prueba muestra hasta 50 resultados y te quedan 10: de los nuevos que coincidan te avisamos por email.", legacy)
        self.assertIn("De los nuevos que coincidan te avisamos por email.",
                      self.lines(email("search_activated", {"model": "Ford Ka", "found": 4, "trial_notice": True})))
        self.assertIn("Tu prueba muestra hasta 50 resultados y te quedan 10: de los nuevos que coincidan te avisamos por email.",
                      self.lines(email("search_activated", {"found": 40, "trial_limit": 50, "trial_left": 10, "trial_notice": "true"})))


class PlanEmailCopyTests(unittest.TestCase):
    def test_no_banned_or_forbidden_words(self):
        for msg in (email("trial_no_matches", {"model": "Ford Focus"}),
                    email("trial_ended", {"model": "Ford Focus", "found": 12, "below": 3}),
                    email("pass_expiring", {"found": 18, "below": 4}),
                    email("pass_expires_today", {"found": 18, "below": 4}),
                    email("count_after_expiry", {"model": "Ford Focus", "found": 9, "below": 2}),
                    email("count_after_expiry", MISSED),
                    email("count_after_expiry", {**MISSED, "car": {**MISSED["car"], "gone": False}}),
                    email("search_activated", {"model": "Ford Focus", "found": 14, "below": 2}),
                    email("search_activated", {"found": 40, "hidden": 9, "trial_limit": 50, "trial_left": 0, "trial_notice": True}),
                    email("search_activated", {"found": 40, "hidden": 9, "trial_limit": 50, "trial_left": 4, "trial_notice": True}),
                    email("trial_complete", {"model": "Ford Focus", "total": 50, "shown": 50, "hidden": 23}),
                    email("trial_complete", {"total": 50, "shown": 50, "hidden": 0})):
            text = normalize_text(f"{msg.subject} {msg.text} {msg.html}")
            for term in BANNED + FORBIDDEN_TERMS:
                self.assertNotRegex(text, rf"\b{normalize_text(term)}\b", term)

    def test_unknown_kinds_are_refused(self):
        with self.assertRaises(ValueError):
            email("pass_renewed", {})


class SettingsTests(unittest.TestCase):
    def test_defaults(self):
        cfg = settings({})
        self.assertEqual((cfg["enabled"], cfg["send_from"], cfg["send_until"], cfg["window_hours"], cfg["max_per_day"]),
                         (True, time(9), time(21), 48.0, 30))
        self.assertEqual(cfg["kinds"], ALL_ON)
        self.assertEqual(settings(None), cfg)
        self.assertEqual(DEFAULTS["kinds"], ALL_ON)

    def test_bad_values_fall_back(self):
        cfg = settings({"enabled": "quizás", "send_from": "22:00", "send_until": "08:00", "window_hours": "x",
                        "max_per_day": -1, "kinds": "todos"})
        self.assertEqual((cfg["enabled"], cfg["send_from"], cfg["send_until"], cfg["window_hours"], cfg["max_per_day"]),
                         (True, time(9), time(21), 48.0, 30))
        self.assertEqual(cfg["kinds"], ALL_ON)

    def test_each_kind_can_be_turned_off(self):
        cfg = settings({"kinds": {"trial_no_matches": False, "pass_expiring": "false", "count_after_expiry": " FALSE",
                                  "pass_renewed": True}})
        self.assertEqual(cfg["kinds"], {**ALL_ON, "trial_no_matches": False, "pass_expiring": False,
                                        "count_after_expiry": False})

    def test_trial_complete_is_off_until_turned_on_and_goes_right_after_the_welcome(self):
        from notifications.lifecycle import KINDS
        self.assertFalse(settings({})["kinds"]["trial_complete"])
        self.assertFalse(settings({"kinds": {"trial_complete": "sí"}})["kinds"]["trial_complete"])
        self.assertTrue(settings({"kinds": {"trial_complete": True}})["kinds"]["trial_complete"])
        self.assertEqual(KINDS.index("trial_complete"), KINDS.index("search_activated") + 1)

    def test_the_window_outlasts_the_night(self):
        self.assertEqual(settings({"window_hours": 6})["window_hours"], 48.0)
        self.assertEqual(settings({"window_hours": 13})["window_hours"], 13.0)


if __name__ == "__main__":
    unittest.main()


class RemarketingEmailTests(unittest.TestCase):
    """Accounts without a search (docs/MAILS_DE_PLAN.md, «Remarketing»)."""

    def test_the_brand_template_with_one_line_and_one_button(self):
        msg = email("search_abandoned", ABANDONED)
        self.assertEqual(msg.subject, "Tu búsqueda de Toyota Hilux está lista")
        self.assertEqual(msg.text.split("\n—\n")[0].splitlines(),
                         ["Tu búsqueda de Toyota Hilux está lista", templates.ABANDONED_BODY,
                          "Activar mi búsqueda: https://automotive.app/m/41"])
        self.assertIn("cid:", msg.html)
        self.assertIn("Menos buscar. Más encontrar.", msg.html)
        self.assertIn('/o/41?k=m"', msg.html)
        self.assertNotIn("/f/41", msg.text)

    def test_brand_sender_and_reply_to_from_the_config(self):
        msg = email("search_not_started", {})
        self.assertEqual((msg.from_name, msg.reply_to, msg.logo), (None, "juan@automotive.test", True))
        self.assertIsNone(email("search_not_started", {}, remarketing={"reply_to": "no es un email"}).reply_to)

    def test_the_follow_up_links_to_the_feedback_page(self):
        msg = email("search_feedback", {"model": "Toyota Hilux", "after": "search_abandoned"})
        self.assertEqual(msg.subject, "Tu Toyota Hilux te está esperando")
        self.assertIn("Activar mi búsqueda: https://automotive.app/m/41", msg.text)
        self.assertIn("¿Algo te frenó? Contanos: https://automotive.app/f/41", msg.text)
        self.assertIn('href="https://automotive.app/f/41"', msg.html)
        msg = email("search_feedback", {"after": "search_not_started"})
        self.assertEqual(msg.subject, "Tu próximo auto te está esperando")
        self.assertIn("Empezar mi búsqueda:", msg.text)

    def test_only_feedback_is_signed_in_the_follow_up_email(self):
        links = Links("https://automotive.app", "s" * 32)
        row = {"id": 41, "kind": "search_feedback", "payload": {}, "unsubscribe_token": TOKEN, "user_id": "u-1"}
        msg = templates.lifecycle_email(row, links, NOW)
        button = links.lifecycle(41, owner="u-1")
        self.assertEqual(button, "https://automotive.app/m/41")
        self.assertIn(button, msg.text)
        self.assertIn(f'href="{button}"', msg.html)
        feedback = links.feedback(41, owner="u-1")
        self.assertIn("?s=", feedback)
        self.assertIn(feedback, msg.text)
        self.assertIn(f'href="{feedback}"', msg.html)

    def test_no_banned_or_forbidden_words(self):
        for kind, payload in (("search_abandoned", ABANDONED), ("search_not_started", {}),
                              ("search_feedback", {"model": "Toyota Hilux", "after": "search_abandoned"})):
            msg = email(kind, payload)
            text = normalize_text(f"{msg.subject} {msg.text} {msg.html}")
            for term in BANNED + FORBIDDEN_TERMS:
                self.assertNotRegex(text, rf"\b{normalize_text(term)}\b", term)


class BonusTrialEmailTests(unittest.TestCase):
    """The extra 7-day trial (docs/MAILS_DE_PLAN.md, «Prueba extra de 7 días»)."""

    def lines(self, msg: templates.EmailMessage) -> list[str]:
        return msg.text.split("\n—\n")[0].splitlines()

    def test_the_offer_says_what_appeared_in_one_line(self):
        msg = email("bonus_trial_offer", BONUS)
        self.assertEqual(msg.subject, "Te damos 7 días más para tu búsqueda de Ford Ka")
        self.assertEqual(self.lines(msg), ["Te damos 7 días más para tu búsqueda de Ford Ka",
                                           "Desde que pausamos tu búsqueda aparecieron 41 autos nuevos. "
                                           "Reactivala gratis 7 días, sin tarjeta.",
                                           "Activar mis 7 días: https://automotive.app/m/41"])
        self.assertNotIn("Ford Ka 1.5 S", msg.html)

    def test_nothing_new_falls_back_to_what_the_trial_found(self):
        lines = self.lines(email("bonus_trial_offer", {"found": 1, "new": 0}))
        self.assertEqual(lines[1], "En tu prueba encontramos 1 auto. Reactivala gratis 7 días, sin tarjeta.")

    def test_ending_names_the_day(self):
        lines = self.lines(email("bonus_trial_ending", {"found": 3, "ends_at": "2026-11-02T02:00:00+00:00"}))
        self.assertEqual(lines[:3], ["Te quedan 2 días gratis", "Ya encontramos 3 autos. El 1/11 tu búsqueda se pausa.",
                                     "Ver mis resultados: https://automotive.app/m/41"])
        self.assertTrue(email("bonus_trial_ending", {"found": 0}).html)

    def test_ended_without_results(self):
        msg = email("bonus_trial_ended", {"found": 0}, offer=None)
        self.assertEqual(msg.subject, "Terminaron tus 7 días")
        self.assertIn(templates.BONUS_ENDED_NONE, msg.text)

    def test_no_banned_or_forbidden_words(self):
        for kind, payload in (("bonus_trial_offer", BONUS), ("bonus_trial_ending", {"found": 3, "below": 1}),
                              ("bonus_trial_ended", {"found": 3, "below": 1})):
            msg = email(kind, payload)
            text = normalize_text(f"{msg.subject} {msg.text} {msg.html}")
            for term in BANNED + FORBIDDEN_TERMS:
                self.assertNotRegex(text, rf"\b{normalize_text(term)}\b", term)


class SellReferenceEmailTests(unittest.TestCase):
    """TPA-14: the notice promised to whoever has to sell a car (docs/BACKLOG_TUPROXIMOAUTO_2026-12.md)."""

    def test_says_it_is_ready_and_leads_to_the_page(self):
        msg = email("sell_reference_ready", {})
        self.assertEqual(msg.subject, "Ya podés ver a cuánto publicar tu auto")
        body = msg.text.split("\n—\n")
        self.assertEqual(body[0].splitlines(), [msg.subject, *templates.SELL_REFERENCE_LINES,
                                                "Ver cuánto piden: https://automotive.app/m/41"])
        self.assertIn(templates.LIFECYCLE_FOOTER["sell_reference_ready"], body[1])
        self.assertIn("Dejar de recibir estos emails: https://automotive.app/baja?t=", body[1])
        self.assertIn("VENDER TU AUTO", msg.html)
        self.assertIn('href="https://automotive.app/m/41"', msg.html)
        # It is the answer to the question, not the question again.
        self.assertNotIn(templates.SELL_INTENT_QUESTION, email("sell_reference_ready", {}, sell_intent={"ask": True}).text)

    def test_published_prices_never_an_appraisal(self):
        msg = email("sell_reference_ready", {})
        self.assertIn("Son precios publicados, no de venta cerrada.", msg.text)
        text = normalize_text(f"{msg.subject} {msg.text} {msg.html}")
        for term in (*BANNED, *FORBIDDEN_TERMS, "cuanto vale", "garantiz", "te pagamos"):
            self.assertNotRegex(text, rf"\b{normalize_text(term)}\b", term)

    def test_off_by_default(self):
        self.assertFalse(settings({})["kinds"]["sell_reference_ready"])


class WinbackEmailTests(unittest.TestCase):
    """Reactivación, campaigns 1 and 5 (docs/MAILS_DE_PLAN.md): the texts Juan approved on 26/12/2026."""

    def lines(self, msg: templates.EmailMessage) -> list[str]:
        return msg.text.split("\n—\n")[0].splitlines()

    def test_a_drop_says_how_much_since_they_looked(self):
        msg = email("winback_seen_car", SEEN_CAR)
        self.assertEqual(msg.subject, "Bajó de precio el Golf Comfortline 2018 que miraste")
        self.assertEqual(self.lines(msg), ["Bajó de precio el Golf que miraste", "Volkswagen Golf Comfortline 2018",
                                           "Antes: USD 19.500", "USD 17.800", "Bajó USD 1.700 desde que lo miraste.",
                                           "98.500 km · Capital Federal",
                                           "Ver si está bien de precio: https://automotive.app/m/41"])
        self.assertIn("line-through", msg.html)
        self.assertIn("https://img.example/golf-1.jpg", msg.html)
        self.assertIn("TU BÚSQUEDA", msg.html)
        self.assertIn(templates.WINBACK_FOOTER, msg.text)
        self.assertIn("Dejar de recibir estos emails: https://automotive.app/baja?t=", msg.text)
        self.assertIsNone(msg.reply_to)

    def test_without_a_drop_it_is_still_published(self):
        msg = email("winback_seen_car", SEEN_CAR_SAME)
        self.assertEqual(msg.subject, "El Golf Comfortline 2018 que miraste sigue publicado")
        self.assertEqual(self.lines(msg), ["El Golf que miraste sigue publicado", "Volkswagen Golf Comfortline 2018",
                                           "USD 17.800", "98.500 km · Capital Federal",
                                           "Ver si está bien de precio: https://automotive.app/m/41"])
        self.assertNotIn("line-through", msg.html)
        # A higher "old" price is no drop.
        self.assertNotIn("Bajó", email("winback_seen_car", {**SEEN_CAR, "old_price": 15000}).subject)

    def test_missing_parts_are_left_out(self):
        car = {"listing_id": 7, "make": "Volkswagen", "model": "Golf", "price": 17800, "currency": "USD",
               "old_price": 19500}
        msg = email("winback_seen_car", car)
        self.assertEqual(msg.subject, "Bajó de precio el Golf que miraste")
        self.assertNotIn(" · ", msg.text.split("\n—\n")[0])
        msg = email("winback_seen_car", {"listing_id": 7, "title": "Auto usado", "price": 9000, "currency": "USD"})
        self.assertEqual(msg.subject, "El auto que miraste sigue publicado")

    def test_never_without_its_car(self):
        for payload in ({}, {"listing_id": 7}, {"price": 10}, {**SEEN_CAR, "price": 0}):
            with self.assertRaises(ValueError):
                email("winback_seen_car", payload)

    def test_found_is_juan_asking_with_bought_as_a_small_link(self):
        links = Links("https://automotive.app", "s" * 32)
        row = {"id": 41, "kind": "winback_found", "payload": {"model": "Golf"}, "unsubscribe_token": TOKEN,
               "user_id": "u-1"}
        msg = templates.lifecycle_email(row, links, NOW, remarketing=REMARKETING)
        self.assertEqual(msg.subject, "¿Encontraste tu Golf?")
        bought = links.feedback(41, "bought", owner="u-1")
        self.assertIn("/f/41?r=bought&s=", bought)
        self.assertEqual(self.lines(msg), ["¿Encontraste tu Golf?", templates.FOUND_HELLO, templates.FOUND_REPLY,
                                           "Sigo buscando: https://automotive.app/m/41", f"Ya compré: {bought}"])
        self.assertIn(f'href="{escape(bought)}"', msg.html)
        self.assertEqual(msg.reply_to, "juan@automotive.test")
        self.assertIn(templates.WINBACK_FOOTER, msg.text)

    def test_found_without_model_or_reply_to(self):
        msg = email("winback_found", {}, remarketing={})
        self.assertEqual(msg.subject, "¿Encontraste tu auto?")
        self.assertNotIn(templates.FOUND_REPLY, msg.text)
        self.assertNotIn(templates.FOUND_REPLY, msg.html)
        self.assertIsNone(msg.reply_to)

    def test_off_by_default_and_claimed_last_car_first(self):
        from notifications.lifecycle import KINDS
        self.assertFalse(settings({})["kinds"]["winback_seen_car"])
        self.assertFalse(settings({})["kinds"]["winback_found"])
        self.assertEqual(KINDS[-2:], ("winback_seen_car", "winback_found"))

    def test_no_banned_or_forbidden_words(self):
        for kind, payload in (("winback_seen_car", SEEN_CAR), ("winback_seen_car", SEEN_CAR_SAME),
                              ("winback_found", {"model": "Golf"})):
            msg = email(kind, payload)
            text = normalize_text(f"{msg.subject} {msg.text} {msg.html}")
            for term in BANNED + FORBIDDEN_TERMS:
                self.assertNotRegex(text, rf"\b{normalize_text(term)}\b", term)
