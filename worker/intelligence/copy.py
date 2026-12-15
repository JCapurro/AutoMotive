"""Every user-facing string of the intelligence layer (§19, §24, §25).

Kept in one place so the copy lint (tests/test_intelligence_copy.py) can check
it: prices are "publicados" and compared against the "mercado observado" /
"publicaciones comparables"; red flags are "conviene verificar", never a
claim of fraud or a mechanical problem. The words §19 forbids are listed in
FORBIDDEN_TERMS and must not appear in any template.
"""
from __future__ import annotations

from normalization import body_type, color


# §19: "vale exactamente", "precio real", "tasación oficial" — and their stems.
FORBIDDEN_TERMS = ("vale", "valor real", "precio real", "tasacion", "tasación", "tasado")
# Idioms that say nothing about a price (the web's copy lint has the same one).
ALLOWED_PHRASES = ("vale la pena",)


def money(amount: float | None, currency: str | None) -> str:
    """USD 10.300 · ARS 12.500.000 (Argentine thousands separator)."""
    if amount is None:
        return "sin precio"
    return f"{currency or ''} {int(round(amount)):,}".replace(",", ".").strip()


def number(value: float | int | None) -> str:
    return "—" if value is None else f"{int(round(value)):,}".replace(",", ".")


def ago(hours: float) -> str:
    minutes = int(hours * 60)
    if minutes < 60:
        return f"{max(minutes, 1)} min"
    if hours < 48:
        return f"{int(hours)} h"
    return f"{int(hours // 24)} días"


# ---------------------------------------------------------------------------
# match_reasons details
# ---------------------------------------------------------------------------

NOT_INFORMED = "la publicación no lo informa"
REASON = {
    "model_other": "es {actual}, se busca {wanted}",
    "vehicle_unknown": "la publicación no dice qué modelo es",
    "year_range": "{year} ∈ {lo}–{hi}",
    "year_out": "{year} fuera de {lo}–{hi}",
    "price_ok": "{shown} ≤ {cap}",
    "price_over": "{shown} > {cap}",
    "price_under": "{shown} < {floor}",
    "price_partial": "el precio publicado parece un anticipo o una cuota",
    "no_fx": "no hay cotización para convertir {currency}",
    "km_ok": "{km} ≤ {cap}",
    "km_over": "{km} > {cap}",
    "km_under": "{km} < {floor}",
    "transmission_other": "es {actual}, se busca {wanted}",
    "fuel_other": "es {actual}, se busca {wanted}",
    "body_type_other": "es {actual}, se busca {wanted}",
    "body_type_unknown": "la publicación no informa la carrocería",
    "no_vehicle": "la búsqueda no tiene modelo ni carrocería",
    "distance": "{place} · {km} km",
    "distance_over": "{place} · {km} km (máximo {radius} km)",
    "no_coords": "no se pudo ubicar la publicación",
    "source_other": "fuente {source} no elegida",
    "trim_preferred": "{trim} (preferida)",
    "trim_other": "{trim}, se prefiere {wanted}",
    "seller_ok": "vendedor {kind}",
    "seller_other": "vendedor {kind}, se prefiere {wanted}",
    # PRO-01: the strict seller filter (Pro).
    "seller_only_other": "vendedor {kind}, se busca solo {wanted}",
    # Agencias (C4): a dealer's car and a search of private sellers only.
    "seller_dealer_stock": "auto de agencia, se busca solo {wanted}",
    # F-02: why a seller is a «posible agencia» (intelligence/seller.py).
    "seller_inferred": "publica {n} autos",
    # The color filter (docs/PLAN_FILTRO_COLOR.md, sección 8).
    "color_ok": "{color} · {how}",
    "color_maybe": "color parecido: puede ser {color}",
    "color_unknown": "color sin confirmar",
    "color_other": "es {actual}, se busca {wanted}",
}
TRANSMISSION = {"manual": "manual", "automatic": "automática"}
# Sedán, Hatchback, SUV, Pick-up…: the one list of normalization/body_type.py.
BODY_TYPE = dict(body_type.LABELS)
# blanco, gris, otro color…: normalization/color.py's names inside a sentence.
COLOR = dict(color.NAMES)
# «es rojo», «es de otro color».
COLOR_IS = {**COLOR, "otro": "de otro color"}
# How the color was decided (attributes._color.method): «gris · según la foto».
COLOR_HOW = {"source": "dato del aviso", "text": "dato del aviso", "vision": "según la foto"}
SELLER = {"private": "particular", "dealer": "concesionaria"}
# F-02: a seller with min_listings or more cars in the same source (dealer_inferred).
SELLER_INFERRED = "posible agencia"
# PRO-01: what a strict seller filter keeps («se busca solo particulares»).
SELLER_ONLY = {"private": "particulares", "dealer": "agencias"}
# PRO-01, option C (Juan, 02/11): the strict seller filter let a listing whose
# seller is unknown through. The card, the listing page and the opportunity email.
SELLER_UNKNOWN = "vendedor sin dato"
# Agencias: the label of a dealer's car in alerts, results and the listing page.
DEALER_LABEL = "Promocionado"
# AG-01: what the agency declares it offers (public.dealer_service_codes(), in
# that order; twin of web/lib/dealer-services.ts SERVICE_LABEL). Never a rate or an amount.
DEALER_SERVICES = {
    "financiacion": "Financiación propia",
    "toma_usado": "Toma tu usado",
    "cuotas_sin_interes": "Cuotas sin interés con tarjeta",
    "garantia": "Garantía",
    "transferencia_incluida": "Transferencia incluida",
}
DEALER_SERVICES_LINE = "La agencia ofrece: {services}"
UNKNOWN_BADGE = "❔ no informado"

