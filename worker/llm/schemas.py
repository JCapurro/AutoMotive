"""What the LLM may answer (sección 8.1).

Each Pydantic model is used twice: its JSON Schema goes to the provider as the
structured-output contract (`claude -p --json-schema`, a local server's JSON
mode) and the answer is validated against the same model. Every field is
required but nullable, the strict structured-output shape: the model says
"not mentioned" with null instead of leaving keys out.

Only types are checked here. Ranges (a year in the future, a negative price)
are the deterministic normalization's job (normalization/drafts.py), which
fixes or drops the value and tells the user why, instead of failing the job.
"""
from __future__ import annotations

import copy
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from normalization.body_type import CODES as BODY_TYPE_CODES

# The web form's vocabulary (web/lib/copy.ts).
Currency = Literal["USD", "ARS"]
Transmission = Literal["manual", "automatic"]
Fuel = Literal["nafta", "diesel", "gnc", "hibrido", "electrico"]
SellerType = Literal["private", "dealer"]
# Timing drive the person asks for: chain («cadenero», «sin correa») or belt.
Timing = Literal["chain", "belt"]
# docs/CARROCERIA.md: the same codes, in the same order, everywhere.
BodyType = Literal[BODY_TYPE_CODES]  # type: ignore[valid-type]

# docs/PLAN_FILTRO_COLOR.md §8: the color codes, in the form's order. The
# same list as normalization/color.py CODES (tests/test_color_vision.py checks it).
COLOR_CODES = ("blanco", "negro", "gris", "azul", "rojo", "verde", "beige", "otro")
ColorCode = Literal[COLOR_CODES]  # type: ignore[valid-type]

MAX_VEHICLES = 5
# Places a request may name; the plan decides how many are kept (web: maxLocations).
MAX_LOCATIONS = 10


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchDraft(_Strict):
    """One vehicle the user is looking for: a proposed Search Profile (sección 4.3)."""

    make: str | None = Field(description="Marca, p. ej. «Ford». null si no se dice y el modelo no la implica.")
    model: str | None = Field(description="Modelo sin la versión, p. ej. «Fiesta», «Gol Trend», «Corolla Cross». "
                                          "Nunca una carrocería («SUV», «pick-up»): eso va en body_types.")
    trim: str | None = Field(description="Versión o nivel de equipamiento, p. ej. «Titanium», «Highline».")
    trims: list[str] = Field(default_factory=list, max_length=30,
                            description="Todas las versiones pedidas del mismo modelo; vacío si no especifica versión.")
    trim_strict: bool = Field(description="true solo si pide exclusivamente esa versión («solo Highline»).")
    # Defaulted, like trims, so recordings from before the field stay valid;
    # json_schema() still sends it as required.
    body_types: list[BodyType] = Field(default_factory=list, max_length=len(BODY_TYPE_CODES),
                                       description="Carrocerías que la persona nombra («SUV», «sedán», «pick-up»); "
                                                   "vacío si no nombra ninguna. Nunca deducirla del modelo ni del uso.")
    year_min: int | None = Field(description="Año modelo mínimo.")
    year_max: int | None = Field(description="Año modelo máximo.")
    price_max: float | None = Field(description="Precio máximo, en unidades de `currency` (sin abreviar).")
    price_target: float | None = Field(description="Precio ideal si lo distingue del máximo.")
    currency: Currency | None = Field(description="Moneda de los precios.")
    km_max: int | None = Field(description="Kilometraje máximo, en km.")
    km_target: int | None = Field(description="Kilometraje ideal si lo distingue del máximo.")
    transmission: Transmission | None
    fuel: Fuel | None
    seller_type: SellerType | None = Field(description="private = particular / dueño directo; dealer = agencia.")
    location: str | None = Field(description="Zona o ciudad tal como la dice el usuario, p. ej. «zona norte».")
    radius_km: int | None = Field(description="Radio en km alrededor de la zona, si lo dice.")
    # Defaulted, like trims, so recordings from before the field stay valid.
    locations: list[str] = Field(default_factory=list, max_length=MAX_LOCATIONS,
                                 description="Todas las zonas o ciudades que nombra, en el orden en que las dice "
                                             "(«Chaco o Corrientes» → [«Chaco», «Corrientes»]); vacío si no nombra ninguna.")
    # Defaulted, like body_types, so recordings from before the field stay valid.
    colors: list[ColorCode] = Field(default_factory=list, max_length=len(COLOR_CODES),
                                    description="Colores de carrocería que la persona pide («blanco», «gris o plata» → "
                                                "gris); vacío si no pide ninguno. Nunca el del interior ni el de las llantas.")
    # Defaulted, like body_types, so recordings from before the field stay valid.
    timing: Timing | None = Field(default=None,
                                  description="chain si pide distribución a cadena («cadenero», «con cadena», "
                                              "«sin correa»); belt si pide «con correa». Nunca va en make/model.")


