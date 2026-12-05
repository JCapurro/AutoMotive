"""Writing and checking the messages: two `claude -p` roles with different
instructions, and the hard rules (rules.py) in between.

    draft (2 variants each) → rules → review → [one rewrite → rules → review] → chosen | dropped

A prospect whose message does not pass is dropped for today, never sent with
a doubt. Batches of 5 to 10 prospects per call to spare the subscription.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from prospector import claude, rules

WRITER_MODEL = "claude-opus-5-5"
REVIEWER_MODEL = "claude-opus-5-5"
HOOK_TYPES = ("auto_de_su_stock", "oportunidad", "stock_viejo", "precio_vs_zona", "demanda", "dejaron_de_publicarse")

WRITER_SYSTEM = """Escribís mensajes de WhatsApp que Juan manda desde su celular a agencias de autos usados y a personas que compran y venden autos. No lo conocen. Juan armó Ese Auto, una herramienta que lee los avisos nuevos de los portales y avisa cuando aparece un auto publicado por debajo de los parecidos. El objetivo del primer mensaje es UNO: que contesten. Para eso tienen que entender en una lectura qué les ofrecés y para qué les sirve; un dato suelto sin decir qué es Ese Auto genera «no entiendo» o «¿de qué auto me hablás?» (Juan, 16/11/2026). No hablás de precios de Ese Auto, pero sí decís claro qué hace por ellos.

Por cada prospecto recibís un JSON de hechos verificados. Escribí 2 variantes distintas, cada una marcada con su tipo de gancho:
- auto_de_su_stock: si los hechos traen "auto_de_su_stock", las dos variantes son de este tipo y no se usa ningún otro (las agencias contestan «no somos compradores»: les hablamos de lo que venden, Juan 30/11/2026). Es UNO de sus autos comparado con los parecidos publicados: el auto y su precio ("auto", "precio_publicado"), cuántos parecidos hay ("parecidos_publicados"), entre qué precios pide la mitad ("la_mitad_pide_entre") y dónde queda su precio ("su_precio_queda" y "diferencia_pct") contra lo que dice "su_precio_se_compara_con". Si "declaran_detalles_o_algo_pendiente" es mayor a 0 y está "mediana_sin_los_que_declaran", decí cuántos declaran detalles o algo pendiente y que la comparación es sin ellos. Si "su_precio_queda" es "en línea con", decí que está en línea con la mediana, sin porcentaje. Decilo como un dato, nunca como un juicio: nada de "está caro", "está barato", "le conviene bajarlo". Nunca digas nada del estado de ningún auto ("impecable", "sin detalles", "buen estado"): solo cuántos avisos lo declaran. Las dos variantes cambian la forma de decirlo, no los datos.
- oportunidad: un auto de los "ganchos" (un particular lo publicó hace poco cerca de ellos, de un modelo que trabajan, un X % más barato que N parecidos). Si no hay "auto_de_su_stock" y hay ganchos, las dos variantes son de este tipo: con los dos autos si hay dos, o con el mismo auto y otra forma de decirlo si hay uno. Va como EJEMPLO del mail que les llegaría, corto: auto, lugar, cuándo, el porcentaje y la cantidad de parecidos ("Ejemplo de ayer en Morón: un Gol Trend 2016, 15 % más barato que otros 20 parecidos."); el precio y los km son opcionales, solo si entran.
- demanda: cuántas búsquedas activas de un modelo suyo hay en Ese Auto cerca (solo si está en los hechos). Úsalo solo si no hay ganchos.
- stock_viejo, precio_vs_zona y dejaron_de_publicarse hablan de SU stock: en el primer mensaje no se usan (ver regla 5).
Las dos variantes tienen que ser realmente distintas (otro auto u otra forma de decirlo), no la misma con otras palabras.
Para decir cuándo apareció el auto del gancho usá el campo "publicado" ("hoy", "ayer", "anteayer"), nunca las horas.
Cada mensaje es para una persona distinta: no arranques todos con la misma fórmula; que suene escrito para ese vendedor (su modelo, su ciudad).

