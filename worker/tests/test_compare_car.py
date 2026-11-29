"""tools/compare_car: the comparison of one car against similar listings (E4a). Pure pieces, the text, and the
in-the-moment reading with a simulated provider (nothing is called, nothing is stored). The database layer is
at the bottom, marked `db`."""
from __future__ import annotations

import asyncio
import re
import unicodedata
from datetime import date
from types import SimpleNamespace

import pytest

from intelligence import copy
from tools import compare_car as cc

RATE = 1_000.0
FX = {"rate": RATE, "kind": "blue", "date": "2026-11-27"}


def fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")


FORBIDDEN = re.compile(r"\b(" + "|".join(re.escape(fold(t)) for t in copy.FORBIDDEN_TERMS) + r")\b")


def llm_facts(claims: dict, evidence: list[tuple[str, str]], v: int = 2) -> dict:
    return {"source": "llm", "v": v, "claims": claims, "evidence": [{"field": f, "quote": q} for f, q in evidence]}


def row(i: int, usd=12_000, *, km=95_000, trim="XEI", year=2018, facts=None, description="Muy buen auto, papeles al día.",
        source="mercadolibre", currency="USD", price=None, **extra) -> dict:
    r = {"id": i, "source": source, "url": f"https://x.test/{i}", "title": "Corolla", "description": description,
         "description_facts": facts, "trim": trim, "year": year, "mileage_km": km + i if km is not None else None,   # distinct km: not the same car
          "price": price or usd,
         "currency": currency, "attributes": {}}
    r.update(extra)
    return r


def car(**kw) -> cc.Car:
    base = dict(id=1, source="autocosmos", url="https://x.test/1", title="Corolla XEI", make="Toyota", model="Corolla",
                trim="XEI", year=2018, km=95_000, price=21_500_000.0, currency="ARS", usd=None, photos=12,
                description="Excelente unidad.")
    base.update(kw)
    return cc.Car(**base)


# --- numbers --------------------------------------------------------------------

def test_pesos_use_todays_rate_not_the_stored_usd():
    assert cc.price_usd_today(21_500_000, "ARS", 1_700) == pytest.approx(12_647.06, abs=0.01)
    assert cc.price_usd_today(12_000, "USD", 1_700) == 12_000
    assert cc.price_usd_today(21_500_000, "ARS", None) is None          # no rate, no USD
    assert cc.price_usd_today(None, "USD", 1_700) is None
    assert cc.price_usd_today(0, "USD", 1_700) is None
    assert cc.price_usd_today(100, "EUR", 1_700) is None


def test_diff_pct_is_positive_when_cheaper():
    assert cc.diff_pct(9_000, 10_000) == pytest.approx(10.0)
    assert cc.diff_pct(11_000, 10_000) == pytest.approx(-10.0)
    assert cc.diff_pct(None, 10_000) is None and cc.diff_pct(9_000, None) is None and cc.diff_pct(9_000, 0) is None


def test_km_band_is_the_panels():
    assert cc.km_band(95_000) == 19_000
    assert cc.km_band(40_000) == 15_000
    assert cc.km_band(None) is None and cc.km_band(0) is None


# --- the cascade ----------------------------------------------------------------

def peers_from(rows, rate=RATE):
    return cc.pool_filter(rows, rate)[0]


def test_cascade_prefers_same_trim_with_similar_km():
    rows = [row(i, km=95_000 + i * 1_000) for i in range(10, 16)] + [row(30 + i, trim="SEG", km=96_000) for i in range(6)]
    basis, group = cc.choose_group("XEI", 95_000, peers_from(rows))
    assert basis == "version_km" and len(group) == 6 and all(p.trim == "xei" for p in group)


def test_cascade_drops_the_trim_when_few_and_the_km_when_few_again():
    rows = [row(i, trim="XEI", km=95_000) for i in range(3)] + [row(10 + i, trim="SEG", km=100_000) for i in range(4)]
    basis, group = cc.choose_group("XEI", 95_000, peers_from(rows))
    assert basis == "km" and len(group) == 7
    far = [row(i, km=200_000 + i) for i in range(6)]
    basis, group = cc.choose_group("XEI", 95_000, peers_from(far))
    assert basis == "model" and len(group) == 6