# ---------------------------------------------------------------------------
# score_breakdown explanations (sección 6.3)
# ---------------------------------------------------------------------------

EXPLAIN = {
    "price_below": "{pct}% debajo del mercado observado · publicaciones comparables (n={n})",
    "price_above": "{pct}% arriba del mercado observado · publicaciones comparables (n={n})",
    "price_at": "en línea con el mercado observado · publicaciones comparables (n={n})",
    "price_few": "sin comparables suficientes (n={n})",
    "match": "cumple {met}/{total} preferencias",
    "match_none": "sin preferencias adicionales",
    "match_unknown": "{names} no informado",
    "km_less": "{pct}% menos km que publicaciones comparables",
    "km_more": "{pct}% más km que publicaciones comparables",
    "km_same": "km en línea con publicaciones comparables",
    "km_none": "sin datos de km para comparar",
    "trim_preferred": "versión {trim} (preferida)",
    "trim_other": "versión {trim}",
    "trim_unknown": "versión no informada",
    "trim_any": "sin versión preferida",
    "recency_published": "publicado hace {ago}",
    "recency_detected": "detectado por primera vez hace {ago}",
    "recency_unknown": "fecha de publicación no informada; no suma por novedad",
    "completeness": "{have}/{total} datos informados",
}
# Hard-filter names in "transmisión no informada".
FILTER_NAMES = {"model": "modelo", "year": "año", "price": "precio", "km": "km",
                "transmission": "transmisión", "fuel": "combustible", "body_type": "carrocería",
                "color": "color", "location": "ubicación", "trim": "versión", "seller": "vendedor"}

LEVEL_LABEL = {"high": "🔥 Alta oportunidad", "good": "🟢 Buena coincidencia",
               "match": "🟡 Coincidencia", "low": "⚪ Baja prioridad"}

# ---------------------------------------------------------------------------
# Red flags (§24): "información que conviene verificar"
# ---------------------------------------------------------------------------

RED_FLAG = {
    "damage_mentioned": "El vendedor menciona daños o antecedentes de choques: conviene verificar su alcance.",
    "commercial_use": "El vendedor declara uso comercial: conviene conocer el uso y mantenimiento que tuvo.",
    "service_unavailable": "El vendedor indica que no tiene historial de mantenimiento: conviene pedir más detalles.",
    "timing_pending": "El vendedor indica que la distribución no está hecha: conviene verificar qué trabajo queda pendiente.",
    "vtv_pending": "El vendedor indica que no tiene VTV vigente: conviene verificar qué falta resolver.",
    "no_owners": "No especifica cantidad de dueños: conviene verificar.",
    "no_service": "No informa services: conviene verificar el historial.",
    "no_timing_belt": "No informa la distribución: conviene verificar cuándo se cambió.",
    "much_cheaper": "Publicación {pct}% más barata que publicaciones comparables: conviene verificar por qué.",
    "much_cheaper_verify": ("Publicación {pct}% más barata que publicaciones comparables: "
                            "un precio tan por debajo es motivo para verificar todo antes de señar."),
    "much_cheaper_anticipo": ("Publicación {pct}% más barata que publicaciones comparables: "
                              "conviene verificar que el precio publicado no sea un anticipo."),
    "short_description": "Descripción muy corta: conviene pedir más información.",
    "low_km_for_age": ("Kilometraje bajo para la antigüedad ({km_per_year} km por año): "
                       "conviene verificar que sea el original."),
    "partial_price_suspect": "Conviene verificar que el precio publicado sea el total y no un anticipo.",
    "repost": "Parece una publicación re-publicada: conviene verificar hace cuánto está a la venta.",
    "price_mismatch": "La descripción menciona otro precio ({price}): conviene verificar cuál está vigente.",
    "year_mismatch": "La descripción dice año {year}, distinto del publicado: conviene verificarlo.",
    "km_mismatch": "La descripción dice {km} km, distinto de lo publicado: conviene verificarlo.",
    # PAR-02 resto (docs/superpowers/specs/2026-11-02-par02-resto-design.md). The
    # backlog's copy; never «agencia»: F-02 only infers it (intelligence/seller.py).
    "private_many_listings": "El vendedor tiene {n} publicaciones activas: conviene preguntar si es titular.",
    # {source} is RED_FLAG_SOURCE: the other listing's source, plus «y N más».
    "duplicate_photos": ("Las fotos de esta publicación aparecen también en otra publicación ({source}) "
                         "con otros datos: conviene pedir fotos actuales y ver el auto antes de señar."),
    # The same photos in the same source, another zone, with the same or unstated data.
    "duplicate_photos_zone": ("Las fotos de esta publicación aparecen también en otra publicación ({source}) "
                              "de otra zona: conviene pedir fotos actuales y ver el auto antes de señar."),
    "cross_source_photos": ("Parece el mismo auto publicado también en {source} (mismas fotos): "
                            "conviene comparar las dos publicaciones."),
    "cross_source_data": ("Parece el mismo auto publicado también en {source} (mismo modelo y año, "
                          "kilometraje y precio parecidos): conviene comparar las dos publicaciones."),
}
# How a duplicate flag names the other listings: «MercadoLibre» or «MercadoLibre y 2 más».
RED_FLAG_SOURCE = {"one": "{source}", "more": "{source} y {k} más"}
# PAR-02 resto: words the duplicate and seller flags must never use (they would
# claim what Ese Auto only suspects). tests/test_intelligence_copy.py checks them.
RISK_FORBIDDEN = ("robad", "estafa", "fraude", "verificado por ese auto", "certificad", "garantiz",
                  "agencia", "revendedor")