class SearchDrafts(_Strict):
    vehicles: list[SearchDraft] = Field(
        max_length=MAX_VEHICLES,
        description="Un elemento por cada modelo distinto; agrupar sus versiones en trims. Vacío si no pide autos.",
    )


PriceKind = Literal["cash", "list", "down_payment", "installment"]


class ListingEvidence(_Strict):
    field: Literal["transmission", "fuel", "single_owner", "service_history", "timing_belt_changed",
                   "accepts_trade_in", "financing", "damage_mentioned", "cash_price", "list_price",
                   "down_payment", "installment_amount", "installment_count", "price_currency",
                   "published_price_kind", "mileage_km", "year", "trim", "engine", "equipment",
                   "tires_condition", "commercial_use", "repairs", "damage_details", "vtv_current",
                   "documentation", "negotiable", "urgent_sale", "sale_reason", "gnc"]
    quote: str = Field(min_length=1, max_length=600,
                       description="Cita literal y suficiente del aviso que respalda el dato, con su contexto y negaciones.")


# description_facts v3 (docs/superpowers/specs/2026-11-27-por-que-a-este-precio-design.md §5.2).
DefectType = Literal["chapa", "pintura", "mecanica", "interior", "vidrios", "cubiertas", "papeles"]
MAX_DEFECTS = 10


class ListingDefect(_Strict):
    """A defect, detail or pending job the seller declares, with its own literal quote."""

    type: DefectType = Field(description="chapa, pintura, mecanica, interior, vidrios, cubiertas o papeles.")
    where: str | None = Field(max_length=120,
                              description="Dónde, con las palabras del aviso («lateral derecho», «paragolpes»); null si no lo dice.")
    quote: str = Field(min_length=1, max_length=600,
                       description="Cita literal del aviso que declara el detalle, con su contexto.")


class ListingFacts(_Strict):
    """Facts a listing's text states that the structured fields miss (sección 8.1).

    The worker reads complete descriptions once per title/text/version.
    Every non-null value needs literal evidence; missing information is unknown.
    """

    transmission: Transmission | None
    fuel: Fuel | None
    single_owner: bool | None = Field(description="true si dice «único dueño».")
    service_history: bool | None = Field(description="true si dice que tiene los services al día / en concesionaria.")
    timing_belt_changed: bool | None = Field(description="true si dice que la distribución/correa está hecha.")
    accepts_trade_in: bool | None = Field(description="true si acepta permuta.")
    financing: bool | None = Field(description="true si ofrece financiación o anticipo + cuotas.")
    damage_mentioned: bool | None = Field(description="true si menciona choques, granizo, detalles de chapa.")
    cash_price: float | None = Field(description="Precio de contado / efectivo / final del auto, sin abreviar.")
    list_price: float | None = Field(description="Precio de lista, de permuta o financiado, si lo distingue del de contado.")
    down_payment: float | None = Field(description="Anticipo o entrega mínima para retirarlo, si lo dice.")
    installment_amount: float | None = Field(description="Monto de cada cuota, si lo dice.")
    installment_count: int | None = Field(description="Cantidad de cuotas (la máxima si da varias).")
    price_currency: Currency | None = Field(description="Moneda de esos montos: USD si dice U$S/USD/dólares, "
                                                        "ARS si dice pesos o «$» en millones.")
    published_price_kind: PriceKind | None = Field(
        description="Qué es el precio publicado según el texto, si lo aclara: contado, lista, anticipo o cuota.")
    mileage_km: int | None = Field(description="Kilometraje actual del auto (no el de un service o una pieza).")
    year: int | None = Field(description="Año modelo del auto.")
    trim: str | None = Field(default=None, description="Versión escrita en el aviso, sin inferirla por equipamiento.")
    engine: str | None = Field(default=None, description="Motor/cilindrada escritos literalmente.")
    equipment: list[str] = Field(default_factory=list, max_length=25,
                                 description="Equipamiento presente según el vendedor, nombres literales; sin inferir por versión.")
    tires_condition: str | None = Field(default=None, description="Fragmento literal sobre estado/cambio de cubiertas.")
    commercial_use: bool | None = Field(default=None, description="Uso taxi/remís/comercial declarado; null si no lo dice.")
    repairs: str | None = Field(default=None, description="Fragmento literal sobre reparaciones realizadas o pendientes.")
    damage_details: str | None = Field(default=None, description="Fragmento literal sobre daños actuales, choques o granizo mencionados.")
    vtv_current: bool | None = Field(default=None, description="true si declara VTV vigente; false si vencida/no tiene; no deducir de una fecha.")
    documentation: str | None = Field(default=None, description="Fragmento literal sobre documentación/titularidad/deudas.")
    negotiable: bool | None = Field(default=None, description="Si declara precio negociable/conversable o fijo/no negociable.")
    urgent_sale: bool | None = Field(default=None, description="Si declara urgencia de venta, no deducir del precio.")
    sale_reason: str | None = Field(default=None, description="Motivo de venta expresado literalmente, sin inferir.")
    # v3. Defaulted, like trim, so recordings from before the fields stay valid;
    # json_schema() still sends them as required.
    gnc: bool | None = Field(default=None, description="true si declara equipo de GNC; false si dice que no tiene; null si no lo dice.")
    defects: list[ListingDefect] = Field(default_factory=list, max_length=MAX_DEFECTS,
                                         description="Cada detalle, daño o arreglo pendiente que el vendedor declara, "
                                                     "con su cita; vacío si no declara ninguno.")
    evidence: list[ListingEvidence] = Field(default_factory=list, max_length=60,
                                           description="Una o más citas por cada campo no null o lista no vacía.")


