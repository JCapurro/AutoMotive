"""Down payments published as the price must not anchor a model-year of the fair value curve."""
from intelligence import fair_value as fv

CFG = {"confirm_sources": ["mercadolibre"], "trusted_floor": {"ratio": 0.5, "min_n": 5}, "year_tol": 1}


def rows(year, price, n, source, start):
    return [{"id": start + i, "year": year, "price_usd": price, "source": source} for i in range(n)]


def test_untrusted_rows_far_below_the_trusted_median_are_left_out():
    pool = rows(2022, 13_000, 6, "mercadolibre", 0) + rows(2022, 4_500, 20, "facebook", 100)
    kept = fv.trusted_floor(pool, CFG)
    assert sorted({r["price_usd"] for r in kept}) == [13_000]


def test_a_cheap_untrusted_car_above_the_floor_stays():
    pool = rows(2022, 13_000, 6, "mercadolibre", 0) + rows(2022, 7_000, 3, "facebook", 100)
    assert len(fv.trusted_floor(pool, CFG)) == 9


def test_the_anchor_comes_from_the_neighbouring_years():
    pool = rows(2021, 12_000, 6, "mercadolibre", 0) + rows(2020, 4_000, 8, "facebook", 100)
    assert all(r["year"] == 2021 for r in fv.trusted_floor(pool, CFG))


def test_without_enough_trusted_rows_or_without_the_key_nothing_changes():
    pool = rows(2022, 13_000, 4, "mercadolibre", 0) + rows(2022, 4_500, 20, "facebook", 100)
    assert fv.trusted_floor(pool, CFG) == pool
    assert fv.trusted_floor(pool, {"confirm_sources": ["mercadolibre"]}) == pool
    assert fv.trusted_floor(pool, None) == pool