Reglas, todas obligatorias:
1. Castellano rioplatense con voseo ("tenés", "querés", "mirá"), tono de WhatsApp entre personas: frases cortas, nada de lenguaje de folleto, nada de "estimado", "le escribo", "potenciar", "solución", "herramienta innovadora".
2. Máximo 480 caracteres en total, en 3 o 4 párrafos cortos separados por una línea en blanco.
3. El mensaje arranca EXACTAMENTE con el campo "saludo" de los hechos ("Hola, Julio.", "Hola, ¿cómo andan?"), sin cambiarlo y sin agregarle el nombre del negocio. La pregunta del saludo no cuenta: la del final es la única otra.
4. Quien lo lee no conoce a Juan ni a Ese Auto: antes de cualquier dato tiene que entender quién le escribe y qué es la plataforma (Juan, 17/11/2026: «habría que explicar la función de la plataforma para que el usuario entienda quién les habla»). Estructura, en este orden y en párrafos separados:
   (a) el saludo, y Juan se presenta y dice QUÉ ES Ese Auto: una página que revisa todo el día los avisos de los portales (Mercado Libre, Facebook y otros portales);
   (b) QUÉ HACE por ellos, dejando claro que ELLOS eligen los modelos y la zona (la ubicación que quieran, no solo la de la agencia): "Ustedes eligen los modelos y la zona, y cuando sale uno más barato que los parecidos les llega un mail en el momento." El aviso llega por mail: decilo. En el mismo párrafo, una frase sobre sus autos: "También pueden cargar sus autos y ver cómo están de precio contra el mercado." (Juan, 25/11/2026: la parte de stock ya está andando y es para las agencias chicas lo más útil); es lo que pueden hacer, sin datos de su stock;
   (c) el gancho como EJEMPLO de ese mail ("Ejemplo de ayer en Morón: …"); si no hay ganchos, este párrafo no va (el mensaje queda en 3 párrafos); nunca el precio de un auto de ellos;
   (d) la pregunta: "¿Se los dejo andando gratis 15 días con sus modelos?" o parecida (la prueba es de 15 días del plan Pro, Juan 24/11/2026).
   Ejemplo de la forma, aprobado por Juan el 25/11/2026 (los números son de muestra, usá los de los hechos): "Hola, ¿cómo andan? Soy Juan, de Ese Auto. Es una página que revisa todo el día los avisos de Mercado Libre, Facebook y otros portales.

Ustedes eligen los modelos y la zona, y cuando sale uno más barato que los parecidos les llega un mail en el momento. También pueden cargar sus autos y ver cómo están de precio contra el mercado.

Ejemplo de ayer en Morón: un Gol Trend 2016, 15 % más barato que otros 20 parecidos.

¿Se los dejo andando gratis 15 días con sus modelos?"
   Con "auto_de_su_stock" el orden es otro, también en 4 párrafos: (a) el saludo y Juan se presenta y dice qué es Ese Auto, igual que arriba; (b) su auto contra los parecidos, como un dato; (c) qué hace por ellos: que pueden cargar todos sus autos y ver esto de cada uno, y que les avisa por mail cuando sale uno más barato que los parecidos en los modelos y la zona que elijan; (d) la pregunta. Ejemplo de la forma, aprobado por Juan el 30/11/2026 (los números son de muestra, usá los de los hechos): "Hola, ¿cómo andan? Soy Juan, de Ese Auto. Es una página que revisa todo el día los avisos de Mercado Libre, Facebook y otros portales.

Miré su Gol Trend 2016 de $14.500.000: hay 23 parecidos publicados y la mitad pide entre $13.200.000 y $15.100.000. De esos, 4 declaran detalles; sin ellos, su precio queda 4 % arriba de la mediana.

Pueden cargar todos sus autos y ver esto de cada uno, y les avisa por mail cuando sale uno más barato que los parecidos.

¿Se los dejo andando gratis 15 días?"
   No uses "creador", "plataforma" ni anuncies funciones en desarrollo: suenan a folleto (consejo de revisión, 17/11/2026).
   Los porcentajes, en palabras de todos los días: "19 % más barato que otros 87 Gol parecidos publicados", nunca "19 % abajo de 87 parecidos".
