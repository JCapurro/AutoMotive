"""«¿Está bien de precio?», fase 2 (pipeline/price_lookup.py): only the ad's
own page is fetched, and only a recent ad is news."""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from pipeline.price_lookup import fetch_url, is_news

OWN = "https://auto.mercadolibre.com.ar/MLA-1436925521-ford-fiesta-_JM"
BUILT = "https://auto.mercadolibre.com.ar/MLA-1436925521-_JM"


class FetchUrlTests(unittest.TestCase):
    def test_the_ads_own_page_is_kept(self):
        self.assertEqual(fetch_url("MLA1436925521", OWN), OWN)

    def test_anything_else_is_rebuilt_from_the_id(self):
        for url in ("http://169.254.169.254/latest/meta-data", "https://auto.mercadolibre.com.ar.evil.test/MLA-1436925521",
                    "https://evil.test/MLA-1436925521", "https://auto.mercadolibre.com.ar/MLA-9999999999-otro",
                    "https://auto.mercadolibre.com.ar/MLA-14369255210-otro", OWN + "?next=http://evil.test", ""):
            with self.subTest(url=url):
                self.assertEqual(fetch_url("MLA1436925521", url), BUILT)

    def test_not_an_id(self):
        for external_id in ("MLAU123456789", "1436925521", "MLA12", "MLA1436925521/../x"):
            with self.subTest(external_id=external_id), self.assertRaises(ValueError):
                fetch_url(external_id, OWN)


class NewsTests(unittest.TestCase):
    def test_only_the_last_day_is_news(self):
        now = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
        self.assertTrue(is_news(now - timedelta(hours=3), now))
        self.assertTrue(is_news(int((now - timedelta(hours=23)).timestamp()), now))
        self.assertFalse(is_news(now - timedelta(days=3), now))
        self.assertFalse(is_news(None, now))
