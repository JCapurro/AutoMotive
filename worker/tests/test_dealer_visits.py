"""Agencias AG-02 (docs/BACKLOG_AGENCIAS.md, migration 20270210120000_dealer_visits): the agency's
new-requests email says how many are visits and for which day, never the buyer's data (C2); the
buyer gets an email when the agency confirms or proposes another time, once. Pure."""
from __future__ import annotations

import logging
import unittest
from datetime import date
from unittest.mock import AsyncMock, patch

from intelligence.config import DEFAULT_DEALER_PROGRAM, dealer_program
from notification_fixtures import LINKS
from notifications import dealer_leads, dealer_visits
from notifications.channels.base import SendResult

BUYER = {"buyer_name": "Ana Pérez", "buyer_phone": "1155556666", "message": "Hola",
         "buyer_user_id": "00000000-0000-0000-0000-000000000009"}
CAR = {"make": "Ford", "model": "Focus", "trim": "SE", "year": 2017, "title": "Ford Focus SE 2017"}


class FakeChannel:
    def __init__(self, ok=True):
        self.sent: list = []
        self.ok = ok

    async def send_message(self, to, msg, *, idempotency_key, unsubscribe_token):
        self.sent.append((to, msg, idempotency_key, unsubscribe_token))
        return SendResult(self.ok, None if self.ok else "resend 500: boom", provider_id="p1" if self.ok else None)


def lead(lead_id, kind="contacto", **kw):
    row = {"lead_id": lead_id, "dealer_id": 1, "listing_id": 5, "email": "tt@agencia.test", **CAR, **BUYER,
           "kind": kind, "visit_date": None, "visit_slot": None}
    row.update(kw)
    return row


class SwitchTests(unittest.TestCase):
    def test_visits_off_by_default(self):
        self.assertFalse(DEFAULT_DEALER_PROGRAM["visits_enabled"])
        self.assertFalse(dealer_program({"visits_enabled": "true"})["visits_enabled"])
        self.assertTrue(dealer_program({"visits_enabled": True})["visits_enabled"])

    def test_when_text(self):
        self.assertEqual(dealer_leads.when_text(date(2026, 12, 22), "manana"), "el martes 22/12 a la mañana")
        self.assertEqual(dealer_leads.when_text("2026-12-27", "tarde"), "el domingo 27/12 a la tarde")
        self.assertEqual(dealer_leads.when_text(None, "tarde"), "")
        self.assertEqual(dealer_leads.when_text("x", "tarde"), "")


class AgencyEmailTests(unittest.IsolatedAsyncioTestCase):
    async def send(self, leads):
        channel = FakeChannel()
        with patch.object(dealer_leads.repo, "unnotified_leads", AsyncMock(return_value=leads)), \
                patch.object(dealer_leads.repo, "mark_lead_notified", AsyncMock()) as marked, \
                self.assertLogs("dealer_leads", logging.INFO) as logs:
            sent = await dealer_leads.notify_new_leads(channel, LINKS)
        self.assertEqual(sent, 1)
        marked.assert_awaited_once_with([x["lead_id"] for x in leads])
        msg = channel.sent[0][1]
        everything = "\n".join([msg.subject, msg.text, msg.html, *(r.getMessage() for r in logs.records)])
        for value in BUYER.values():
            self.assertNotIn(value, everything)
        return msg

    async def test_only_visits(self):
        msg = await self.send([lead(20, "visita", visit_date=date(2026, 12, 22), visit_slot="tarde")])
        self.assertEqual(msg.subject, "Tenés 1 pedido de visita en Ese Auto")
        self.assertIn("Quieren ir a ver tu Ford Focus SE 2017 el martes 22/12 a la tarde.", msg.text)
        self.assertIn("Confirmá o proponé otro horario desde tu panel.", msg.text)
        self.assertIn("https://automotive.app/agencia/consultas", msg.text)

    async def test_contacts_and_visits(self):
        msg = await self.send([lead(21), lead(22, "visita", visit_date=date(2026, 12, 26), visit_slot="manana"),
                               lead(23, "visita", visit_date=date(2026, 12, 21), visit_slot="tarde")])
        self.assertEqual(msg.subject, "Tenés 3 consultas nuevas en Ese Auto")
        self.assertIn("1 persona pidió que la contactes por tu Ford Focus SE 2017.", msg.text)
        first = msg.text.index("el lunes 21/12 a la tarde")
        self.assertLess(first, msg.text.index("el sábado 26/12 a la mañana"), "visits by day")

    async def test_many_visits_are_capped(self):
        visits = [lead(30 + i, "visita", visit_date=date(2026, 12, 21), visit_slot="manana") for i in range(7)]
        msg = await self.send(visits)
        self.assertEqual(msg.subject, "Tenés 7 pedidos de visita en Ese Auto")
        self.assertEqual(msg.text.count("Quieren ir a ver"), 5)
        self.assertIn("Y 2 pedidos de visita más.", msg.text)

    async def test_without_visits_the_email_is_as_before(self):
        msg = await self.send([lead(40), lead(41)])
        self.assertEqual(msg.subject, "Tenés 2 consultas nuevas en Ese Auto")
        self.assertIn("2 personas pidieron que las contactes por tu Ford Focus SE 2017. Mirá los datos en tu panel.", msg.text)


