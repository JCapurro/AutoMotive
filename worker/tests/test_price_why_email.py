"""«¿Por qué a este precio?» in the opportunity email (spec 2026-11-27 §5.4)."""
from __future__ import annotations

from intelligence.copy import FORBIDDEN_TERMS
from intelligence.price_why import email_line
from notification_fixtures import LINKS, NOW, OPPORTUNITY, notification
from notifications import templates

GOL = {"title": "VW Gol Trend 2014", "make": "Volkswagen", "model": "Gol Trend"}


def test_the_line_names_what_the_ad_declares():
    assert email_line({**GOL, "description": "Detalles de chapa a la vista, papeles al día."}, 10.2) == \
        "10 % abajo de publicaciones comparables · el vendedor declara detalles"
    assert email_line({**GOL, "description": "Vendo urgente por viaje, impecable."}, 18) == \
        "18 % abajo de publicaciones comparables · el vendedor declara urgencia"


def test_without_a_reason_it_says_so():
    assert email_line({**GOL, "description": "Excelente estado, único dueño."}, 27.4) == "27 % abajo de publicaciones comparables · el aviso no dice por qué"
    assert email_line({**GOL, "description": None}, 15) == "15 % abajo de publicaciones comparables · el aviso no dice por qué"


def test_no_line_in_line_or_above_or_without_comparables():
    assert email_line({**GOL, "description": "Tiene un choque"}, 1.0) is None
    assert email_line({**GOL, "description": "Tiene un choque"}, -6) is None
    assert email_line({**GOL, "description": "Tiene un choque"}, None) is None


def test_v3_defects_name_the_type():
    facts = {"source": "llm", "v": 3,
             "claims": {"defects": [{"type": "pintura", "where": "capot", "quote": "detalle de pintura en el capot"}]},
             "evidence": [{"field": "defects", "quote": "detalle de pintura en el capot"}]}
    listing = {**GOL, "description": "Tiene un detalle de pintura en el capot.", "description_facts": facts}
    assert email_line(listing, 12) == "12 % abajo de publicaciones comparables · el vendedor declara detalles de pintura"


def test_the_email_shows_it_instead_of_the_plain_gap():
    n = notification("opportunity", {**OPPORTUNITY.payload, "price_why": "8 % abajo de publicaciones comparables · el aviso no dice por qué"})
    text = templates.email(n, LINKS, NOW).text
    assert "8 % abajo de publicaciones comparables · el aviso no dice por qué." in text
    assert "debajo de publicaciones comparables" not in text
    before = templates.email(OPPORTUNITY, LINKS, NOW).text
    assert "8% debajo de publicaciones comparables." in before


def test_copy_lint():
    lines = [email_line({**GOL, "description": d}, 20) for d in ("Tiene un golpe", "Urgente, liquido", "Muy cuidado y prolijo")]
    for line in lines:
        assert not any(term in line for term in FORBIDDEN_TERMS)


def test_halves_round_up_as_the_page():
    """Math.round on the page says 15 for 14.5; the email has to say the same."""
    assert email_line({**GOL, "description": "Excelente estado, único dueño."}, 14.5).startswith("15 % abajo")
