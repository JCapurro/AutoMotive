"""Oferta en el momento, pieza A (docs/superpowers/specs/2026-11-29-oferta-en-el-momento-design.md):
the 7-day pass's line under the car of a match alert's email, and how the
dispatch decides it at send time (public.in_moment_offer)."""
from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

from intelligence.copy import FORBIDDEN_TERMS
from notification_fixtures import (IN_MOMENT_OFFER, LINKS, NEW_MATCH, NEW_MATCH_IN_MOMENT_OFFER, NOW, OPPORTUNITY,
                                   PRICE_DROP, notification)
from notifications import dispatch, templates
from notifications.channels.base import SendResult
from notifications.links import Links
from normalization.normalize import normalize_text


class TemplateTests(unittest.TestCase):
    def test_line_and_button_under_the_car(self):
        mail = templates.email(NEW_MATCH_IN_MOMENT_OFFER, LINKS, NOW)
        url = "https://automotive.app/r/42?to=pass&p=email"
        self.assertIn("Con el pase de 7 días te seguimos avisando de los nuevos.", mail.text)
        self.assertIn(f"Activar por $5.000: {url}", mail.text)
        self.assertIn(url.replace("&", "&amp;"), mail.html)
        # Under the car's own button, which stays the main one.
        self.assertLess(mail.html.index("Ver auto en Ese Auto"), mail.html.index("Activar por $5.000"))

    def test_price_and_days_come_from_the_payload(self):
        n = notification("opportunity", {**OPPORTUNITY.payload,
                                         "in_moment_offer": {**IN_MOMENT_OFFER, "amount": 6500, "days": 7}})
        self.assertIn("Activar por $6.500", templates.email(n, LINKS, NOW).text)

    def test_without_it_nothing_changes(self):
        self.assertEqual(templates.email(NEW_MATCH, LINKS, NOW).text.count("pase"), 0)

    def test_unusable_offer_or_kind_or_untracked_links_show_nothing(self):
        for bad in (None, {}, {**IN_MOMENT_OFFER, "currency": "USD"}, {**IN_MOMENT_OFFER, "amount": 0},
                    {**IN_MOMENT_OFFER, "days": True}, {**IN_MOMENT_OFFER, "amount": "x"}, "pass_7"):
            with self.subTest(bad=bad):
                n = notification("new_match", {**NEW_MATCH.payload, "in_moment_offer": bad})
                self.assertNotIn("Activar por", templates.email(n, LINKS, NOW).text)
        drop = notification("price_drop", {**PRICE_DROP.payload, "in_moment_offer": IN_MOMENT_OFFER})
        self.assertNotIn("Activar por", templates.email(drop, LINKS, NOW).text)
        self.assertNotIn("Activar por", templates.email(NEW_MATCH_IN_MOMENT_OFFER, Links(), NOW).text)

    def test_telegram_never_carries_it(self):
        self.assertNotIn("Activar", templates.telegram(NEW_MATCH_IN_MOMENT_OFFER, LINKS, NOW).text)

    def test_copy_lint(self):
        text = normalize_text(templates.email(NEW_MATCH_IN_MOMENT_OFFER, LINKS, NOW).text)
        for term in FORBIDDEN_TERMS:
            self.assertNotIn(normalize_text(term), text)


class _Channel:
    def __init__(self):
        self.sent = []

    async def send(self, n):
        self.sent.append(n)
        return SendResult(True, provider_id="p1")


def _row(kind="new_match", channel="email"):
    return {"id": 7, "user_id": "u1", "kind": kind, "channel": channel, "payload": {"listing": {}},
            "listing_id": 501, "created_at": None, "attempts": 0, "email": "a@b.test"}


class DispatchTests(unittest.IsolatedAsyncioTestCase):
    async def run_one(self, row, offer):
        channel = _Channel()
        with patch.object(dispatch.repo, "queued", AsyncMock(return_value=[row])), \
                patch.object(dispatch.repo, "prepare_delivery", AsyncMock(return_value=True)), \
                patch.object(dispatch.repo, "in_moment_offer", offer), \
                patch.object(dispatch.repo, "mark_sent", AsyncMock()) as sent, \
                patch.object(dispatch, "presend_check", AsyncMock(return_value=None)):
            self.assertEqual(await dispatch.deliver_pending({row["channel"]: channel}), 1)
        return channel.sent[0], sent.await_args

    async def test_the_offer_rides_in_the_payload_and_is_kept_on_the_sent_row(self):
        offer = AsyncMock(return_value=IN_MOMENT_OFFER)
        n, sent = await self.run_one(_row(), offer)
        offer.assert_awaited_once_with("u1", "email")
        self.assertEqual(n.payload["in_moment_offer"], IN_MOMENT_OFFER)
        self.assertEqual(sent.kwargs["extra"]["in_moment_offer"], IN_MOMENT_OFFER)

    async def test_no_offer_no_change(self):
        n, sent = await self.run_one(_row(), AsyncMock(return_value=None))
        self.assertNotIn("in_moment_offer", n.payload)
        self.assertNotIn("in_moment_offer", sent.kwargs["extra"])

    async def test_other_channels_and_kinds_are_not_asked(self):
        for row in (_row(channel="telegram"), _row(kind="price_drop")):
            offer = AsyncMock(return_value=IN_MOMENT_OFFER)
            with self.subTest(row=(row["kind"], row["channel"])):
                n, _ = await self.run_one(row, offer)
                offer.assert_not_awaited()
                self.assertNotIn("in_moment_offer", n.payload)

    async def test_a_failed_read_sends_the_alert_without_it(self):
        n, _ = await self.run_one(_row(), AsyncMock(side_effect=RuntimeError("function does not exist")))
        self.assertNotIn("in_moment_offer", n.payload)


if __name__ == "__main__":
    unittest.main()
