"""Facebook listings without a place of their own (2026-12-10): the center of
the area their target's feed is read around, never replacing coordinates they
already have; Facebook's province codes; listing titles taken for a place."""
from __future__ import annotations

import unittest
from collections import Counter
from unittest import mock

from collectors.base import Listing
from collectors.facebook import CITY_SLUGS, SLUG_PLACES, FacebookMarketplaceScraper
from normalization.geo import (KNOWN_LOCATIONS, clean_location_text, expand_province_code,
                               geocode_location, is_not_a_place, known_location)
from normalization.listing import normalize_listing
from normalization.zone import derive_zone
from pipeline.crawl import search_area
from pipeline.ingest import _geocode_rows, merge
from tools.backfill_geo import plan, target_areas

CABA = known_location("Ciudad de Buenos Aires")
NEUQUEN = known_location("Neuquén")
CORDOBA = known_location("Córdoba")


def _fb_row(text: str | None, **kw) -> dict:
    item = Listing("facebook", "1", "Volkswagen Gol Trend 2018", "https://example.test/1", ubicacion=text)
    row = normalize_listing(item, catalog=[])
    row.update(kw)
    return row


def _stored(**kw) -> dict:
    row = {"id": 1, "source": "facebook", "external_id": "1", "url": "https://example.test/1",
           "title": "Volkswagen Gol Trend 2018", "description": None, "make": None, "model": None,
           "trim": None, "year": 2018, "price": None, "currency": None, "price_usd": None,
           "mileage_km": None, "transmission": None, "fuel": None, "body_type": None, "color": None,
           "location_text": None, "lat": None, "lon": None, "seller_name": None, "seller_type": None,
           "images": [], "attributes": {}, "published_at": None, "price_partial": False,
           "price_partial_reason": None, "normalization_confidence": 0.0, "enriched_at": None,
           "probable_repost_of": None}
    row.update(kw)
    return row


async def _no_geocode(place):
    return None


class SearchAreaTests(unittest.TestCase):
    def test_every_city_slug_has_a_known_center(self):
        for slug in set(CITY_SLUGS.values()):
            with self.subTest(slug=slug):
                self.assertIsNotNone(known_location(SLUG_PLACES.get(slug)))

    def test_the_area_is_the_city_of_the_targets_origin(self):
        # A search around Plottier reads Neuquén's feed; none reads Buenos Aires'.
        self.assertEqual(FacebookMarketplaceScraper.search_area({"origin_lat": -38.95, "origin_lon": -68.23}),
                         NEUQUEN)
        self.assertEqual(FacebookMarketplaceScraper.search_area({}), CABA)
        target = {"source": "facebook", "query": {"origin_lat": -31.4, "origin_lon": -64.2}}
        self.assertEqual(search_area(target), CORDOBA)
        self.assertIsNone(search_area({"source": "mercadolibre", "query": {"origin_lat": -31.4}}))


class AreaDefaultIngestTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_listing_without_a_place_takes_the_area(self):
        rows = [_fb_row(None), _fb_row("Recién publicado")]
        await _geocode_rows(rows, _no_geocode, area=NEUQUEN)
        for row in rows:
            self.assertEqual((row["lat"], row["lon"]), NEUQUEN)
            self.assertTrue(row["coords_from_area"])
            self.assertIsNone(row["location_text"])     # coordinates only, no invented text

    async def test_a_place_of_its_own_wins_over_the_area(self):
        async def geocode(place):
            return {"Centenario, NQ": (-38.83, -68.13)}.get(place)
        row = _fb_row("Centenario, NQ")
        await _geocode_rows([row], geocode, area=CABA)
        self.assertEqual((row["lat"], row["lon"]), (-38.83, -68.13))
        self.assertNotIn("coords_from_area", row)

    async def test_only_sources_that_read_by_area(self):
        item = Listing("mercadolibre", "MLA1", "Volkswagen Gol Trend 2018", "https://example.test/MLA1")
        row = normalize_listing(item, catalog=[])
        await _geocode_rows([row], _no_geocode, area=CABA)
        self.assertIsNone(row.get("lat"))

    def test_the_area_never_replaces_stored_coordinates(self):
        # Seen first by a Córdoba target, then by a Neuquén one: it stays in Córdoba.
        stored = _stored(lat=CORDOBA[0], lon=CORDOBA[1])
        values, _ = merge(stored, _fb_row(None, lat=NEUQUEN[0], lon=NEUQUEN[1], coords_from_area=True),
                          detail=False)
        self.assertEqual((values["lat"], values["lon"]), CORDOBA)
        # Nor the coordinates of its own place.
        placed = _stored(location_text="Centenario, NQ", lat=-38.83, lon=-68.13)
        values, _ = merge(placed, _fb_row(None, lat=CABA[0], lon=CABA[1], coords_from_area=True), detail=False)
        self.assertEqual((values["location_text"], values["lat"], values["lon"]), ("Centenario, NQ", -38.83, -68.13))

    def test_the_area_fills_a_listing_without_coordinates_and_its_own_place_replaces_it(self):
        values, _ = merge(_stored(), _fb_row(None, lat=NEUQUEN[0], lon=NEUQUEN[1], coords_from_area=True),
                          detail=False)
        self.assertEqual((values["lat"], values["lon"]), NEUQUEN)
        later = _fb_row("Plottier, NQ", lat=-38.95, lon=-68.23)
        values, _ = merge(_stored(lat=NEUQUEN[0], lon=NEUQUEN[1]), later, detail=False)
        self.assertEqual((values["location_text"], values["lat"], values["lon"]), ("Plottier, NQ", -38.95, -68.23))

    def test_the_zone_says_the_place_is_not_the_listings_own(self):
        self.assertEqual(derive_zone(*NEUQUEN, None, "facebook").precision, "source_default")
        self.assertEqual(derive_zone(-38.83, -68.13, "Centenario, NQ", "facebook").precision, "locality")


class ProvinceCodeTests(unittest.IsolatedAsyncioTestCase):
    def test_the_code_is_spelled_out(self):
        self.assertEqual(expand_province_code("Centenario, NQ"), "Centenario, Neuquén")
        self.assertEqual(expand_province_code("Yerba Buena, TM"), "Yerba Buena, Tucumán")
        self.assertEqual(expand_province_code("Perico, JY"), "Perico, Jujuy")
        self.assertEqual(expand_province_code("Rosario, Santa Fe"), "Rosario, Santa Fe")
        self.assertEqual(expand_province_code("Pilar, XX"), "Pilar, XX")

    async def test_a_capital_with_its_code_resolves_without_nominatim(self):
        with mock.patch("normalization.geo.db.get_geocode_cache") as cache, \
             mock.patch("normalization.geo._geocode_nominatim") as nominatim:
            self.assertEqual(await geocode_location("Neuquén, NQ"), NEUQUEN)
            self.assertEqual(await geocode_location("San Miguel de Tucumán, TM"),
                             KNOWN_LOCATIONS["san miguel de tucuman"])
            cache.assert_not_called()
            nominatim.assert_not_called()

    async def test_towns_nominatim_misses_are_known(self):
        # Checked against Nominatim on 2026-12-10: it put Centenario 90 km
        # west and found none of the others.
        with mock.patch("normalization.geo._geocode_nominatim") as nominatim:
            self.assertEqual(await geocode_location("Centenario, NQ"), (-38.8292, -68.1311))
            for text in ("Plottier, NQ", "Villa Santos Tesei, BA", "Villa Gobernador Udaondo, BA",
                         "José León Suárez Norte, BA"):
                with self.subTest(text=text):
                    self.assertIsNotNone(await geocode_location(text))
            nominatim.assert_not_called()

    async def test_nominatim_gets_the_province_and_the_abbreviations_spelled_out(self):
        towns = {
            "Yerba Buena, TM": "yerba buena tucuman",
            "Lules, TM": "lules tucuman",
            "Perico, JY": "perico jujuy",
            "Cutral Có, NQ": "cutral co neuquen",
            "Dr Manuel Belgrano, JY": "doctor manuel belgrano jujuy",
            "Ing. Pablo Nogués, BA": "ingeniero pablo nogues buenos aires",
        }
        for text, query in towns.items():
            with self.subTest(text=text), \
                 mock.patch("normalization.geo.GEOCODING_ENABLED", True), \
                 mock.patch("normalization.geo.db.get_geocode_cache", return_value=None) as cache, \
                 mock.patch("normalization.geo.db.has_fresh_geocode_failure", return_value=False), \
                 mock.patch("normalization.geo.db.set_geocode_cache") as store, \
                 mock.patch("normalization.geo._geocode_nominatim", return_value=(-30.0, -60.0)) as nominatim:
                self.assertEqual(await geocode_location(text), (-30.0, -60.0))
                nominatim.assert_called_once_with(query)
                store.assert_called_once_with(query, -30.0, -60.0, "nominatim")
                self.assertEqual(cache.call_args_list[-1].args[0], query)

    async def test_what_the_cache_holds_under_the_old_text_is_used(self):
        async def cache(query):
            return (-34.53, -58.58) if query == "san andres ba" else None
        with mock.patch("normalization.geo.db.get_geocode_cache", side_effect=cache), \
             mock.patch("normalization.geo._geocode_nominatim") as nominatim:
            self.assertEqual(await geocode_location("San Andrés, BA"), (-34.53, -58.58))
            nominatim.assert_not_called()


