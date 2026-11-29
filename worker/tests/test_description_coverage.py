"""tools/description_coverage: the coverage and cost report of the description reads. Pure, synthetic rows."""
from __future__ import annotations

from tools import description_coverage as cov


def data(**kw) -> cov.Data:
    base = dict(cap=1500, llm_on=True, live_listings=14_630, live_described=12_712, live_read=473,
                dealer_described=40, dealer_read=40,
                windows=[cov.Window("24 horas", runs=1_000, failed=10, with_tokens=990, tokens_in=700_000,
                                    tokens_out=60_000),
                         cov.Window("7 días", runs=3_500, failed=20, with_tokens=2_000, tokens_in=1_000_000,
                                    tokens_out=100_000)])
    base.update(kw)
    return cov.Data(**base)


def test_cost_uses_the_two_prices_per_million_tokens():
    assert cov.cost(1_000_000, 0) == 0.10
    assert cov.cost(0, 1_000_000) == 0.50
    assert round(cov.cost(700_000, 60_000), 6) == 0.1


def test_cost_per_thousand_counts_only_runs_with_tokens():
    week = cov.Window("7 días", runs=3_500, with_tokens=2_000, tokens_in=1_000_000, tokens_out=100_000)
    assert round(cov.per_thousand(week), 4) == 0.075               # US$ 0,15 over 2.000 runs with tokens
    assert cov.per_thousand(cov.Window("24 horas", runs=50)) is None


def test_the_report_shows_coverage_windows_and_the_cost_of_the_rest():
    text = cov.render(data())
    assert "3,7 %" in text                                            # 473 / 12.712
    assert "100,0 %" in text                                          # the agencies
    assert "Faltan 12.239 avisos" in text
    assert "| 24 horas | 1.000 | 10 | 990 | 700.000 | 60.000 | US$ 0,1000 |" in text
    assert "| 7 días | 3.500 | 20 | 2.000 | 1.000.000 | 100.000 | US$ 0,1500 | US$ 0,0750 |" in text
    assert "12.239 que faltan cuesta unos US$ 0,9179" in text           # 12.239 x 0,075 / 1000
    assert "tope diario: 1.500" in text


def test_the_report_says_so_before_the_migration_and_without_a_ledger():
    before = cov.render(data(tokens_available=False, windows=[cov.Window("24 horas", runs=50),
                                                              cov.Window("7 días", runs=350)]))
    assert "migración `20270117120000`" in before and "| 24 horas | 50 | 0 | 0 | 0 | 0 | — | — |" in before
    missing = cov.render(data(available=False, windows=[]))
    assert "No existe `description_llm_runs`" in missing
    empty = cov.render(data(live_described=0, live_read=0, cap=None, llm_on=None))
    assert "—" in empty and "sin configurar" in empty and "sin dato" in empty


def test_no_tokens_yet_after_the_migration_is_explained():
    text = cov.render(data(windows=[cov.Window("24 horas", runs=50), cov.Window("7 días", runs=350)]))
    assert "Todavía no hay intentos con tokens guardados" in text