def test_cascade_without_km_or_trim_goes_to_the_model():
    rows = [row(i) for i in range(8)]
    assert cc.choose_group("XEI", None, peers_from(rows))[0] == "model"
    assert cc.choose_group(None, 95_000, peers_from(rows))[0] == "km"      # no trim: the trim level is skipped
    nokm = [row(i, km=None) for i in range(8)]
    assert cc.choose_group("XEI", 95_000, peers_from(nokm))[0] == "model"  # a listing without km is not «parecido en km»


def test_pool_filter_leaves_out_what_the_panel_and_comparables_leave_out():
    rows = [row(1, 10_000), row(2, 11_000), row(3, 12_000), row(4, 13_000),
            row(5, source="directo"), row(6, attributes={"_not_vehicle": True}),
            row(7, 500),                                                    # an anticipo: under 35 % of the p75
            row(8, currency="ARS", price=15_000_000, usd=None)]
    peers, dropped = cc.pool_filter(rows, RATE)
    assert sorted(p.id for p in peers) == [1, 2, 3, 4, 8]
    assert dropped == {"directo": 1, "no_vehiculo": 1, "mismo_auto": 0, "sin_usd": 0, "precio_bajo": 1}
    assert next(p for p in peers if p.id == 8).usd == 15_000          # pesos at today's rate, not the stored price_usd
    assert cc.pool_filter([row(8, currency="ARS", price=15_000_000)], None) == ([], {
        "directo": 0, "no_vehiculo": 0, "mismo_auto": 0, "sin_usd": 1, "precio_bajo": 0})


# --- declared state -------------------------------------------------------------

def test_state_from_facts_needs_a_citation():
    f = llm_facts({"damage_mentioned": True, "damage_details": "detalles de chapa"},
                  [("damage_mentioned", "detalles de chapa"), ("damage_details", "detalles de chapa")])
    assert cc.state_from_facts(f) == ("damage", "detalles de chapa")
    no_quote = llm_facts({"damage_mentioned": True}, [])
    assert cc.state_from_facts(no_quote)[0] == "clean"                       # no evidence, no claim


def test_denied_damage_is_not_damage():
    f = llm_facts({"damage_mentioned": False}, [("damage_mentioned", "sin choques")])
    assert cc.state_from_facts(f)[0] == "clean"


def test_pending_from_repairs_tires_vtv():
    f = llm_facts({"repairs": "falta cambiar el embrague"}, [("repairs", "falta cambiar el embrague")])
    assert cc.state_from_facts(f) == ("pending", "falta cambiar el embrague")
    g = llm_facts({"repairs": "cambio de distribución hecho"}, [("repairs", "cambio de distribución hecho")])
    assert cc.state_from_facts(g)[0] == "clean"
    v = llm_facts({"vtv_current": False}, [("vtv_current", "VTV vencida")])
    assert cc.state_from_facts(v) == ("pending", "VTV no vigente")
    assert cc.state_from_facts(llm_facts({"vtv_current": True}, [("vtv_current", "VTV vigente")]))[0] == "clean"


def test_a_future_defects_field_is_tolerated():
    f = {"source": "llm", "v": 3, "claims": {}, "evidence": [],
         "defects": [{"tipo": "chapa", "donde": "puerta", "cita": "raya en la puerta"}]}
    assert cc.state_from_facts(f) == ("damage", "raya en la puerta")
    g = {"source": "llm", "v": 3, "claims": {"defects": ["golpe en el paragolpes"]}, "evidence": []}
    assert cc.state_from_facts(g)[0] == "damage"
    assert cc.state_from_facts({"source": "llm", "v": 3, "claims": {}, "evidence": [], "defects": []})[0] == "clean"


def test_text_approximation_reads_words_and_respects_negations():
    assert cc.state_from_text("Gol", "Tiene un golpe en el paragolpes")[0] == "damage"
    assert cc.state_from_text("Gol", "Detalles de chapa y pintura")[0] == "damage"
    assert cc.state_from_text("Gol", "Sin choques ni detalles. Impecable")[0] == "clean"
    assert cc.state_from_text("Gol", "Nunca chocado, único dueño")[0] == "clean"
    assert cc.state_from_text("Gol", "Falta cambiar cubiertas")[0] == "pending"
    assert cc.state_from_text("Gol", "Pendiente de patentes")[0] == "pending"
    assert cc.state_from_text("Gol", "Service al día")[0] == "clean"
    assert cc.state_from_text("Gol granizado", "")[0] == "damage"           # the title counts