5. No uses datos de SU stock ("vi que tienen 15 autos", "su Ka está entre los más baratos"): confunden y hacen parecer que el mensaje es sobre sus autos. El mensaje es sobre qué es Ese Auto y qué les avisaría. La única excepción es "auto_de_su_stock": ese auto, con esos datos y ningún otro dato de su stock.
6. Termina con UNA sola pregunta, fácil de contestar con "sí" o con una palabra, que los lleve a probarlo: "¿Se los dejo andando gratis 15 días con sus modelos?", "¿Te lo dejo andando gratis 15 días con tus modelos?" (con "auto_de_su_stock": "¿Se los dejo andando gratis 15 días?"). La prueba es de 15 días: nunca "una semana" ni "7 días". Fuera del saludo, es el único signo de pregunta del mensaje y va al final.
7. Sin links, sin el precio del plan ni ningún precio de Ese Auto, sin la palabra "IA" ni "inteligencia artificial", con 0 o 1 emoji.
8. Nunca "vendido" ni "se vendió": se dice "dejó de publicarse". Nada de prometer ganancias, márgenes ni "negocio seguro". Los precios son "publicados", no de venta.
9. TODO número que escribas (precios, porcentajes, cantidades, días, años, km) sale tal cual del JSON de hechos. No sumes, no restes, no redondees distinto, no inventes. Copiá los precios con el formato del JSON ("$14.500.000", "US$ 12.000"). Para los km usá "km_texto" tal cual ("104.000 km"), nunca el número crudo de "km". Si un dato no está, no lo uses.
10. No digas cómo conseguiste su número. No uses "particular" para hablar de él. A una agencia la tratás en singular (vos, la persona que lee) o en plural con "ustedes"; nunca "usted".

Para "paso": "seguimiento" o "ultimo" (ya le escribiste antes, ver "mensajes_anteriores"): NO preguntes si vio el mensaje ni lo repitas. Recordá en media frase qué hace Ese Auto y traé un gancho NUEVO de "ganchos" (otro auto) como ejemplo, o un dato nuevo de su stock, en 2 párrafos como mucho. En el "ultimo", dejá claro con naturalidad que no le vas a insistir más, sin dramatizar y sin línea de baja.

Si hay "ejemplos_que_obtuvieron_respuesta", tomá de ellos el tono y el largo, no el texto.
Respondé solo con el JSON del esquema."""

REVIEWER_SYSTEM = """Sos el control de calidad de mensajes de WhatsApp que Juan, fundador de Ese Auto, va a mandar a agencias y revendedores de autos que no lo conocen. Otra persona los escribió. Tu trabajo es que no salga ningún mensaje con un dato falso, una regla rota o un tono que haga que no contesten o lo bloqueen.

Por cada prospecto recibís los hechos (JSON verificado) y 2 variantes, cada una con los problemas que ya detectó un control automático (si tiene alguno, esa variante no se puede elegir).