# ---------------------------------------------------------------------------
# PAR-03: a listing's price drops since Ese Auto first saw it (its first
# snapshot, not its publication), in the opportunity email and the digest.
# {amount} is "USD 1.500" or "$ 1.200.000"; {about} is "" or PRICE_TRACK_ABOUT_USD.
# ---------------------------------------------------------------------------

PRICE_TRACK = "Bajó {n} {times} desde que la vimos: -{amount} (-{pct}%){about}."
PRICE_TRACK_TIMES = ("vez", "veces")
PRICE_TRACK_ABOUT_USD = ", unos {usd}"

# ---------------------------------------------------------------------------
# Seller questions (§25). The web only copies the text; nobody is contacted.
# ---------------------------------------------------------------------------

# H-01: the block of seller questions in the alert email.
QUESTIONS_TITLE = "Preguntas para hacerle al vendedor"
QUESTIONS_FOOTER = "Podés copiar el mensaje completo desde la ficha del auto."

QUESTION = {
    "timing_pending": "Sobre la distribución pendiente, ¿qué trabajo necesita? ¿Tenés un presupuesto?",
    "condition_photos": "¿Podés compartir fotos recientes para revisar el estado de chapa y pintura?",
    "maintenance_details": "Si no tenés historial, ¿qué mantenimiento se le hizo y qué trabajos tiene pendientes?",
    "damage_scope": "Sobre los daños que mencionás, ¿me compartís fotos y el detalle de lo reparado o pendiente? ¿Tenés un presupuesto?",
    "commercial_history": "¿Durante cuánto tiempo tuvo uso comercial y qué mantenimiento se le hizo?",
    "service_proof": "¿Tenés los comprobantes del mantenimiento que mencionás?",
    "timing_proof": "¿En qué fecha y kilometraje se hizo la distribución? ¿Tenés el comprobante?",
    "vtv_pending": "¿Qué falta resolver para la VTV?",
    "documentation": "Sobre la documentación que mencionás, ¿me confirmás titularidad, deudas y si está listo para transferir?",
    "cash_offer": "Como mencionás que el precio es conversable, ¿cuál sería tu mejor precio de contado?",
    "greeting": "Hola, ¿cómo estás?",
    "available": "¿Lo seguís teniendo?",
    "holder": "¿Sos titular?",
    # PAR-02 resto: instead of "holder" when the listing has private_many_listings.
    "holder_detail": "¿El auto está a tu nombre? Si no, ¿quién es el titular y puede estar en la firma?",
    "owners": "¿Cuántos dueños tuvo?",
    "timing_belt": "¿Cuándo se hizo la distribución por última vez?",
    "vtv": "¿Tiene VTV vigente?",
    "crashes": "¿Tuvo choques o reparaciones importantes?",
    "services": "¿Tenés historial de services?",
    "km_unknown": "¿Cuántos km tiene?",
    "km_original": "¿El kilometraje es original? ¿Tenés cómo acreditarlo?",
    "transmission": "¿Es manual o automático?",
    "total_price": "¿El precio publicado es el total o es un anticipo?",
    "price_confirm": "¿Me confirmás el precio? En la descripción figura otro.",
    "year_confirm": "¿De qué año es? La publicación y la descripción no coinciden.",
    "km_confirm": "¿Cuántos km tiene? La publicación y la descripción no coinciden.",
    "trim": "¿Qué versión es?",
}