def test_classify_sources_and_empty_descriptions():
    f = llm_facts({}, [])
    assert cc.classify(f, "t", "") == ("clean", "llm", "")                    # read: no observations declared
    assert cc.classify(None, "t", None) == ("none", "none", "")
    assert cc.classify(None, "t", "  ") == ("none", "none", "")
    assert cc.classify(None, "t", "ok") == ("none", "none", "")               # too short to say anything
    assert cc.classify({"source": "rules", "v": 2}, "t", "Tiene un golpe en la puerta")[:2] == ("damage", "text")
    assert cc.classify({"source": "llm", "v": 1}, "t", "Buen auto, todo al día")[:2] == ("clean", "text")  # v1 has no claims
    assert cc.has_description("Page text that is long enough") and not cc.has_description("x")


def test_page_noise_is_not_description():
    noise = "ok\nVer más\nPrecio con choque y granizo en otro aviso"
    assert cc.state_from_text("t", noise)[0] == "clean"


# --- stats and the text ---------------------------------------------------------

def group_of(prices_groups):
    return [cc.Peer(id=i, source="s", url=f"u{i}", year=2018, km=95_000, price=p, currency="USD", usd=p, group=g, how="llm")
            for i, (p, g) in enumerate(prices_groups)]


def test_stats_split_by_declared_state():
    g = group_of([(12_000, "clean"), (12_500, "clean"), (13_000, "none"), (13_500, "clean"), (14_000, "clean"),
                  (9_000, "damage"), (9_500, "pending")])
    s = cc.stats(12_000, g)
    assert s["n"] == 7 and s["median"] == 12_500
    assert (s["declaring_n"], s["without_n"]) == (2, 5)
    assert s["without_median"] == 13_000 and s["declaring_median"] == 9_250
    assert s["diff_pct"] == pytest.approx(4.0)
    assert s["counts"] == {"damage": 1, "pending": 1, "clean": 4, "none": 1}


def test_stats_under_five_have_no_percentage():
    s = cc.stats(12_000, group_of([(12_000, "clean")] * 4))
    assert s["diff_pct"] is None and s["median"] == 12_000
    empty = cc.stats(12_000, [])
    assert empty["n"] == 0 and empty["median"] is None and empty["without_median"] is None


def comparison(rows, car_=None, fx=FX, **kw) -> cc.Comparison:
    return cc.build(car_ or car(), rows, fx, **kw)


def pasted(c) -> str:
    return cc.paste_text(c)


def test_full_text_has_the_expected_shape_and_no_forbidden_words():
    clean = [row(i, 13_000 + i * 50, facts=llm_facts({}, [])) for i in range(1, 9)]
    declaring = [row(20 + i, 10_500, facts=llm_facts({"damage_mentioned": True, "damage_details": "golpe en puerta"},
                                                      [("damage_mentioned", "golpe en puerta"),
                                                       ("damage_details", "golpe en puerta")])) for i in range(3)]
    c = comparison(clean + declaring, car(price=21_500_000.0, currency="ARS"), demand={"model": 5, "fits": 4, "zone": 3, "active_zone": 0})
    text = pasted(c)
    lines = text.split("\n")
    assert lines[0] == "Toyota Corolla XEI 2018 · 95.000 km · $ 21.500.000 (USD 21.500 al dólar de hoy)"
    assert lines[1].startswith("11 parecidos (misma versión, año ±1, km parecidos) · mediana USD 13.")
    assert "está" in lines[1] and "%" in lines[1]
    assert lines[2].startswith("Estado declarado: 3 de 11 declaran detalles o algo pendiente; sin ellos la mediana es USD 13.")
    assert "(8 avisos)" in lines[2] and "los que declaran, USD 10.500" in lines[2]
    assert lines[3] == "Su aviso: 12 fotos · km cargados · la descripción no menciona el estado" or "habla del estado" in lines[3]
    assert lines[4] == ("Compradores (últimos 90 días): 5 búsquedas del modelo; a 3 les entra en año, precio y km en la zona del aviso; "
                         "activas hoy en la zona: ninguna")
    assert not FORBIDDEN.findall(fold(render_all(c)))


def render_all(c) -> str:
    return cc.render(c)


def test_few_peers_say_pocos_comparables_and_give_no_percentage():
    c = comparison([row(i, 13_000, facts=llm_facts({}, [])) for i in range(1, 4)])
    t = pasted(c)
    assert t.split("\n")[1].startswith("Pocos comparables (3; todo el modelo, año ±1)")
    assert "%" not in t.split("\n")[1] and "abajo" not in t.split("\n")[1]