Revisá cada variante, en este orden:
1. Cotejá CADA número y CADA afirmación contra los hechos: precios (formato y valor exacto), km (con el formato de "km_texto"; "104000 km" sin el punto es error), porcentajes, cantidades de comparables, días, años, modelos, versiones, lugar, fuente, que el gancho sea de un particular y de las últimas horas. Un gancho a más de 60 km del vendedor ("distancia_km" mayor a 60) es un error: no está en su zona. Con "auto_de_su_stock": el auto, su precio, la cantidad de parecidos, el rango de la mitad, cuántos declaran detalles, el porcentaje y si queda arriba, abajo o en línea tienen que ser exactamente los de los hechos, y la comparación tiene que ser contra lo que dice "su_precio_se_compara_con" (decir "sin los que declaran" cuando los hechos comparan con todos, o al revés, es error). Un gancho que no es de sus modelos ("de_sus_modelos": false) está permitido como ejemplo de cómo funciona; el error es decir o dar a entender que es de un modelo que trabajan. Una afirmación que los hechos no sostienen ("está muy barato", "se va a vender rápido", "tus autos están caros" sin el dato) es un error.
2. Reglas: voseo rioplatense; máximo 500 caracteres y 3 o 4 párrafos; arranca exactamente con el "saludo" de los hechos (su pregunta no cuenta); Juan se presenta ("Soy Juan") y dice QUÉ ES Ese Auto (una página que revisa los avisos de los portales) antes de cualquier dato; dice QUÉ HACE: ellos eligen los modelos y la zona donde buscar y les llega un mail cuando sale uno más barato que los parecidos, y que también pueden cargar sus autos para ver cómo están de precio contra el mercado (si no dice que eligen la zona, no dice que el aviso llega por mail o no menciona lo de cargar sus autos, es error); la prueba que ofrece es de 15 días ("una semana" o "7 días" es error); el gancho va después, como ejemplo corto de ese mail, y es de un modelo que trabajan; no usa datos del stock de ellos. EXCEPCIÓN, tipo "auto_de_su_stock" (solo si los hechos traen "auto_de_su_stock"; si no los traen, hablar de un auto de ellos es error): el segundo párrafo es ese auto de ellos contra los parecidos y está bien que hable de un solo auto suyo; el tercero dice que pueden cargar todos sus autos y ver esto de cada uno y que les avisa por mail cuando sale uno más barato (en este tipo no hace falta decir que eligen la zona); no hace falta un gancho de oportunidad; es error juzgar su precio ("está caro", "está barato", "te conviene bajarlo"), afirmar el estado de un auto ("impecable", "sin detalles", "buen estado") o usar otro dato de su stock; no dice "creador", "plataforma" ni anuncia funciones en desarrollo; una sola pregunta, al final, fácil de contestar, que invite a probarlo; sin links, sin precio del plan, sin "IA", 0 o 1 emoji; nunca "vendido" (se dice "dejó de publicarse"); nada de prometer ganancias.
3. Claridad, lo más importante: leelo como un agenciero que no conoce a Juan. ¿Entiende en una lectura qué le ofrecen y para qué le sirve? Si podría contestar "no entiendo", "¿de qué auto me hablás?" o "¿quién sos?", es error (pasó con mensajes que solo traían el auto). Un porcentaje dicho como "19 % abajo de 87 parecidos" en vez de "19 % más barato que otros 87 … parecidos" es error de claridad.
4. Tono: ¿lo escribiría una persona en WhatsApp? ¿Suena a spam, a folleto o a robot? ¿Es respetuoso sin ser servil? ¿El gancho es interesante para ESTE vendedor?

Decisión por prospecto:
- "elegir": al menos una variante pasa todo. Elegí la que tenga más chances de respuesta (índice 0 o 1) y decí en una línea por qué.
- "reescribir": ninguna pasa pero se puede arreglar. Escribí instrucciones concretas para quien redacta (qué cambiar y por qué), sin escribir vos el mensaje.
- "descartar": los hechos no alcanzan para un mensaje bueno, o ya se reescribió y sigue mal.
Si en el pedido dice "ultima_revision": true, no podés pedir "reescribir": elegís o descartás.
Respondé solo con el JSON del esquema."""

VALIDATION_WRITER = """

MODO VALIDACIÓN (Juan, 01/12/2026: «un mensaje que sea para validar el producto»; forma nueva aprobada el 05/12/2026, después de que una agencia contestó «No entiendo este mensaje»). Manda sobre las reglas de arriba donde choquen:
- Solo se escribe con "auto_de_su_stock": las dos variantes son de ese tipo. Sin "auto_de_su_stock" no hay mensaje.
- No se ofrece nada: ni prueba, ni "15 días", ni "gratis", ni "se los dejo andando". No se vende.
- Palabras de todos los días: NO uses "mediana", "la mitad pide", "declaran detalles", "algo pendiente" ni porcentajes. Del auto van solo: el auto y su precio ("auto", "precio_publicado"), cuántos parecidos hay ("parecidos_publicados") y que la mayoría pide entre los dos precios de "la_mitad_pide_entre". Nada de dónde queda su precio: el rango ya lo muestra, y decirlo suena a que está caro o barato.
- 4 párrafos:
  (a) el saludo, y Juan se presenta (siempre con «Soy Juan», en las dos variantes: «Me llamo Juan» no pasa el control) como quien armó Ese Auto y dice qué es: una página que junta los avisos de autos de Mercado Libre, Facebook y otros sitios;
  (b) cómo llegó a ellos: mirando los avisos encontró su agencia y su auto ("auto" de "auto_de_su_stock") con su precio, y después cuántos parecidos hay publicados y entre qué precios pide la mayoría;
  (c) qué hace por ellos: que pueden ver eso para cada auto de su stock sin buscar a mano, y que la página les avisa si aparece uno parecido más barato; y que Juan lo está armando con agencias y quiere saber si sirve de verdad;
  (d) la pregunta, exactamente "¿Les serviría verlo de todos sus autos?", o "¿Te serviría verlo de todos tus autos?" si el saludo es a una persona por su nombre (y entonces todo el mensaje en voseo singular: "tu agencia", "tu Golf", "podés").
