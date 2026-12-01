from __future__ import annotations

import json
import unittest
from collections import Counter
from datetime import datetime, timedelta, timezone

from tools.backfill_geo import plan

CABA = (-34.6037, -58.3816)
ROSARIO = (-32.9442, -60.6505)


async def fake_geocode(place: str):
    return {"Ciudad de Buenos Aires, CF": CABA, "Rosario, Santa Fe": ROSARIO,
            "Necochea, Buenos Aires": (-38.5545, -58.7396)}.get(place)


def row(lid, source, text):
    return {"id": lid, "source": source, "location_text": text}


class BackfillGeoTests(unittest.IsolatedAsyncioTestCase):
    async def test_plan(self):
        counts = Counter()
        rows = [
            row(1, "facebook", "Ciudad de Buenos Aires, CF"),
            row(2, "facebook", "Recién publicado"),
            row(3, "facebook", "2017 Ford mondeo 2.0 titanium ecoboot at 240cv"),
            row(4, "mercadolibre", "Necochea - Bs.As. Costa Atlántica"),
            row(5, "rosariogarage", None),
            row(6, "gruporandazzo", None),
            row(7, "mercadolibre", "Villa Inventada - Buenos Aires Interior"),
        ]
        updates = await plan(rows, fake_geocode, counts)
        self.assertEqual({lid: (coords, clear) for lid, coords, clear in updates}, {
            1: (CABA, False),
            2: (None, True),            # not a place: the text goes, nothing to place
            3: (None, True),
            4: ((-38.5545, -58.7396), False),
            5: (ROSARIO, False),        # the source's default town, coordinates only
        })                              # 6 and 7 stay as they are
        self.assertEqual(counts[("facebook", "texto descartado")], 2)
        self.assertEqual(counts[("gruporandazzo", "sin ubicar")], 1)
        self.assertEqual(counts[("mercadolibre", "ubicada")], 1)


class GeoCoverageCheckTests(unittest.TestCase):
    def test_alerts_only_on_sources_below_the_coverage_with_enough_listings(self):
        from tools.platform_health import geo_check
        rows = [
            {"source": "facebook", "total": 1000, "located": 700},
            {"source": "kavak", "total": 450, "located": 450},
            {"source": "gruporandazzo", "total": 274, "located": 0},      # known gap
            {"source": "v6", "total": 10, "located": 0},                  # too few to judge
        ]
        message = geo_check(rows)
        self.assertIn("facebook 70 % (700/1000)", message)
        self.assertNotIn("kavak", message)
        self.assertNotIn("gruporandazzo", message)
        self.assertNotIn("v6", message)
        self.assertIsNone(geo_check([rows[1]]))


class FakeCursor:
    def __init__(self, rows):
        self.rows = rows

    async def fetchall(self):
        return self.rows


class FakeConnection:
    def __init__(self, rows):
        self.rows, self.queries = rows, []

    async def execute(self, sql, params=None):
        self.queries.append(sql)
        return FakeCursor(self.rows)


class GeoCountCacheTests(unittest.IsolatedAsyncioTestCase):
    """The full count of active listings runs every GEO_EVERY, not every five minutes."""

    ROWS = [{"source": "facebook", "total": 1000, "located": 700}]

    def setUp(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        self.dir = TemporaryDirectory()
        self.path = Path(self.dir.name) / "geo.json"
        self.now = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)

    def tearDown(self):
        self.dir.cleanup()

    async def test_counts_once_and_reuses_the_count_until_it_is_six_hours_old(self):
        from tools.platform_health import GEO_EVERY, geo_check, geo_rows
        cx = FakeConnection(self.ROWS)
        first = await geo_rows(cx, self.now, self.path)
        self.assertEqual(len(cx.queries), 1)
        # Five minutes later and just before the limit: same rows, no query.
        for later in (timedelta(minutes=5), GEO_EVERY - timedelta(seconds=1)):
            self.assertEqual(await geo_rows(cx, self.now + later, self.path), first)
        self.assertEqual(len(cx.queries), 1)
        # The alert reads the kept rows exactly as it read the fresh ones.
        self.assertEqual(geo_check(await geo_rows(cx, self.now + timedelta(hours=1), self.path)),
                         geo_check(self.ROWS))
        await geo_rows(cx, self.now + GEO_EVERY, self.path)
        self.assertEqual(len(cx.queries), 2)

    async def test_a_recovery_shows_up_at_the_next_count(self):
        from tools.platform_health import GEO_EVERY, geo_check, geo_rows
        cx = FakeConnection(self.ROWS)
        self.assertIsNotNone(geo_check(await geo_rows(cx, self.now, self.path)))
        cx.rows = [{"source": "facebook", "total": 1000, "located": 950}]
        self.assertIsNone(geo_check(await geo_rows(cx, self.now + GEO_EVERY, self.path)))

    async def test_a_missing_broken_or_future_file_counts_again(self):
        from tools.platform_health import geo_rows
        cx = FakeConnection(self.ROWS)
        self.path.write_text("{not json", encoding="utf-8")
        await geo_rows(cx, self.now, self.path)
        self.path.write_text(json.dumps({"at": (self.now + timedelta(hours=1)).isoformat(),
                                         "rows": self.ROWS}), encoding="utf-8")
        await geo_rows(cx, self.now, self.path)    # clock went back: don't trust it
        self.assertEqual(len(cx.queries), 2)

    async def test_a_dry_run_counts_without_keeping(self):
        from tools.platform_health import geo_rows
        cx = FakeConnection(self.ROWS)
        await geo_rows(cx, self.now, self.path, keep=False)
        self.assertFalse(self.path.exists())
        await geo_rows(cx, self.now, self.path, keep=False)
        self.assertEqual(len(cx.queries), 2)

    async def test_an_unwritable_file_does_not_break_the_check(self):
        from tools.platform_health import geo_rows
        cx = FakeConnection(self.ROWS)
        self.path.mkdir()                          # a directory where the file goes
        self.assertEqual(await geo_rows(cx, self.now, self.path), self.ROWS)


if __name__ == "__main__":
    unittest.main()