def test_no_peers_at_all():
    c = comparison([])
    t = pasted(c)
    assert "Sin parecidos para comparar." in t
    assert "Estado declarado" not in t
    assert cc.as_json(c)["n"] == 0


def test_car_without_usd_has_no_percentage_but_says_why():
    rows = [row(i, 13_000, facts=llm_facts({}, [])) for i in range(1, 9)]
    c = comparison(rows, car(currency="ARS", price=21_500_000.0), fx=None)
    assert c.car.usd is None and c.n == 8                                    # the USD peers still count
    assert "sin cotización del dólar" in pasted(c).split("\n")[0]
    assert "sin precio en dólares" in pasted(c).split("\n")[1] and "%" not in pasted(c).split("\n")[1]
    pesos = [row(i, currency="ARS", price=15_000_000 + i) for i in range(1, 9)]
    assert comparison(pesos, car(), fx=None).n == 0                         # peers in pesos cannot be converted
    c3 = comparison(rows, car(currency=None, price=None))
    assert "sin precio" in pasted(c3).split("\n")[0] and "sin precio en dólares" in pasted(c3).split("\n")[1]


def test_car_without_km_and_without_description():
    rows = [row(i, 13_000 + i, facts=llm_facts({}, [])) for i in range(1, 9)]
    c = comparison(rows, car(km=None, description=None, photos=0, currency="USD", price=12_000.0))
    lines = pasted(c).split("\n")
    assert "sin km cargados" in lines[0] and "USD 12.000" in lines[0]
    assert "el aviso no tiene km" in lines[1]
    assert lines[3] == "Su aviso: sin fotos · sin km cargados · sin descripción"
    one = comparison(rows, car(photos=1, currency="USD", price=12_000.0))
    assert "1 foto ·" in pasted(one)


def test_own_listing_never_asserts_the_state():
    damaged = comparison([], car(description="Tiene un golpe en la puerta", currency="USD", price=1.0))
    assert "declara detalles" in pasted(damaged)
    pending = comparison([], car(description="Falta cambiar el embrague", currency="USD", price=1.0))
    assert "declara algo pendiente" in pasted(pending)
    talks = comparison([], car(description="Impecable, todo al día", currency="USD", price=1.0))
    assert "habla del estado y no declara detalles" in pasted(talks)
    for c in (damaged, pending, talks, comparison([row(i, 13_000) for i in range(8)])):
        assert not re.search(r"impecable|buen estado|sin detalles", fold(pasted(c)).replace("no declara detalles", ""))


def test_nobody_declares_and_the_approximation_is_marked():
    rows = [row(i, 13_000 + i) for i in range(1, 9)]
    t = pasted(comparison(rows))
    assert "Estado declarado: ninguno de los 8 declara detalles o algo pendiente" in t
    assert "aproximado por texto" in t
    llm = pasted(comparison([row(i, 13_000 + i, facts=llm_facts({}, [])) for i in range(1, 9)]))
    assert "aproximado" not in llm


def test_few_without_declaring_are_not_a_median():
    rows = [row(i, 13_000, facts=llm_facts({"damage_mentioned": True}, [("damage_mentioned", "golpe en la puerta")]))
            for i in range(1, 7)] + [row(20, 13_500, facts=llm_facts({}, []))]
    t = pasted(comparison(rows))
    assert "6 de 7 declaran" in t and "pocos para comparar" in t


# --- buyers ---------------------------------------------------------------------

def test_demand_never_shows_a_count_under_three_people():
    assert cc._level({"searches": 5, "people": 2}) == "few"
    assert cc._level({"searches": 4, "people": 3}) == 4
    assert cc._level({"searches": 0, "people": 0}) == 0
    assert cc._level(None) is None
    H = "Compradores (últimos 90 días): "
    assert cc.demand_line({"model": "few", "fits": "few", "zone": "few", "active_zone": "few"}) ==         H + ("pocas búsquedas del modelo; a pocas les entra en año, precio y km en la zona del aviso; "
             "activas hoy en la zona: pocas")
    assert cc.demand_line({"model": 0, "fits": 0, "zone": 0, "active_zone": 0}) ==         H + "ninguna búsqueda del modelo"
    assert cc.demand_line(None) is None