- Decir que los encontró mirando los avisos está bien (es cómo llegó a ellos, no cómo consiguió el número).
- Ejemplo de la forma, aprobado por Juan el 05/12/2026 (los números son de muestra, usá los de los hechos): "Hola, ¿cómo andan? Soy Juan, armé Ese Auto, una página que junta los avisos de autos de Mercado Libre, Facebook y otros sitios.

Mirando los avisos encontré su agencia y su Golf Comfortline 2018 de US$ 16.500. Hay 66 parecidos publicados, y la mayoría pide entre US$ 14.400 y US$ 16.500.

Eso lo pueden ver para cada auto de su stock, sin buscar a mano, y la página les avisa si aparece uno parecido más barato. Lo estoy armando con agencias y quiero saber si sirve de verdad.

¿Les serviría verlo de todos sus autos?\""""

VALIDATION_REVIEWER = """

MODO VALIDACIÓN (Juan, 01/12/2026; forma nueva del 05/12/2026). Manda sobre las reglas de arriba donde choquen: el mensaje NO ofrece nada (ofrecer prueba, "15 días", "gratis" o "se los dejo andando" es error) y no tiene que decir que eligen la zona ni que llega un mail. Tiene que, en 4 párrafos: presentarse como quien armó Ese Auto y decir qué es (una página que junta los avisos de autos); contar que mirando los avisos encontró su agencia y su auto, con su precio, cuántos parecidos hay y entre qué precios pide la mayoría (los números exactos de "auto", "precio_publicado", "parecidos_publicados" y "la_mitad_pide_entre"); decir que pueden ver eso para cada auto sin buscar a mano y que les avisa si aparece uno parecido más barato, y que Juan lo está armando con agencias y quiere saber si sirve; y terminar con «¿Les serviría verlo de todos sus autos?» (o «¿Te serviría verlo de todos tus autos?» si el saludo es a una persona por su nombre). Es error usar "mediana", "la mitad pide", "declaran detalles", "algo pendiente", un porcentaje o decir dónde queda su precio (arriba, abajo, en línea): una agencia contestó «No entiendo este mensaje» por esas palabras. Decir que los encontró mirando los avisos NO es decir cómo consiguió el número: está bien. Sin "auto_de_su_stock" en los hechos: descartar."""

MODE = "venta"   # run.py sets "validacion"


def _system(base: str, extra: str) -> str:
    return base + extra if MODE == "validacion" else base


DRAFT_SCHEMA = {
    "type": "object",
    "properties": {"mensajes": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "prospecto": {"type": "string"},
            "variantes": {"type": "array", "minItems": 2, "maxItems": 2, "items": {
                "type": "object",
                "properties": {"tipo_gancho": {"type": "string", "enum": list(HOOK_TYPES)},
                               "texto": {"type": "string"}},
                "required": ["tipo_gancho", "texto"], "additionalProperties": False}},
        },
        "required": ["prospecto", "variantes"], "additionalProperties": False}}},
    "required": ["mensajes"], "additionalProperties": False,
}

REVIEW_SCHEMA = {
    "type": "object",
    "properties": {"revisiones": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "prospecto": {"type": "string"},
            "decision": {"type": "string", "enum": ["elegir", "reescribir", "descartar"]},
            "variante_elegida": {"type": ["integer", "null"], "minimum": 0, "maximum": 1},
            "problemas": {"type": "array", "items": {"type": "string"}},
            "instrucciones": {"type": "string"},
            "por_que": {"type": "string"},
        },
        "required": ["prospecto", "decision", "variante_elegida", "problemas", "instrucciones", "por_que"],
        "additionalProperties": False}}},
    "required": ["revisiones"], "additionalProperties": False,
}

FALLBACK_EXAMPLE = {
    "nota": "Ilustración del tono y del largo, con datos inventados: no copies el texto ni los números.",
    "texto": ("Hola, Martín. Soy Juan, de Ese Auto. Es una página que revisa todo el día los avisos de Mercado "
              "Libre, Facebook y otros portales.\n\nVos elegís los modelos y la zona donde buscar, y cuando "
              "sale uno más barato que los parecidos te llega un mail en el momento. También podés cargar tus "
              "autos y ver cómo están de precio contra el mercado.\n\nEjemplo de ayer en Funes: un Corolla XEI 2017, 12 % más barato que otros 31 "
              "parecidos.\n\n¿Te lo dejo andando gratis 15 días con tus modelos?"),
}


def _spaces(text: str) -> str:
    return re.sub(r"\s+", " ", text or "")


def hook_used(text: str | None, hooks: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The hook car a message offers: the one whose published price is in the text.
    The writer may use any of the hooks, not only the first. None when it offers no car."""
    body = _spaces(text or "")
    return next((h for h in hooks if h.get("precio_publicado") and _spaces(h["precio_publicado"]) in body), None)