class NotAPlaceTests(unittest.TestCase):
    def test_titles_of_parts_are_not_places(self):
        for text in ("SE VA POR 3.500 FIAT PALIO 1.6 FINANCIACIÓN DISPONIBLE",
                     "Bandeja Porta malacate defensa Ford bronco",
                     "Bisagra de capot Peugeot 308/408",
                     "Hot wheels Mini Challenge Morris Mini Cooper Bordo Nro 1 Edition 2011",
                     "Nissan versa March 1.6 soporte de motor p516",
                     "🟢OPORTUNIDAD VENDO FORD FIESTA 99 DIESEL 1.7 MOTOR ENDURA FUNCIONANDO EN MARCHA",
                     "Recién publicado"):
            with self.subTest(text=text):
                self.assertTrue(is_not_a_place(text))
                self.assertIsNone(clean_location_text(text))

    def test_places_stay(self):
        for text in ("Mercedes, BA", "Mercedes - Buenos Aires", "Centenario, NQ", "Villa Santos Tesei, BA",
                     "Ciudad de Buenos Aires, CF", "Ramos Mejía, BA", "Necochea - Bs.As. Costa Atlántica",
                     "Victoria, BA", "Florida, BA", "Capital, Mendoza"):
            with self.subTest(text=text):
                self.assertFalse(is_not_a_place(text))


class BackfillAreaTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_facebook_listing_without_a_place_gets_its_targets_area(self):
        targets = [
            {"source": "facebook", "make": "Ford", "model": "Ka", "query": {"origin_lat": -38.95, "origin_lon": -68.2}},
            {"source": "facebook", "make": "Fiat", "model": "Palio", "query": {}},
        ]
        areas = target_areas(targets)
        rows = [
            {"id": 1, "source": "facebook", "make": "Ford", "model": "Ka", "location_text": None},
            {"id": 2, "source": "facebook", "make": "Fiat", "model": "Palio",
             "location_text": "Bisagra de capot Peugeot 308/408"},
            {"id": 3, "source": "facebook", "make": "Jeep", "model": "Renegade", "location_text": None},
            {"id": 4, "source": "gruporandazzo", "make": "Ford", "model": "Ka", "location_text": None},
        ]
        counts = Counter()
        updates = await plan(rows, _no_geocode, counts, areas=areas)
        self.assertEqual({lid: (coords, clear) for lid, coords, clear in updates}, {
            1: (NEUQUEN, False),
            2: (CABA, True),        # a title: the text goes, the area places it
        })                          # 3 has no target, 4 no area
        self.assertEqual(counts[("facebook", "zona del target")], 2)
        self.assertEqual(counts[("facebook", "sin ubicar")], 1)


if __name__ == "__main__":
    unittest.main()