def test_demand_says_the_window_and_what_is_active_today():
    H = "Compradores (últimos 90 días): "
    # the real case: 35 searches in 90 days, 3 fit in the zone, none active today
    assert cc.demand_line({"model": 35, "fits": 12, "zone": 3, "active_zone": 0}) ==         H + ("35 búsquedas del modelo; a 3 les entra en año, precio y km en la zona del aviso; "
             "activas hoy en la zona: ninguna")
    assert cc.demand_line({"model": 35, "fits": 12, "zone": 3, "active_zone": 4}).endswith("activas hoy en la zona: 4")
    assert cc.demand_line({"model": 35, "fits": 12, "zone": 3, "active_zone": "few"}).endswith(
        "activas hoy en la zona: pocas")


def test_demand_without_a_zone_says_so():
    line = cc.demand_line({"model": 7, "fits": 4, "zone": None, "active_zone": None})
    assert line == ("Compradores (últimos 90 días): 7 búsquedas del modelo; a 4 les entra en año, precio y km; "
                    "sin zona: el aviso no tiene ubicación")
    assert "activas hoy" not in line


def test_same_car_in_two_sources_counts_once():
    a = row(1, 13_000, km=95_000, source="autocity", description=None)
    b = row(2, 13_000, km=95_000, source="mercadolibre")
    a["mileage_km"] = b["mileage_km"] = 95_000                        # identical year, km, price, currency
    keep, merged = cc.merge_same_car([a, b])
    assert merged == 1 and keep == [b]                               # the one with a description
    read = dict(a, description_facts=llm_facts({}, []))
    assert cc.merge_same_car([b, read])[0] == [read]                  # an LLM reading wins over a description
    tie = dict(b, id=0)
    assert [r["id"] for r in cc.merge_same_car([b, tie])[0]] == [0]  # then the lowest id
    # different price, year, currency or no km: not the same car
    other = [dict(b, id=3, price=13_100), dict(b, id=4, year=2019), dict(b, id=5, currency="ARS"),
             dict(b, id=6, mileage_km=None), dict(b, id=7, mileage_km=None)]
    assert cc.merge_same_car([b] + other) == ([b] + other, 0)


def test_the_merge_is_reported_and_leaves_the_group_honest():
    base = [row(i, 13_000 + i * 10, facts=llm_facts({}, [])) for i in range(1, 7)]
    twin = dict(base[0], id=99, source="autocity", mileage_km=base[0]["mileage_km"], description_facts=None)
    c = comparison(base + [twin])
    assert c.n == 6 and c.dropped["mismo_auto"] == 1 and all(p.id != 99 for p in c.peers)
    assert "1 (mismo auto en otra fuente)" in cc.render(c)
    assert cc.as_json(c)["dropped"]["mismo_auto"] == 1


def test_missing_demand_is_said():
    assert pasted(comparison([row(1)])).endswith("Compradores: sin dato en esta corrida")


# --- reading in the moment ------------------------------------------------------

class FakeProvider:
    """Answers with a ListingFacts-like object; counts calls; can fail on some titles."""

    def __init__(self, answers: dict[str, dict], fail: set[str] = frozenset()):
        self.answers, self.fail, self.calls = answers, set(fail), []

    async def extract_listing_facts(self, title: str, description: str):
        self.calls.append((title, description))
        if title in self.fail:
            raise RuntimeError("boom")
        data = self.answers.get(title, {})
        return SimpleNamespace(model_dump=lambda: {"evidence": data.get("evidence", []), **data.get("values", {})})


def test_read_now_reads_only_up_to_the_cap_and_grounds_the_answers():
    items = [{"key": i, "title": f"T{i}", "description": f"El auto tiene un golpe en la puerta {i}"} for i in range(5)]
    answers = {f"T{i}": {"values": {"damage_mentioned": True},
                         "evidence": [{"field": "damage_mentioned", "quote": f"un golpe en la puerta {i}"}]} for i in range(5)}
    provider = FakeProvider(answers)
    facts, made, failed = asyncio.run(cc.read_now(provider.extract_listing_facts, items, 3))
    assert (made, failed, len(provider.calls)) == (3, 0, 3)
    assert sorted(facts) == [0, 1, 2]
    assert all(f["in_memory"] for f in facts.values())
    assert cc.state_from_facts(facts[0])[0] == "damage"


