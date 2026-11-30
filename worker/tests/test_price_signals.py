"""«¿Por qué a este precio?» (spec 2026-11-27 §5.3): the signals of a listing's text and their effects."""
from __future__ import annotations

from intelligence import price_signals as ps
from intelligence import fair_value as fv
from pipeline.fair_value import model_gaps


def llm(claims: dict, quotes: dict) -> dict:
    return {"source": "llm", "v": 3, "claims": claims,
            "evidence": [{"field": f, "quote": q} for f, q in quotes.items()]}


def test_rough_reading_without_an_ai_read():
    assert ps.signals(None, "Gol Trend", "Detalles de chapa en el paragolpes. Urgente, me voy del país.") == {"damage", "urgent"}
    assert ps.signals(None, "Gol", "Service oficial al día. Tiene GNC de 5ta.") == {"service", "gnc"}
    assert ps.signals(None, "Gol", "Sin choques, sin GNC, no es urgente.") == set()
    assert ps.signals(None, "Gol", "") == {"none"}


def test_ai_claims_win_over_the_words():
    facts = llm({"urgent_sale": False, "gnc": True, "defects": [{"type": "chapa", "where": None, "quote": "un bollo"}]},
                {"urgent_sale": "sin apuro", "gnc": "tiene equipo", "defects": "un bollo"})
    assert ps.signals(facts, "Gol", "Tiene equipo, sin apuro, urgente si pagás hoy. Tiene un bollo.") == {"damage", "gnc"}


def test_effects_are_points_against_all_and_need_the_minimum():
    rows = [({"urgent"}, 12.0)] * 30 + [(set(), 1.0)] * 60 + [({"gnc"}, 5.0)] * 10
    out = ps.effects(rows, min_n=30)
    assert out["n"] == 100 and out["median"] == 1.0
    assert out["signals"]["urgent"] == {"n": 30, "median": 12.0, "vs_all": 11.0}
    assert out["signals"]["gnc"] == {"n": 10}            # under the minimum: no effect told


def test_merge_overall_keeps_general_and_by_model():
    per = {"vw|gol": [({"damage"}, 4.0)] * 30 + [(set(), 0.0)] * 30, "ford|ka": []}
    out = ps.merge_overall(per, min_n=30)
    assert out["general"]["signals"]["damage"]["vs_all"] == 2.0
    assert list(out["by_model"]) == ["vw|gol"] and out["v"] == 1


def test_model_gaps_reads_d_from_the_curve():
    curve = fv.Curve(make="vw", model="gol", years={2018: {"a": 9.21034, "n": 100, "km": None}}, trims={},
                     transmissions={}, km_slope=0.0, resid={"q25": -0.1, "q75": 0.1}, n=100)
    rows = [{"id": 1, "year": 2018, "price_usd": 9_000}, {"id": 2, "year": 2017, "price_usd": 9_000}]
    gaps = model_gaps(rows, curve, {1: {"title": "Gol", "description": "Vendo urgente por viaje."}})
    assert len(gaps) == 1 and gaps[0][0] == {"urgent"} and round(gaps[0][1]) == 10


def test_the_shared_cases_give_the_same_signals_as_the_web():
    """tests/fixtures/price_why/signals.json is read by web/lib/price-why.test.ts too."""
    import json
    from pathlib import Path

    from intelligence.price_signals import signals as read
    cases = json.loads((Path(__file__).parent / "fixtures" / "price_why" / "signals.json").read_text("utf-8"))["cases"]
    shared = {"damage", "pending", "urgent", "gnc"}
    wrong = [(case["name"], sorted(got), case["signals"]) for case in cases
             if (got := read(case.get("facts"), "", case["description"]) & shared) != set(case["signals"])]
    assert wrong == []
