"""Agencias AG-01 (docs/BACKLOG_AGENCIAS.md, migration 20270209120000_dealer_services):
the agency's services in the alert email, only with services_enabled; never the
buyer's interests in the agency's lead email (C2). Pure."""
from __future__ import annotations

import unittest
from datetime import timedelta
from unittest.mock import AsyncMock, patch

from intelligence import copy
from intelligence.config import dealer_program
from intelligence.dealer import known_services
from notification_fixtures import DIGEST, FIESTA, LINKS, NEW_MATCH, NOW, OPPORTUNITY, PRICE_DROP, notification
from notifications import dealer_leads, service, templates

ON = dealer_program({"enabled": True, "channel_enabled": True, "services_enabled": True})
SERVICES_OFF = dealer_program({"enabled": True, "channel_enabled": True})
LINE = "La agencia ofrece: Financiación propia · Toma tu usado · Garantía"


def row(**kw) -> dict:
    r = {**FIESTA, "source": "directo", "dealer_id": 4, "dealer_status": "available",
         "dealer_confirmed_at": NOW - timedelta(days=1), "dealer_approved": True, "dealer_active": True,
         "dealer_name": "TT Autos", "dealer_services": ["garantia", "financiacion", "toma_usado"]}
    r.update(kw)
    return r


def tagged(n, services):
    tag = {"label": "Promocionado", "name": "TT Autos", **({"services": services} if services is not None else {})}
    return notification(n.kind, {**n.payload, "listing": {**n.payload["listing"], "dealer": tag}},
                        id=n.id, listing_id=n.listing_id)


class ServicesListTests(unittest.TestCase):
    def test_the_closed_list_in_order(self):
        self.assertEqual(list(copy.DEALER_SERVICES),
                         ["financiacion", "toma_usado", "cuotas_sin_interes", "garantia", "transferencia_incluida"])
        self.assertEqual(known_services(["garantia", "leasing", "financiacion", "garantia"]), ["financiacion", "garantia"])
        for raw in (None, "garantia", {}, 3):
            with self.subTest(raw=raw):
                self.assertEqual(known_services(raw), [])

    def test_copy_promises_no_rate_or_amount(self):
        for text in [*copy.DEALER_SERVICES.values(), copy.DEALER_SERVICES_LINE]:
            self.assertNotRegex(text, r"[%$\d]|tasa|cuota fija|aprobad")


class PayloadTests(unittest.TestCase):
    def test_services_ride_on_the_dealer_tag(self):
        tag = service.listing_payload(row(), ON, now=NOW)["dealer"]
        self.assertEqual(tag, {"label": "Promocionado", "name": "TT Autos",
                               "services": ["financiacion", "toma_usado", "garantia"]})

    def test_no_services(self):
        for name, (r, program) in {
            "switch off": (row(), SERVICES_OFF),
            "none declared": (row(dealer_services=[]), ON),
            "before the migration": (row(dealer_services=None), ON),
        }.items():
            with self.subTest(name):
                self.assertNotIn("services", service.listing_payload(r, program, now=NOW)["dealer"])
        self.assertNotIn("dealer", service.listing_payload(row(dealer_status="reserved"), ON, now=NOW))


class TemplateTests(unittest.TestCase):
    def test_line_right_after_the_dealer_line(self):
        for n in (NEW_MATCH, OPPORTUNITY, PRICE_DROP):
            with self.subTest(n.kind):
                c = templates.content(tagged(n, ["financiacion", "toma_usado", "garantia"]), LINKS, NOW)
                at = c.lines.index("Promocionado · TT Autos")
                self.assertEqual(c.lines[at + 1], LINE)
                mail = templates.email(tagged(n, ["garantia", "toma_usado", "financiacion"]), LINKS, NOW)
                self.assertIn(LINE, mail.text)
                self.assertIn("La agencia ofrece: Financiación propia", mail.html)

    def test_without_services_the_email_is_as_before(self):
        for services in (None, [], ["leasing"]):
            with self.subTest(services=services):
                self.assertEqual(templates.content(tagged(NEW_MATCH, services), LINKS, NOW).lines,
                                 templates.content(tagged(NEW_MATCH, None), LINKS, NOW).lines)
                self.assertNotIn("La agencia ofrece", templates.email(tagged(NEW_MATCH, services), LINKS, NOW).text)

    def test_digest_item(self):
        items = [dict(it) for it in DIGEST.payload["items"]]
        items[1] = {**items[1], "listing": {**items[1]["listing"],
                                            "dealer": {"label": "Promocionado", "name": "TT Autos",
                                                       "services": ["cuotas_sin_interes"]}}}
        n = notification("digest", {**DIGEST.payload, "items": items}, id=43, listing_id=None)
        mail = templates.email(n, LINKS, NOW)
        # The card's details (HTML); the plain-text row keeps only «· Promocionado · TT Autos», as before.
        self.assertEqual(mail.html.count("La agencia ofrece: Cuotas sin interés con tarjeta"), 1)


class LeadEmailTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_buyer_interests_stay_in_the_panel(self):
        leads = [{"lead_id": 10, "dealer_id": 1, "listing_id": 5, "email": "tt@agencia.test", "make": "Ford",
                  "model": "Focus", "trim": "SE", "year": 2017, "title": "Ford Focus SE 2017",
                  "interests": ["toma_usado", "financiacion"]}]
        sent = []

        class Channel:
            async def send_message(self, to, msg, **kw):
                sent.append(msg)
                from notifications.channels.base import SendResult
                return SendResult(ok=True)

        with patch.object(dealer_leads.repo, "unnotified_leads", AsyncMock(return_value=leads)), \
                patch.object(dealer_leads.repo, "mark_lead_notified", AsyncMock()):
            self.assertEqual(await dealer_leads.notify_new_leads(Channel(), LINKS), 1)
        everything = "\n".join([sent[0].subject, sent[0].text, sent[0].html])
        for code, label in copy.DEALER_SERVICES.items():
            self.assertNotIn(code, everything)
            self.assertNotIn(label, everything)
        self.assertNotIn("usado", everything)


if __name__ == "__main__":
    unittest.main()
