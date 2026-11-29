"""tools/fx_report: the dólar-de-hoy measurement, over synthetic rows. Pure: no database, no network."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

from intelligence.comparables import PriceRef
from intelligence.config import IntelligenceConfig
from tools import fx_report as rep

NOW = datetime(2026, 11, 27, 15, 0, tzinfo=timezone.utc)
CFG = IntelligenceConfig()
GATE = {"enabled": False, "min_pct": 15, "min_n": 10}
RATE = 1_250.0          # today; the stored price_usd of the comparables were frozen at 1.000


def comp(price_usd=12_500.0, *, ars=True, trim="Titanium", transmission="manual", km=100_000, seller="private",
         inferred=False) -> rep.Comparable:
    return rep.Comparable(price=price_usd * 1_000 if ars else price_usd, currency="ARS" if ars else "USD",
                          price_usd=price_usd, mileage_km=km, trim=trim, transmission=transmission,
                          seller_type=seller, dealer_inferred=inferred)


def target(**kw) -> dict:
    row = dict(id=1, source="mercadolibre", title="Ford Fiesta Titanium 1.6 2017", make="Ford", model="Fiesta",
               trim="Titanium", year=2017, price=10_300.0, currency="USD", price_usd=10_300.0, mileage_km=112_000,
               transmission="manual", fuel="nafta", location_text="Vicente López", lat=-34.526, lon=-58.479,
               seller_type=None, images=["1.jpg"], attributes={}, description=None,
               published_at=NOW - timedelta(minutes=4), first_seen_at=NOW - timedelta(minutes=4),
               price_partial=False, probable_repost_of=None, enriched_at=None)
    row.update(kw)
    return row


def profile() -> dict:
    f = {"make": "Ford", "model": "Fiesta", "trims": ["Titanium"], "trim_strict": False, "year_min": 2016,
         "year_max": 2018, "price_max": 11_500, "currency": "USD", "km_max": 150_000, "transmission": "manual"}
    return {"id": 7, "filters": f, "preferences": {"km_target": 120_000, "price_target": 10_500,
                                                   "preferred_trims": ["Titanium"]},
            "origin_lat": -34.6037, "origin_lon": -58.3816, "radius_km": 60}


class PercentileTests(unittest.TestCase):
    def test_matches_postgres(self):
        self.assertEqual(rep.percentile_cont([3, 1, 2], 0.5), 2)
        self.assertEqual(rep.percentile_cont([1, 2, 3, 4], 0.5), 2.5)
        self.assertAlmostEqual(rep.percentile_cont([10, 20, 30, 40, 50], 0.75), 40)
        self.assertAlmostEqual(rep.percentile_cont([10, 20], 0.25), 12.5)
        self.assertIsNone(rep.percentile_cont([], 0.5))
        self.assertEqual(rep.percentile_cont([7], 0.9), 7)

    def test_round_half_up(self):
        self.assertEqual(rep.round_half_up(2.5), 3)
        self.assertEqual(rep.round_half_up(12.345, 2), 12.35)


class BuildRefTests(unittest.TestCase):
    def build(self, pool, *, today=False, min_n=5, floor=0.35, **kw):
        return rep.build_ref(pool, target(**kw), min_n=min_n, floor_of_p75=floor, rate=RATE, today=today)

    def test_frozen_uses_the_stored_price_usd(self):
        ref = self.build([comp() for _ in range(6)])
        self.assertEqual((ref.level_used, ref.n, ref.median), ("trim_transmission", 6, 12_500.0))
        self.assertAlmostEqual(ref.diff_pct, round((1 - 10_300 / 12_500) * 100, 2))
        self.assertEqual(ref.median_km, 100_000)

    def test_today_converts_the_pesos_not_the_dollars(self):
        pool = [comp() for _ in range(5)] + [comp(11_000.0, ars=False)]
        ref = self.build(pool, today=True)
        self.assertEqual(ref.n, 6)
        self.assertEqual(ref.median, 10_000.0)               # 12.500.000 / 1.250 five times, one ad in dollars
        self.assertEqual(ref.p75, 10_000.0)

    def test_today_moves_a_target_in_pesos_with_its_comparables(self):
        pool = [comp() for _ in range(6)]
        ars = dict(price=12_500_000.0, currency="ARS", price_usd=12_500.0)
        self.assertEqual(self.build(pool, **ars).diff_pct, 0.0)                 # 12.500 against 12.500
        self.assertEqual(self.build(pool, today=True, **ars).diff_pct, 0.0)     # 10.000 against 10.000

    def test_diff_sign_positive_is_cheaper(self):
        self.assertGreater(self.build([comp(14_000.0) for _ in range(6)]).diff_pct, 0)
        self.assertLess(self.build([comp(9_000.0) for _ in range(6)]).diff_pct, 0)

    def test_cascade_falls_to_transmission_then_model(self):
        pool = ([comp(trim="Titanium") for _ in range(2)] + [comp(trim="SE") for _ in range(4)]
                + [comp(trim="SE", transmission="automatico") for _ in range(3)])
        ref = self.build(pool)
        self.assertEqual((ref.level_used, ref.n), ("transmission", 6))
        ref = self.build(pool[:3] + pool[-3:])
        self.assertEqual((ref.level_used, ref.n), ("model", 6))

    def test_model_level_answers_with_a_small_n(self):
        ref = self.build([comp(), comp()])
        self.assertEqual((ref.level_used, ref.n), ("model", 2))

    def test_empty_pool_answers_n_zero(self):
        ref = self.build([])
        self.assertEqual((ref.level_used, ref.n, ref.median, ref.diff_pct), ("model", 0, None, None))

    def test_trim_is_case_insensitive_and_null_never_matches(self):
        self.assertEqual(self.build([comp(trim="TITANIUM") for _ in range(5)]).level_used, "trim_transmission")
        self.assertEqual(self.build([comp() for _ in range(5)], trim=None).level_used, "transmission")
        self.assertEqual(self.build([comp() for _ in range(5)], transmission=None).level_used, "model")

    def test_floor_leaves_out_down_payments(self):
        pool = [comp(12_000.0) for _ in range(6)] + [comp(1_000.0) for _ in range(2)]
        self.assertEqual(self.build(pool, floor=0.0).n, 8)
        ref = self.build(pool)                               # p75 12.000 x 0.35 = 4.200
        self.assertEqual((ref.n, ref.median), (6, 12_000.0))

    def test_by_seller(self):
        pool = ([comp(10_000.0, seller="dealer") for _ in range(2)] + [comp(12_000.0, seller="private") for _ in range(3)]
                + [comp(11_000.0, seller=None, inferred=True), comp(11_500.0, seller=None)])
        ref = self.build(pool)
        self.assertEqual((ref.n, ref.dealer_n, ref.private_n), (7, 3, 3))
        self.assertEqual(ref.dealer_median, 10_000.0)

    def test_no_make_or_model_is_none(self):
        self.assertIsNone(rep.build_ref([comp()], target(model=None), min_n=5, floor_of_p75=0.35))

    def test_prices_without_value_are_ignored(self):
        bad = rep.Comparable(None, "ARS", None, None, "Titanium", "manual", None, None)
        self.assertEqual(self.build([bad] + [comp() for _ in range(5)]).n, 5)


class SameRefTests(unittest.TestCase):
    A = PriceRef(n=10, level_used="model", median=10_000.0, diff_pct=5.0)

    def test_equal_and_tolerance(self):
        self.assertTrue(rep.same_ref(self.A, PriceRef(n=10, level_used="model", median=10_000.01, diff_pct=5.04))["all"])

    def test_each_field(self):
        got = rep.same_ref(self.A, PriceRef(n=11, level_used="transmission", median=10_100.0, diff_pct=4.0))
        self.assertEqual(got, {"median": False, "n": False, "level_used": False, "diff_pct": False, "all": False})

    def test_none(self):
        self.assertTrue(rep.same_ref(None, None)["all"])
        self.assertFalse(rep.same_ref(self.A, None)["all"])


def listing_pool_case(*, price=10_300.0, comps=8, level="high"):
    pool = [comp() for _ in range(comps)]
    listing = target(price=price, price_usd=price)
    frozen = rep.build_ref(pool, listing, min_n=5, floor_of_p75=0.35)
    match = {"id": 1, "search_profile_id": 7, "listing_id": 1, "updated_at": NOW, "level": level,
             "price_ref": frozen.to_json()}
    return rep.case_for(match, listing, profile(), pool, CFG, rate=RATE, floor_of_p75=0.35)


class LevelTests(unittest.TestCase):
    def test_level_of_uses_the_worker_scoring(self):
        ref = PriceRef(n=23, level_used="trim_transmission", median=11_200.0, p25=10_600.0, p75=11_900.0,
                       median_km=125_000.0, diff_pct=(1 - 10_300 / 11_200) * 100)
        self.assertEqual(rep.level_of(target(), profile(), ref, CFG, NOW, 1_000.0), ("high", 89))

    def test_excluded_when_the_price_looks_like_a_down_payment(self):
        ref = PriceRef(n=23, level_used="model", median=40_000.0, median_km=125_000.0, diff_pct=74.0)
        self.assertEqual(rep.level_of(target(), profile(), ref, CFG, NOW, 1_000.0), (rep.EXCLUDED, None))

    def test_not_a_match_is_excluded(self):
        self.assertEqual(rep.level_of(target(make="Fiat"), profile(), None, CFG, NOW, 1_000.0), (rep.EXCLUDED, None))

    def test_failure_is_none(self):
        with patch("tools.fx_report.assess", side_effect=ValueError("boom")):
            self.assertIsNone(rep.level_of(target(), profile(), None, CFG, NOW, 1_000.0))


class CaseTests(unittest.TestCase):
    def test_dollar_of_today_lowers_the_comparables_and_the_advantage(self):
        c = listing_pool_case()
        self.assertEqual(c.frozen.median, 12_500.0)
        self.assertEqual(c.today.median, 10_000.0)
        self.assertGreater(c.frozen.diff_pct, 15)
        self.assertLess(c.today.diff_pct, 0)
        self.assertEqual(c.level_frozen, "high")
        self.assertNotEqual(c.level_today, "high")
        self.assertTrue(c.scored)

    def test_scoring_on_the_stored_reference_matches_the_rebuilt_one_when_they_are_equal(self):
        c = listing_pool_case()
        self.assertEqual(c.level_stored_ref, c.level_frozen)

    def test_missing_profile_is_not_scored(self):
        pool = [comp() for _ in range(6)]
        c = rep.case_for({"id": 1, "listing_id": 1, "price_ref": None, "level": "good"}, target(), None, pool, CFG,
                         rate=RATE, floor_of_p75=0.35)
        self.assertFalse(c.scored)
        self.assertIsNotNone(c.frozen)


class AggregateTests(unittest.TestCase):
    def mk(self, frozen_d, today_d, *, lf="good", lt="good", cur="ARS", n=12, stored=None, level="good") -> rep.Case:
        def ref(d):
            return PriceRef(n=n, level_used="model", median=10_000.0, diff_pct=d)
        return rep.Case(match_id=1, listing_id=1, currency=cur, stored=stored or ref(frozen_d), frozen=ref(frozen_d),
                        today=ref(today_d), stored_level=level, level_stored_ref=lf, level_frozen=lf, level_today=lt)

    def test_parity_of_the_calculation_decides_and_drift_is_informative(self):
        off = PriceRef(n=1, level_used="model", median=1.0, diff_pct=1.0)
        cases = [self.mk(10, 12) for _ in range(20)]
        for c in cases:
            c.has_sql, c.sql_ref, c.age_hours = True, c.frozen, 5.0
        for c in cases[:10]:
            c.stored = off                                   # stored reference drifted: nothing to do with the tool
        p = rep.parity(cases)
        self.assertEqual(p["calc"]["ref_count"]["all"], 20)
        self.assertTrue(p["ok"])
        self.assertEqual(p["drift"]["ref_count"]["all"], 10)
        self.assertEqual(p["drift"]["median_hours"], 5.0)
        self.assertEqual(p["examples"], [])
        self.assertEqual(p["level_with_stored_ref"], 1.0)

    def test_parity_of_the_calculation_95_percent_and_examples(self):
        cases = [self.mk(10, 12) for _ in range(20)]
        for c in cases:
            c.has_sql, c.sql_ref = True, c.frozen
        cases[0].sql_ref = PriceRef(n=3, level_used="model", median=1.0)
        self.assertTrue(rep.parity(cases)["ok"])             # 19 of 20: the minimum passes
        for c in cases[:7]:
            c.sql_ref = PriceRef(n=3, level_used="model", median=1.0)
        p = rep.parity(cases)
        self.assertFalse(p["ok"])
        self.assertEqual(len(p["examples"]), 5)
        self.assertEqual(p["examples"][0]["sql"]["n"], 3)
        self.assertFalse(rep.parity([])["ok"])
        self.assertFalse(rep.parity([self.mk(10, 12)])["ok"])   # no SQL reference fetched

    def test_change_in_diff(self):
        out = rep.change_in_diff([self.mk(10, 14), self.mk(10, 10, cur="USD"), self.mk(20, 14)])
        self.assertEqual(out["all"]["n"], 3)
        self.assertAlmostEqual(out["all"]["mean"], (4 + 0 - 6) / 3)
        self.assertEqual(out["by_currency"]["USD"]["n"], 1)
        self.assertAlmostEqual(out["share_abs_ge"]["3"], 2 / 3)

    def test_change_in_diff_ignores_missing_diffs(self):
        c = self.mk(10, 12)
        c.today = PriceRef(n=0, level_used="model")
        self.assertEqual(rep.change_in_diff([c])["all"], {"n": 0})

    def test_level_changes_direction(self):
        out = rep.level_changes([("high", "good"), ("good", "high"), ("good", "good"), ("good", rep.EXCLUDED),
                                 (rep.EXCLUDED, "match"), ("high", "low"), (None, "good")])
        self.assertEqual((out["n"], out["changed"], out["up"], out["down"]), (6, 5, 1, 2))
        self.assertEqual((out["to_excluded"], out["from_excluded"]), (1, 1))
        self.assertEqual(out["moves"]["high>good"], 1)

    def test_gate_crossings(self):
        cases = [self.mk(20, 10), self.mk(20, 20), self.mk(10, 20), self.mk(20, 20, n=5), self.mk(5, 5)]
        g = rep.gate_crossings(cases, GATE)
        self.assertEqual((g["frozen"], g["today"], g["lose"], g["gain"]), (2, 2, 1, 1))

    def test_credible_needs_diff_and_n(self):
        self.assertTrue(rep.credible(PriceRef(n=10, level_used="model", median=1.0, diff_pct=15.0), GATE))
        self.assertFalse(rep.credible(PriceRef(n=9, level_used="model", median=1.0, diff_pct=40.0), GATE))
        self.assertFalse(rep.credible(PriceRef(n=10, level_used="model", median=1.0), GATE))
        self.assertFalse(rep.credible(None, GATE))

    def test_by_model(self):
        rows = ([{"make": "ford", "model": "fiesta", "price": 12_500_000.0, "currency": "ARS", "price_usd": 12_500.0}] * 3
                + [{"make": "ford", "model": "fiesta", "price": 9_000.0, "currency": "USD", "price_usd": 9_000.0}]
                + [{"make": "fiat", "model": "uno", "price": 5_000.0, "currency": "USD", "price_usd": 5_000.0}])
        out = rep.by_model(rows, RATE, [self.mk(10, 12)], {1: "ford fiesta"})
        self.assertEqual([m["model"] for m in out], ["ford fiesta", "fiat uno"])
        fiesta = out[0]
        self.assertEqual((fiesta["listings"], fiesta["ars_share"]), (4, 0.75))
        self.assertEqual((fiesta["median_stored"], fiesta["median_today"]), (12_500.0, 10_000.0))
        self.assertAlmostEqual(fiesta["gap_pct"], 25.0)
        self.assertEqual(fiesta["refs_n"], 1)
        self.assertIsNone(out[1]["ref_gap_pct"])

    def test_by_model_top_limit(self):
        rows = [{"make": "m", "model": str(i), "price": 1.0, "currency": "USD", "price_usd": 1.0} for i in range(30)]
        self.assertEqual(len(rep.by_model(rows, RATE, [], {})), 20)

    def test_opportunities(self):
        high = listing_pool_case(comps=12)                         # high with the stored dollar, not with today's
        steady = listing_pool_case(price=7_000.0, comps=12)           # still far below 10.000 today
        unscored = rep.Case(1, 1, "ARS", None, None, None, "high", None, None, None, scored=False)
        out = rep.opportunities([high, steady, unscored], GATE, notified=5, without_match=2)
        self.assertEqual((out["notified"], out["without_match"], out["evaluable"]), (5, 2, 2))
        self.assertEqual(out["still_frozen"], 2)
        self.assertEqual(out["lose"], 1)
        self.assertEqual(out["not_today"], 2 - out["still_today"])


def synthetic_data(*, matches=6, parity_ok=True, **kw) -> rep.Data:
    pool = [comp() for _ in range(8)]
    listing = target()
    frozen = rep.build_ref(pool, listing, min_n=5, floor_of_p75=0.35)
    stored = frozen.to_json()
    sql = frozen if parity_ok else PriceRef(n=1, level_used="model", median=1.0)
    rows = [{"id": i, "search_profile_id": 7, "listing_id": 1, "score": 90, "level": "high", "price_ref": stored,
             "updated_at": NOW - timedelta(hours=5)} for i in range(1, matches + 1)]
    return rep.Data(rate=RATE, rate_kind="blue", rate_date="2026-11-27", cfg=CFG, gate=GATE, floor_of_p75=0.35,
                    matches=rows, listings={1: {**listing, "timing_belt": None}}, profiles={7: profile()},
                    pools={1: pool}, sql_refs={1: sql}, now=NOW, opp_matches=rows[:2], opp_notified=3, opp_without_match=1,
                    opp_counts={"sent": 2, "digest": 1}, opp_status={1: "sent", 2: "digest"},
                    model_listings=[{"make": "ford", "model": "fiesta", "price": 12_500_000.0, "currency": "ARS",
                                     "price_usd": 12_500.0}], **kw)


class AnalyzeAndRenderTests(unittest.TestCase):
    def test_analyze(self):
        a = rep.analyze(synthetic_data())
        self.assertEqual(a["sample"]["evaluated"], 6)
        self.assertEqual(a["sample"]["listings"], 1)
        self.assertTrue(a["parity"]["ok"])
        self.assertEqual(a["parity"]["calc"]["n"], 6)
        self.assertEqual(a["parity"]["drift"]["median_hours"], 5.0)
        hi = a["opportunities"]
        self.assertEqual((hi["high_frozen"], hi["high_today"], hi["not_high_frozen"]), (2, 0, 0))
        self.assertEqual(hi["by_status"]["sent"]["high_frozen"], 1)
        self.assertEqual(a["change"]["levels"]["changed"], 6)
        self.assertEqual(a["change"]["levels"]["down"], 6)
        self.assertEqual(a["opportunities"]["evaluable"], 2)
        self.assertEqual(a["opportunities"]["notified"], 3)
        by = a["opportunities"]["by_status"]
        self.assertEqual((by["sent"]["notified"], by["sent"]["evaluable"]), (2, 1))
        self.assertEqual((by["digest"]["notified"], by["digest"]["evaluable"], by["digest"]["without_match"]), (1, 1, 0))
        self.assertEqual(a["models"][0]["model"], "ford fiesta")
        json.dumps(a, default=str)

    def test_render_has_every_section(self):
        text = rep.render(rep.analyze(synthetic_data()))
        for heading in ("## 1. Paridad", "## 2. Con el dólar de hoy", "### Cambio de nivel", "### Umbral de oportunidad",
                        "## 3. Por modelo", "## 4. Oportunidades avisadas en los últimos 14 días"):
            self.assertIn(heading, text)
        self.assertNotIn("SIN PARIDAD", text)
        self.assertIn("enviadas solas: 2, enviadas en un resumen: 1, total: 3", text)
        self.assertIn("| en un resumen (1 recalculadas) | siguen en nivel `high` (lo que hoy se avisa) | 1 | 0 |", text)
        self.assertIn("ya no son `high` ni siquiera con el dólar guardado", text)
        self.assertIn("### Deriva (informativa, sin umbral)", text)
        self.assertIn("mediana de 5,0 horas", text)
        self.assertIn("blue $1.250 (2026-11-27)", text)
        self.assertIn("no con los de aquel día", text)

    def test_low_parity_goes_first(self):
        text = rep.render(rep.analyze(synthetic_data(parity_ok=False)))
        self.assertTrue(text.startswith("**SIN PARIDAD"))
        self.assertIn("0,0 %", text.splitlines()[0])
        self.assertIn("Diferencias (hasta 5)", text)

    def test_empty_sample(self):
        data = synthetic_data()
        data.matches, data.opp_matches = [], []
        self.assertTrue(rep.render(rep.analyze(data)).startswith("**Sin muestra"))

    def test_matches_without_pool_are_skipped(self):
        data = synthetic_data()
        data.pools = {}
        self.assertEqual(rep.analyze(data)["sample"]["evaluated"], 0)


class MainTests(unittest.IsolatedAsyncioTestCase):
    async def run_main(self, argv, data):
        out = io.StringIO()
        with patch("tools.fx_report.db.open_pool", AsyncMock()), patch("tools.fx_report.db.close_pool", AsyncMock()), \
                patch("tools.fx_report.read", AsyncMock(return_value=data)) as read, redirect_stdout(out):
            code = await rep.main(argv)
        return code, out.getvalue(), read

    async def test_defaults_and_arguments(self):
        code, text, read = await self.run_main(["--sample", "50", "--model", "Toyota Corolla", "--since-days", "7"],
                                               synthetic_data())
        self.assertEqual(code, 0)
        self.assertIn("# Dólar de hoy", text)
        kw = read.await_args.kwargs
        self.assertEqual((kw["sample"], kw["model"], kw["since_days"]), (50, "Toyota Corolla", 7))
        _, _, read = await self.run_main([], synthetic_data())
        self.assertEqual((read.await_args.kwargs["sample"], read.await_args.kwargs["since_days"]), (2000, 14))

    async def test_json(self):
        code, text, _ = await self.run_main(["--json"], synthetic_data())
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(text)["quote"]["rate"], RATE)

    async def test_without_a_quote(self):
        code, text, _ = await self.run_main([], None)
        self.assertEqual(code, 1)
        self.assertIn("fx_rates", text)

    async def test_out_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dolar.md"
            await self.run_main(["--out", str(path)], synthetic_data())
            self.assertIn("## 1. Paridad", path.read_text(encoding="utf-8"))


class ReadOnlyTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_transaction_is_read_only(self):
        cx = AsyncMock()
        await rep.read_only(cx)
        self.assertEqual(cx.execute.await_args_list[0].args[0], "SET TRANSACTION READ ONLY")

    def test_every_statement_of_the_tool_only_reads(self):
        self.assertIn("'sent', 'digest'", rep._OPPS_SQL)
        for sql in (rep._SAMPLE_SQL, rep._POOL_SQL, rep._MODELS_SQL, rep._OPPS_SQL):
            self.assertNotRegex(sql.upper(), r"\b(INSERT|UPDATE|DELETE|TRUNCATE|ALTER|DROP|CREATE)\b")


if __name__ == "__main__":
    unittest.main()