# ---------------------------------------------------------------------------
# PAR-01: the total cost estimate (intelligence/cost_estimator.py returns
# codes; these are the words). The same text as web/lib/copy.ts COST_ESTIMATE.
# {suffix} is "" or SUFFIX; {usd} and {ars} are "USD 16.290 – 16.560".
# ---------------------------------------------------------------------------

TOTAL_COST = {
    "line": "Costo total estimado{suffix}: {usd} ({ars})",
    "line_no_usd": "Costo total estimado{suffix}: {ars} (sin dólar del día)",
    "line_no_fx": "Costo total estimado: sin dólar del día, no se puede estimar",
    "line_no_zone": "Costo total: no sabemos tu localidad. Cargala en la búsqueda para estimarlo",
    "suffix": " (sin {items})",
    "last": " ni ",
    "email": "{line}. Parámetros al {date}.",
    "email_no_fx": "{line}.",
    "names": {"arancel": "arancel", "sellos": "sellos", "formularios": "formularios", "patente": "patente"},
}

# ---------------------------------------------------------------------------
# PRO-01: the message for the seller, ready to copy (intelligence/contact_message.py).
# The same text as web/lib/copy.ts CONTACT_MESSAGE. {auto} and {preguntas} are
# markers, replaced literally (never str.format).
# ---------------------------------------------------------------------------

CONTACT_MESSAGE = {
    "default": "Hola, vi tu {auto} publicado.\n{preguntas}\n¿Cuándo se puede ver?",
    "auto": "auto",
    "subject": "Consulta por tu {auto}",
    "email_title": "Mensaje listo para mandar",
    "email_note": "Copialo y mandalo desde la publicación. Ese Auto no contacta al vendedor.",
}

# ---------------------------------------------------------------------------
# PRO-02: the estimated gross margin against the dealers' median
# (intelligence/margin.py returns numbers and codes; these are the words). The
# same text as web/lib/copy.ts MARGIN. An estimate to orient a dealer, never a
# promise: the copy lint (tests/test_intelligence_copy.py) forbids the words
# of a guaranteed result in this block.
# {usd} is MARGIN["single"] or MARGIN["range"]; {costs} one of the costs_*.
# ---------------------------------------------------------------------------

MARGIN = {
    "line": ("Margen bruto estimado: {usd} (contra la mediana de {median} a la que publican las agencias "
             "este modelo, n = {n}; {costs}; sin impuestos)"),
    "single": "USD {v}",
    "range": "USD {lo} a {hi}",
    "costs_both": "descuenta acondicionamiento del {pct} % y transferencia",
    "costs_no_transfer": "descuenta acondicionamiento del {pct} %; no descuenta la transferencia porque {why}",
    "costs_no_reconditioning": "descuenta transferencia; no descuenta acondicionamiento porque faltan sus parámetros",
    "costs_none": ("sin descontar costos: faltan los parámetros de acondicionamiento y "
                   "no descuenta la transferencia porque {why}"),
    # Juan, 02/11: without enough dealers, say so instead of showing nothing.
    "few_dealers": ("Margen estimado: no hay suficientes agencias publicando este modelo para estimarlo "
                    "(n = {n}, mínimo {min_n})"),
    "why": {"no_zone": "tu búsqueda no tiene localidad",
            "no_official": "no tenemos los valores oficiales de tu provincia",
            "no_official_some": "no tenemos los valores oficiales de todas las provincias de tu búsqueda",
            "no_fx": "falta el dólar del día",
            "params": "faltan parámetros cargados", "base": "faltan parámetros cargados",
            "no_price": "no pudimos leer la moneda del precio", "disabled": "no está activada"},
    "email": "{line}. Parámetros al {date}.",
    "email_no_date": "{line}.",
}

# ---------------------------------------------------------------------------
# Juan, 03/11: Pro in view in the other plans' alert emails, never Pro's data
# (the same words as web/lib/copy.ts MARGIN_TEASER and PRO_LOCKED). An email
# can't blur, so the margin is a fixed placeholder, an X for every digit.
# ---------------------------------------------------------------------------

PRO_TEASER = {
    "badge": "Pro",
    "locked": "{label} (Pro)",
    "cta": "Ver planes",
    "margin_label": "Margen bruto estimado",
    "margin_figure": "USD X.XXX",
    "margin_note": "Con Pro ves el margen bruto estimado de este auto frente a lo que publican las agencias.",
    "contact_note": "Con Pro, el mensaje para el vendedor te llega listo en este email.",
}