def answered(lead_id, status, **kw):
    row = {"lead_id": lead_id, "listing_id": 5, "dealer_id": 1, "visit_status": status,
           "visit_date": date(2026, 12, 22), "visit_slot": "tarde", "proposed_date": None, "proposed_slot": None,
           "email": "ana@comprador.test", "dealer_name": "TT Autos", "address_text": "Av. Calchaquí 1200",
           "locality_label": "Quilmes", **CAR}
    row.update(kw)
    return row


class BuyerEmailTests(unittest.IsolatedAsyncioTestCase):
    async def run_with(self, rows, *, ok=True, ready=True):
        channel = FakeChannel(ok)
        with patch.object(dealer_visits.repo, "visits_ready", AsyncMock(return_value=ready)), \
                patch.object(dealer_visits.repo, "visits_to_tell_buyers", AsyncMock(return_value=rows)) as read, \
                patch.object(dealer_visits.repo, "mark_visit_buyer_notified", AsyncMock()) as marked, \
                self.assertLogs("dealer_visits", logging.INFO) as logs:
            dealer_visits.log.info("start")
            sent = await dealer_visits.notify_visit_answers(channel, LINKS)
        return sent, channel, marked, read, logs

    async def test_confirmed(self):
        sent, channel, marked, _, logs = await self.run_with([answered(50, "confirmada")])
        self.assertEqual(sent, 1)
        marked.assert_awaited_once_with([50])
        to, msg, key, unsubscribe = channel.sent[0]
        self.assertEqual(to, "ana@comprador.test")
        self.assertIsNone(unsubscribe)
        self.assertEqual(key, "dealer-visit-50-confirmada-2026-12-22-tarde")
        self.assertEqual(msg.subject, "TT Autos te espera el martes 22/12 a la tarde")
        self.assertIn("Confirmó tu visita para ver el Ford Focus SE 2017.", msg.text)
        self.assertIn("Dirección: Av. Calchaquí 1200, Quilmes.", msg.text)
        self.assertIn("https://automotive.app/app/listings/5", msg.text)
        self.assertIn("Ver el auto", msg.html)
        self.assertNotIn("ana@comprador.test", "\n".join(r.getMessage() for r in logs.records))

    async def test_proposed(self):
        sent, channel, _, _, _ = await self.run_with(
            [answered(51, "propuesta", proposed_date=date(2026, 12, 26), proposed_slot="manana", address_text=None)])
        self.assertEqual(sent, 1)
        _, msg, key, _ = channel.sent[0]
        self.assertEqual(key, "dealer-visit-51-propuesta-2026-12-26-manana")
        self.assertEqual(msg.subject, "TT Autos te propone ir el sábado 26/12 a la mañana")
        self.assertIn("Habías pedido el martes 22/12 a la tarde.", msg.text)
        self.assertIn("aceptalo desde la ficha del auto", msg.text)
        self.assertIn("Dirección: Quilmes.", msg.text)
        self.assertIn("Responder", msg.html)

    async def test_failure_stays_queued(self):
        sent, _, marked, _, logs = await self.run_with([answered(52, "confirmada")], ok=False)
        self.assertEqual(sent, 0)
        marked.assert_not_awaited()
        self.assertTrue(any("visit email failed" in r.getMessage() for r in logs.records))

    async def test_before_the_migration_or_without_a_channel(self):
        sent, _, _, read, _ = await self.run_with([answered(53, "confirmada")], ready=False)
        self.assertEqual(sent, 0)
        read.assert_not_awaited()
        self.assertEqual(await dealer_visits.notify_visit_answers(None, LINKS), 0)

    def test_copy_is_positive_and_promises_nothing(self):
        for text in (dealer_visits.CONFIRMED_SUBJECT, dealer_visits.CONFIRMED_BODY, dealer_visits.PROPOSED_SUBJECT,
                     dealer_visits.PROPOSED_BODY, dealer_visits.PROPOSED_ASK, dealer_leads.VISIT_LINE, dealer_leads.VISIT_TAIL):
            self.assertNotRegex(text.lower(), r"vale|precio real|tasaci|lamentablemente|no pudo|rechaz")


if __name__ == "__main__":
    unittest.main()