class PolishedQuestions(_Strict):
    text: str = Field(description="El mensaje para el vendedor, listo para copiar.")


class LowResultsExplanation(_Strict):
    """Why a search brings few results (pipeline/low_results.py)."""

    explanation: str = Field(min_length=1, max_length=700,
                             description="Dos a cuatro oraciones para la persona: por qué hay pocos resultados, "
                                         "con los números del embudo, y que seguimos atentos y le avisamos.")
    suggestions: list[str] = Field(default_factory=list, max_length=3,
                                   description="Hasta tres cambios concretos de filtros que sumarían resultados, "
                                               "cada uno con cuántos agregaría según el embudo; vacío si no hay.")


# ---------------------------------------------------------------------------
# PAR-04: a model guide's draft (llm/prompts/model_guide.md). Every line is a
# statement of the guide, not a check of any car. intelligence/guides.py
# validates the content (sections, 3 to 8 questions, copy lint, no money)
# and marks every source unverified: the bounds here are only generous caps.
# ---------------------------------------------------------------------------

GuideSourceKind = Literal["ficha técnica", "manual", "prensa", "foro", "otra"]


class GuideLine(_Strict):
    text: str = Field(min_length=1, max_length=500, description="Una afirmación corta y concreta de la guía.")
    applies_to: str | None = Field(max_length=160, description="A qué motor, versión o años aplica; null si a todo el modelo.")


class GuideGeneration(_Strict):
    label: str = Field(min_length=1, max_length=80, description="Nombre corriente de la generación o del restyling.")
    year_from: int | None = Field(description="Primer año modelo, si lo sabés con seguridad.")
    year_to: int | None = Field(description="Último año modelo, si lo sabés con seguridad.")
    text: str = Field(min_length=1, max_length=500, description="Qué cambia en esa generación.")


class GuideBody(_Strict):
    known_issues: list[GuideLine] = Field(max_length=15, description="Fallas conocidas del modelo.")
    visit_checklist: list[GuideLine] = Field(max_length=15, description="Qué revisar al ir a ver el auto.")
    versions_equipment: list[GuideLine] = Field(max_length=15, description="Versiones y equipamiento.")
    maintenance_costs: list[GuideLine] = Field(max_length=15, description="Mantenimiento y qué suele ser caro, sin cifras de dinero.")
    generations: list[GuideGeneration] = Field(max_length=10, description="Generaciones y restylings.")


