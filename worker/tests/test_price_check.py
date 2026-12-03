"""normalization/price_check.keyword_partial: the title's keywords and the
description's phrasings that leave the published number as a down payment."""
from __future__ import annotations

import unittest

from normalization.description_facts import DescriptionFacts, parse, resolve_price
from normalization.price_check import keyword_partial

TEMPLATE = ("LLEVATE este Volkswagen Amarok DC 4x2 Trendline (2024) por . Solo $4.999.999. "
            "Tomamos TU USADO en parte de pago, CONSULTANOS.")


class KeywordPartialTests(unittest.TestCase):
    def test_the_title_keywords(self):
        self.assertEqual(keyword_partial("Fiat Cronos anticipo y cuotas"), "keyword: anticipo")
        self.assertIsNone(keyword_partial("Fiat Cronos 1.3 Drive 2021"))

    def test_the_dealer_template_with_a_blank_total(self):
        self.assertEqual(keyword_partial("Volkswagen Amarok DC 4x2 Trendline", TEMPLATE),
                         "keyword: precio total en blanco")
        self.assertIsNotNone(keyword_partial(None, "Polo (2024) por. Solo U$S 4.000"))

    def test_the_template_leaves_the_stored_price_partial(self):
        # The «Solo» amount reads as a plain price; it must not clear the flag.
        title = "Volkswagen Amarok DC 4x2 Trendline"
        facts = parse(TEMPLATE, title, now_year=2026)
        self.assertEqual(facts.published_is, "down_payment")
        price = resolve_price(4_999_999, "ARS", partial_reason=keyword_partial(title, TEMPLATE),
                              facts=facts, usd_rate=1_550)
        self.assertTrue(price.partial)
        self.assertEqual(price.partial_reason, "keyword: precio total en blanco")

    def test_the_template_wins_over_an_older_reading_that_calls_it_cash(self):
        # An LLM reading stored before the rule: no published_is, «Solo $X» as cash.
        title = "Volkswagen Amarok DC 4x2 Trendline"
        facts = DescriptionFacts.from_json({"source": "llm", "amounts": [
            {"kind": "cash", "amount": 4_999_999, "currency": "ARS", "text": "solo $4.999.999"}]})
        price = resolve_price(4_999_999, "ARS", partial_reason=keyword_partial(title, TEMPLATE),
                              facts=facts, usd_rate=1_550)
        self.assertTrue(price.partial)
        self.assertEqual(price.partial_reason, "keyword: precio total en blanco")

    def test_the_same_template_with_its_total_is_a_price(self):
        self.assertIsNone(keyword_partial("Chery QQ", "LLEVATE este Chery QQ (2018) por $11.500.000. "
                                                      "Tomamos TU USADO en parte de pago."))

    def test_doy_a_pagar_is_a_loan_taken_over(self):
        # Facebook, 2026-11/12: ×53, ×34, ×31 at ARS 3.000.000–4.037.373 (USD ~2.000).
        self.assertEqual(keyword_partial("2022 Doy a pagar!!! Volkswagen Taos!!!"), "keyword: doy a pagar")
        self.assertEqual(keyword_partial("2008 vendo o doy a pagar volkswagen gol power urgente"),
                         "keyword: doy a pagar")

    def test_ingresa_con_an_amount_is_a_down_payment(self):
        title = ("2026 Peugeot 208 0 km | Remate de stock ¡Se retira 100 % financiado! "
                 "Ingresá con aprox. $2.000.000 Peugeot")
        self.assertEqual(keyword_partial(title), "keyword: ingresa con aprox. $")
        self.assertIsNotNone(keyword_partial("Fiat Cronos 0km ingresa con 30% y cuotas"))
        # A trade-in is no down payment.
        self.assertIsNone(keyword_partial("Peugeot 208 Allure 2022 ingresá con tu usado"))

    def test_con_an_amount_te_lo_llevas_with_financing_is_a_down_payment(self):
        description = ("VENDO FIAT ARGO 1.3 DRIVE 2019 CON 44.000KM\nTITULAR TODO AL DIA.. TOMO PERMUTA Y "
                       "DIFERENCIA\nCON $10.500.000 TE LO LLEVAS\nFINANCIÓ SOLO CON DNI")
        self.assertEqual(keyword_partial("2019 FIAT ARGO 1.3 drive titular $10.500.000", description),
                         "keyword: con $10.500.000 te lo llevas")
        # Without financing the amount may be the whole price.
        self.assertIsNone(keyword_partial("Ford Ka 2018", "Contado. Con $12.000.000 te lo llevás hoy."))
        # A negated mention is not financing.
        for negated in ("No financio.", "Sin cuotas.", "No se financia."):
            self.assertIsNone(keyword_partial("Ford Ka 2018", f"Con $12.000.000 te lo llevás. {negated}"), negated)
        self.assertEqual(keyword_partial("Ford Ka 2018", "Con $3.000.000 te lo llevás, sin interés. Financio el resto."),
                         "keyword: con $3.000.000 te lo llevas")

    def test_the_title_keywords_do_not_apply_to_the_description(self):
        # Dealers offer cuotas and planes next to a real total.
        self.assertIsNone(keyword_partial("Ford Ka 2017 1.5 Sel",
                                          "Precio $8.900.000. También financiamos en cuotas, plan canje."))


if __name__ == "__main__":
    unittest.main()