def test_read_now_drops_an_invented_quote_and_survives_failures():
    items = [{"key": 1, "title": "A", "description": "Auto en perfecto funcionamiento hoy"},
             {"key": 2, "title": "B", "description": "Otro auto cualquiera de prueba"}]
    answers = {"A": {"values": {"damage_mentioned": True},
                     "evidence": [{"field": "damage_mentioned", "quote": "tiene un choque fuerte"}]}}   # not in the text
    provider = FakeProvider(answers, fail={"B"})
    facts, made, failed = asyncio.run(cc.read_now(provider.extract_listing_facts, items, 10))
    assert (made, failed) == (2, 1) and list(facts) == [1]
    assert cc.state_from_facts(facts[1])[0] == "clean"                       # invented citation: no claim


def test_read_now_with_zero_cap_reads_nothing():
    provider = FakeProvider({})
    facts, made, failed = asyncio.run(cc.read_now(provider.extract_listing_facts,
                                                  [{"key": 1, "title": "A", "description": "x" * 40}], 0))
    assert (facts, made, failed, provider.calls) == ({}, 0, 0, [])


def test_facts_read_now_replace_the_text_approximation():
    rows = [row(i, 13_000 + i, description="Tiene un golpe en la puerta") for i in range(1, 9)]
    now = {r["id"]: llm_facts({}, []) for r in rows[:4]}                       # read: nothing declared
    c = comparison(rows, facts_by_id=now)
    hows = sorted(p.how for p in c.peers)
    assert hows == ["llm_now"] * 4 + ["text"] * 4
    assert c.declaring_n == 4                                                  # the 4 not read stay on the rough reading


def test_the_review_list_says_the_source_of_each_state():
    rows = [row(i, 13_000 + i) for i in range(1, 9)]
    c = comparison(rows, facts_by_id={1: llm_facts({}, [])})
    c.reads = {"made": 1, "failed": 0, "stored": 0, "text": 7, "none": 0}
    out = cc.render(c)
    assert "Lecturas: 1 hechas ahora con IA (0 fallaron); 0 ya leídas; 7 por texto aproximado; 0 sin descripción." in out
    assert "(leído ahora)" in out and "(aprox.)" in out
    assert out.count("https://x.test/") >= 8
    assert "Dólar usado: blue $ 1.000 del 2026-11-27" in out
    assert not FORBIDDEN.findall(fold(out))


def test_fx_note_flags_old_or_missing_rates():
    assert "no hay cotización" in cc._fx_note(None)
    old = cc._fx_note({"rate": 1_000.0, "kind": "oficial", "date": "2026-11-10"}, today=date(2026, 11, 27))
    assert "hace 17 días" in old and "no hay blue" in old


def test_json_has_the_same_data():
    c = comparison([row(i, 13_000 + i, facts=llm_facts({}, [])) for i in range(1, 9)], demand={"model": 5, "fits": 4, "zone": 3})
    j = cc.as_json(c)
    assert j["n"] == 8 and j["basis"] == "version_km" and j["median_usd"] and len(j["peers"]) == 8
    assert j["text"] == pasted(c) and "description" not in j["car"]
    import json
    json.dumps(j, default=str)


def test_url_variants_try_the_bare_url():
    v = cc.url_variants("https://x.test/a/b/?utm=1#f")
    assert "https://x.test/a/b/?utm=1#f" in v and "https://x.test/a/b" in v and "https://x.test/a/b/" in v


def test_the_tool_source_has_no_forbidden_words():
    from pathlib import Path
    from test_intelligence_copy import string_literals
    for _, text in string_literals(Path(cc.__file__)):
        assert not FORBIDDEN.findall(fold(text)), text


# --- database layer (needs the local Postgres of the `db` marker; not run offline) ---

@pytest.mark.db
def test_pool_and_demand_against_a_real_database():
    from pgcase import requires_db  # noqa: F401  (the marker's skip reason lives there)
    pytest.skip("run with TEST_DATABASE_URL: python -m tools.test_db")


def test_v3_defects_classify_as_damage_with_their_quote():
    facts = {"source": "llm", "v": 3, "claims": {"defects": [
        {"type": "chapa", "where": "paragolpes", "quote": "Detalles de chapa a la vista"}]},
        "evidence": [{"field": "defects", "quote": "Detalles de chapa a la vista"}]}
    assert cc.classify(facts, "t", "Detalles de chapa a la vista")[:2] == ("damage", "llm")