class GuideQuestion(_Strict):
    text: str = Field(min_length=1, max_length=300, description="Pregunta para el vendedor, terminada en «?».")
    why: str = Field(max_length=300, description="Por qué conviene preguntarlo.")


class GuideSource(_Strict):
    title: str = Field(min_length=1, max_length=200)
    url: str = Field(min_length=1, max_length=500, description="URL https de la fuente sugerida.")
    kind: GuideSourceKind


class ModelGuideDraft(_Strict):
    body: GuideBody
    questions: list[GuideQuestion] = Field(max_length=20, description="De 3 a 8 preguntas para hacerle al vendedor.")
    sources: list[GuideSource] = Field(max_length=10, description="Fuentes sugeridas, que el redactor humano va a verificar.")


# ---------------------------------------------------------------------------
# The color of a listing from its photos (docs/PLAN_FILTRO_COLOR.md §8,
# docs/COLOR.md: variant «todas»). The schema the provider receives is the
# Fase 0 one, verbatim (SCHEMA_MULTI of the measurement script): it is what
# was measured. ListingColorAnswer validates the answer against the same shape.
# ---------------------------------------------------------------------------

LISTING_COLOR_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "visible": {"type": "boolean"},
        "colors": {"type": "array", "items": {
            "type": "object",
            "properties": {"color": {"type": "string", "enum": [*COLOR_CODES, "sin_dato"]},
                           "prob": {"type": "integer"}},
            "required": ["color", "prob"], "additionalProperties": False}},
    },
    "required": ["visible", "colors"],
    "additionalProperties": False,
}
# Up to 10 photos per listing, each a separate image at detail low.
LISTING_COLOR_MAX_IMAGES = 10


class ColorGuess(_Strict):
    color: Literal[(*COLOR_CODES, "sin_dato")]  # type: ignore[valid-type]
    prob: int


class ListingColorAnswer(_Strict):
    visible: bool
    colors: list[ColorGuess]


# Agencias, fase 1: the cars of a dealer's stock list read from a photo or a
# PDF. Only what the panel's spreadsheet takes (web/lib/dealer-sheet.ts); the
# web normalizes against the catalog and shows the same editable preview, so
# nothing the model says is loaded without the dealer seeing it.
STOCK_SHEET_MAX_ROWS = 200
STOCK_SHEET_MAX_BYTES = 4 * 1024 * 1024
# A spreadsheet arrives as text: the web reads the CSV/XLSX to a table (plate columns
# dropped) and sends it as 'text/csv' (20270103120000_dealer_stock_read_text.sql).
STOCK_SHEET_TEXT_TYPE = "text/csv"
STOCK_SHEET_TEXT_MAX_CHARS = 120_000
STOCK_SHEET_MEDIA_TYPES = ("image/jpeg", "image/png", "image/webp", "application/pdf", STOCK_SHEET_TEXT_TYPE)
# A long list is a long answer: more than the assisted mode's budget, still under
# the running job's expiry (LLM_TIMEOUT_SECONDS + 60 s, pipeline/llm_jobs.py).
STOCK_SHEET_TIMEOUT_SECONDS = 100.0


class StockSheetRow(_Strict):
    make: str | None
    model: str | None
    trim: str | None
    year: int | None
    mileage_km: int | None
    price: float | None
    currency: Currency | None
    color: str | None


class StockSheetRead(_Strict):
    # False when it is not a list of cars (a selfie, a blank page): the web says so.
    readable: bool
    rows: list[StockSheetRow]


def json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """The model's JSON Schema, self-contained: `$defs` inlined and titles dropped.

    Structured-output implementations differ in how much of JSON Schema they
    follow; a flat schema without `$ref` is the common denominator.
    """
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def inline(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                return inline(copy.deepcopy(defs[node["$ref"].rsplit("/", 1)[-1]]))
            out = {}
            for key, value in node.items():
                if key in {"title", "default"}:
                    continue
                if key == "properties":  # property names, not keywords: keep them all
                    out[key] = {name: inline(sub) for name, sub in value.items()}
                else:
                    out[key] = inline(value)
            if out.get("type") == "object" and "properties" in out:
                # Local defaults accept old recordings; providers still receive
                # a fully required schema for strict structured outputs.
                out["required"] = list(out["properties"])
            return out
        if isinstance(node, list):
            return [inline(v) for v in node]
        return node

    return inline(schema)