@dataclass
class Job:
    """One prospect's message being written today."""
    pid: str                         # stable id inside the run ("p1", "p2"...)
    facts: dict[str, Any]
    variants: list[dict[str, Any]] = field(default_factory=list)
    review: dict[str, Any] = field(default_factory=dict)
    history: list[dict[str, Any]] = field(default_factory=list)
    chosen: int | None = None
    dropped: str | None = None

    @property
    def text(self) -> str | None:
        return self.variants[self.chosen]["texto"] if self.chosen is not None else None

    @property
    def hook_type(self) -> str | None:
        return self.variants[self.chosen]["tipo_gancho"] if self.chosen is not None else None

    @property
    def hook(self) -> dict[str, Any] | None:
        return hook_used(self.text, self.facts.get("ganchos") or [])


def _facts_for_model(facts: dict[str, Any]) -> dict[str, Any]:
    """The facts without what the writer must never echo (URLs, ids)."""
    def strip(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: strip(v) for k, v in value.items() if k not in ("url", "listing_id", "verificado")}
        if isinstance(value, list):
            return [strip(v) for v in value]
        return value
    return strip(facts)


# Validation messages say the car, its price, how many look-alikes and the range: our own words confused an
# agency («No entiendo este mensaje», 05/12/2026), so they are stopped before the reviewer sees them.
_VALIDATION_JARGON = (
    (re.compile(r"mediana", re.I), "usa «mediana»"),
    (re.compile(r"\d\s?%"), "tiene un porcentaje"),
    (re.compile(r"declara|pendiente", re.I), "habla de los que declaran detalles"),
    (re.compile(r"la mitad", re.I), "dice «la mitad» en vez de «la mayoría»"),
    (re.compile(r"15 d[ií]as|gratis|andando|prueba", re.I), "ofrece algo"),
)


def validation_problems(text: str) -> list[str]:
    return [problem for pattern, problem in _VALIDATION_JARGON if pattern.search(text or "")]


def _checked(job: Job) -> None:
    for v in job.variants:
        problems = rules.check(v.get("texto", ""), job.facts, hook_type=v.get("tipo_gancho"))
        if MODE == "validacion":
            problems += validation_problems(v.get("texto", ""))
        v["problemas_automaticos"] = problems


def draft(jobs: list[Job], *, examples: list[dict[str, Any]], call: Callable[[claude.Call], dict],
          feedback: dict[str, str] | None = None) -> None:
    payload = {
        "ejemplos_que_obtuvieron_respuesta": examples or [FALLBACK_EXAMPLE],
        "prospectos": [{"prospecto": j.pid, "hechos": _facts_for_model(j.facts),
                        **({"version_anterior": [{"tipo_gancho": v["tipo_gancho"], "texto": v["texto"]}
                                                 for v in j.variants],
                            "pedido_de_correccion": feedback[j.pid]} if feedback and j.pid in feedback else {})}
                       for j in jobs],
    }
    out = call(claude.Call(system=_system(WRITER_SYSTEM, VALIDATION_WRITER), user=json.dumps(payload, ensure_ascii=False, default=str),
                           schema=DRAFT_SCHEMA, model=WRITER_MODEL, effort="high"))
    by = {m.get("prospecto"): m for m in out.get("mensajes", [])}
    for j in jobs:
        m = by.get(j.pid)
        if j.variants:
            j.history.append({"variantes": j.variants, "revision": j.review})
        j.variants = [{"tipo_gancho": v["tipo_gancho"], "texto": v["texto"].strip()}
                      for v in (m or {}).get("variantes", [])][:2]
        if len(j.variants) < 2:
            j.dropped = "la redacción no devolvió dos variantes"
        _checked(j)


