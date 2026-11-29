"""intelligence/fx_today: a listing's price in USD at today's dollar. Pure."""
from __future__ import annotations

import unittest
from decimal import Decimal

from intelligence.fx_today import price_usd_today


class PriceUsdTodayTests(unittest.TestCase):
    def test_pesos_divided_by_the_quote(self):
        self.assertAlmostEqual(price_usd_today(17_000_000, "ARS", 11_000, 1_700), 10_000.0)

    def test_currency_is_case_insensitive(self):
        self.assertAlmostEqual(price_usd_today(1_700_000, "ars", 1_100, 1_700), 1_000.0)

    def test_dollars_stay_as_they_are(self):
        self.assertEqual(price_usd_today(10_300, "USD", 10_300, 1_700), 10_300)
        # Even if the stored price_usd differs from the published price: nothing to convert.
        self.assertEqual(price_usd_today(10_300, "USD", 10_250, 1_700), 10_250)

    def test_without_a_quote_the_stored_price_stays(self):
        for rate in (None, 0, -5, "x", float("nan"), True):
            self.assertEqual(price_usd_today(17_000_000, "ARS", 11_000, rate), 11_000)

    def test_without_a_price_the_stored_price_stays(self):
        for price in (None, 0, -1, "x"):
            self.assertEqual(price_usd_today(price, "ARS", 11_000, 1_700), 11_000)

    def test_unknown_currency_keeps_the_stored_price(self):
        self.assertEqual(price_usd_today(5_000, "EUR", 5_400, 1_700), 5_400)
        self.assertEqual(price_usd_today(5_000, None, 5_400, 1_700), 5_400)

    def test_nothing_at_all_is_none(self):
        self.assertIsNone(price_usd_today(None, "ARS", None, 1_700))

    def test_accepts_decimals(self):
        self.assertAlmostEqual(price_usd_today(Decimal("17000000"), "ARS", Decimal("11000"), Decimal("1700")), 10_000.0)


if __name__ == "__main__":
    unittest.main()