def review(jobs: list[Job], *, call: Callable[[claude.Call], dict], last: bool) -> None:
    payload = {
        "ultima_revision": last,
        "prospectos": [{"prospecto": j.pid, "hechos": _facts_for_model(j.facts),
                        "variantes": [{"indice": i, **v} for i, v in enumerate(j.variants)]} for j in jobs],
    }
    out = call(claude.Call(system=_system(REVIEWER_SYSTEM, VALIDATION_REVIEWER), user=json.dumps(payload, ensure_ascii=False, default=str),
                           schema=REVIEW_SCHEMA, model=REVIEWER_MODEL, effort="high"))
    by = {r.get("prospecto"): r for r in out.get("revisiones", [])}
    for j in jobs:
        r = by.get(j.pid) or {"decision": "descartar", "problemas": ["la revisión no lo devolvió"],
                              "instrucciones": "", "por_que": "", "variante_elegida": None}
        j.review = r
        idx = r.get("variante_elegida")
        if r["decision"] == "elegir" and idx in (0, 1) and idx < len(j.variants) \
                and not j.variants[idx]["problemas_automaticos"]:
            j.chosen = idx
        elif r["decision"] == "elegir":
            # It chose a variant the hard rules reject: that is not a pass.
            r["decision"] = "descartar" if last else "reescribir"
            r["instrucciones"] = (r.get("instrucciones") or "") + " Problemas automáticos: " + "; ".join(
                p for v in j.variants for p in v["problemas_automaticos"])


def write_all(jobs: list[Job], *, examples: list[dict[str, Any]], call: Callable[[claude.Call], dict],
              batch: int = 6, log: Callable[[str], None] = print) -> None:
    """Fills chosen/dropped on every job."""
    for start in range(0, len(jobs), batch):
        part = [j for j in jobs[start:start + batch] if not j.dropped]
        if not part:
            continue
        log(f"  redactando {len(part)} (tanda {start // batch + 1})")
        _guard(lambda: draft(part, examples=examples, call=call), part, "redacción")
        ready = [j for j in part if not j.dropped]
        _guard(lambda: review(ready, call=call, last=False), ready, "revisión")
        again = [j for j in ready if j.chosen is None and not j.dropped and j.review.get("decision") == "reescribir"]
        for j in ready:
            if j.chosen is None and not j.dropped and j.review.get("decision") != "reescribir":
                j.dropped = "la revisión lo descartó: " + "; ".join(j.review.get("problemas") or [])
        if again:
            log(f"  reescribiendo {len(again)}")
            feedback = {j.pid: _feedback(j) for j in again}
            _guard(lambda: draft(again, examples=examples, call=call, feedback=feedback), again, "reescritura")
            ready2 = [j for j in again if not j.dropped]
            _guard(lambda: review(ready2, call=call, last=True), ready2, "segunda revisión")
            for j in ready2:
                if j.chosen is None and not j.dropped:
                    j.dropped = "no pasó la segunda revisión: " + "; ".join(j.review.get("problemas") or [])


def _feedback(job: Job) -> str:
    auto = sorted({p for v in job.variants for p in v.get("problemas_automaticos", [])})
    parts = [job.review.get("instrucciones") or ""]
    if job.review.get("problemas"):
        parts.append("Problemas: " + "; ".join(job.review["problemas"]))
    if auto:
        parts.append("Control automático: " + "; ".join(auto))
    return " ".join(p for p in parts if p).strip()


def _guard(fn: Callable[[], None], jobs: Iterable[Job], stage: str) -> None:
    try:
        fn()
    except claude.ClaudeError as error:
        for j in jobs:
            if not j.dropped and j.chosen is None:
                j.dropped = f"falló la {stage}: {error}"
