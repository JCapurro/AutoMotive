from __future__ import annotations

import asyncio
import logging
import math
import re
import unicodedata
from collections.abc import Awaitable, Callable, Iterable
from typing import Any

import httpx
from http_clients import async_client

import db
from config import GEOCODING_ENABLED, GEOCODING_USER_AGENT


log = logging.getLogger("geo")

Coords = tuple[float, float]
GeocodeFn = Callable[[str], Awaitable[Coords | None]]

_EARTH_RADIUS_KM = 6371.0088
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def _strip_accents(value: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", value)
        if not unicodedata.combining(ch)
    )


def normalize_location_query(value: str | None) -> str:
    if not value:
        return ""
    s = _strip_accents(value).lower()
    s = s.replace("bs.as.", "buenos aires")
    s = s.replace("bs. as.", "buenos aires")
    s = s.replace("bs as", "buenos aires")
    s = s.replace("gba", "g b a")
    s = s.replace("c.a.b.a.", "caba")
    s = _NON_ALNUM_RE.sub(" ", s)
    return " ".join(s.split())


_KNOWN_LOCATIONS_RAW: dict[str, Coords] = {
    "argentina": (-38.4161, -63.6167),
    "buenos aires": (-34.6037, -58.3816),
    "capital federal": (-34.6037, -58.3816),
    "caba": (-34.6037, -58.3816),
    "ciudad autonoma de buenos aires": (-34.6037, -58.3816),
    # Facebook Marketplace writes "Ciudad de Buenos Aires, CF"; Nominatim
    # doesn't find it, and "buenos aires" alone is only a province fallback.
    "ciudad de buenos aires": (-34.6037, -58.3816),
    "la plata": (-34.9205, -57.9536),
    "mar del plata": (-38.0055, -57.5426),
    "bahia blanca": (-38.7183, -62.2663),
    # GBA Norte
    "del viso": (-34.4500, -58.8000),
    "pilar": (-34.4587, -58.9142),
    "san isidro": (-34.4708, -58.5286),
    "tigre": (-34.4261, -58.5796),
    "vicente lopez": (-34.5299, -58.4742),
    "san fernando": (-34.4416, -58.5598),
    "escobar": (-34.3494, -58.7916),
    "ingeniero maschwitz": (-34.3817, -58.7411),
    "maschwitz": (-34.3817, -58.7411),
    "san martin": (-34.5763, -58.5364),
    "general san martin": (-34.5763, -58.5364),
    "tres de febrero": (-34.6053, -58.5630),
    "caseros": (-34.6047, -58.5640),
    "munro": (-34.5273, -58.5224),
    "florida": (-34.5269, -58.4989),
    "olivos": (-34.5102, -58.4922),
    "boulogne": (-34.4991, -58.5644),
    "boulogne sur mer": (-34.4991, -58.5644),
    "beccar": (-34.4625, -58.5234),
    "acassuso": (-34.4712, -58.5018),
    "martinez": (-34.4865, -58.5007),
    "bella vista": (-34.5727, -58.6928),
    "don torcuato": (-34.4906, -58.6181),
    "general rodriguez": (-34.6072, -58.9489),
    "jose c paz": (-34.5167, -58.7667),
    "san miguel": (-34.5460, -58.7128),
    "malvinas argentinas": (-34.4950, -58.6925),
    "victoria": (-34.4533, -58.5483),
    "nordelta": (-34.4022, -58.6483),
    # GBA Oeste
    "moron": (-34.6534, -58.6198),
    "la matanza": (-34.7086, -58.6306),
    "ituzaingo": (-34.6584, -58.6691),
    "castelar": (-34.6494, -58.6448),
    "hurlingham": (-34.5897, -58.6394),
    "merlo": (-34.6664, -58.7282),
    "moreno": (-34.6334, -58.7895),
    "ramos mejia": (-34.6447, -58.5697),
    "ciudadela": (-34.6406, -58.5400),
    "haedo": (-34.6400, -58.5917),
    "san justo": (-34.6764, -58.5614),
    "gregorio de laferrere": (-34.7488, -58.6063),
    "san antonio de padua": (-34.6692, -58.7142),
    "padua": (-34.6692, -58.7142),
    "lujan": (-34.5703, -59.1051),
    # GBA Sur
    "quilmes": (-34.7203, -58.2545),
    "avellaneda": (-34.6611, -58.3669),
    "lanus": (-34.7058, -58.3917),
    "lomas de zamora": (-34.7612, -58.4302),
    "banfield": (-34.7424, -58.4015),
    "adrogue": (-34.7989, -58.3897),
    "almirante brown": (-34.8008, -58.3936),
    "berazategui": (-34.7644, -58.2125),
    "florencio varela": (-34.8005, -58.2770),
    "ezeiza": (-34.8553, -58.5238),
    "esteban echeverria": (-34.8067, -58.4783),
    "bernal": (-34.7110, -58.2823),
    "el pato": (-34.9183, -58.2522),
    "glew": (-34.8967, -58.3753),
    # Zonas genericas (ranking inferior)
    "g b a norte": (-34.4708, -58.5286),
    "g b a oeste": (-34.6534, -58.6198),
    "g b a sur": (-34.7203, -58.2545),
    "zona norte": (-34.4708, -58.5286),
    "zona oeste": (-34.6534, -58.6198),
    "zona sur": (-34.7203, -58.2545),
    # Bs.As. interior
    "chascomus": (-35.5734, -58.0103),
    "olavarria": (-36.8975, -60.3220),
    "tandil": (-37.3217, -59.1332),
    "junin": (-34.5934, -60.9486),
    "pergamino": (-33.8983, -60.5749),
    "arrecifes": (-34.0613, -60.1041),
    "zarate": (-34.0942, -59.0273),
    "campana": (-34.1670, -58.9601),
    "san pedro": (-33.6800, -59.6700),
    "baradero": (-33.8051, -59.5057),
    "lobos": (-35.1881, -59.0915),
    "mercedes": (-34.6517, -59.4317),
    # Resto del pais
    "cordoba": (-31.4201, -64.1888),
    "rosario": (-32.9442, -60.6505),
    "santa fe": (-31.6107, -60.6973),
    "rafaela": (-31.2503, -61.4864),
    "humboldt": (-31.0464, -60.8514),
    "mendoza": (-32.8895, -68.8458),
    "san miguel de tucuman": (-26.8083, -65.2176),
    "tucuman": (-26.8083, -65.2176),
    "salta": (-24.7821, -65.4232),
    "san juan": (-31.5375, -68.5364),
    "san luis": (-33.3017, -66.3378),
    "parana": (-31.7413, -60.5115),
    "entre rios": (-31.7747, -60.4956),
    "corrientes": (-27.4692, -58.8306),
    "resistencia": (-27.4519, -58.9867),
    "posadas": (-27.3621, -55.9009),
    "neuquen": (-38.9516, -68.0591),
    "rio negro": (-40.8135, -63.0000),
    "bariloche": (-41.1335, -71.3103),
    "viedma": (-40.8135, -62.9967),
    "chubut": (-43.2934, -65.1115),
    "comodoro rivadavia": (-45.8641, -67.4966),
    "santa cruz": (-51.6230, -69.2168),
    "rio gallegos": (-51.6230, -69.2168),
    "jujuy": (-24.1858, -65.2995),
    "san salvador de jujuy": (-24.1858, -65.2995),
    "formosa": (-26.1849, -58.1731),
    "catamarca": (-28.4696, -65.7852),
    "la rioja": (-29.4135, -66.8565),
    "la pampa": (-36.6208, -64.2906),
    "santa rosa": (-36.6208, -64.2906),
    "santiago del estero": (-27.7834, -64.2642),
    "ushuaia": (-54.8019, -68.3030),
    "tierra del fuego": (-54.8019, -68.3030),
    # Cuyo departments (their seats), as deRuedas locates its ads:
    # "<departamento> <provincia>". Luján, Junín, San Martín, Rivadavia or
    # Santa Rosa are also towns 1000 km away, so those carry the province.
    "capital mendoza": (-32.8895, -68.8458),
    "godoy cruz": (-32.9286, -68.8351),
    "guaymallen": (-32.9000, -68.7833),
    "las heras mendoza": (-32.8500, -68.8167),
    "lujan de cuyo": (-33.0350, -68.8780),
    "maipu mendoza": (-32.9833, -68.7833),
    "san martin mendoza": (-33.0811, -68.4681),
    "junin mendoza": (-33.1500, -68.4833),
    "rivadavia mendoza": (-33.1833, -68.4667),
    "santa rosa mendoza": (-33.2500, -68.1500),
    "la paz mendoza": (-33.4667, -67.5500),
    "lavalle mendoza": (-32.7167, -68.6000),
    "tunuyan": (-33.5766, -69.0140),
    "tupungato": (-33.3667, -69.1500),
    "san carlos mendoza": (-33.7667, -69.0500),
    "san rafael": (-34.6177, -68.3301),
    "general alvear mendoza": (-34.9667, -67.7000),
    "malargue": (-35.4755, -69.5843),
    "capital san juan": (-31.5375, -68.5364),
    "rawson san juan": (-31.5833, -68.5500),
    "rivadavia san juan": (-31.5333, -68.6000),
    "chimbas san juan": (-31.4833, -68.5333),
    "santa lucia san juan": (-31.5333, -68.5000),
    "pocito san juan": (-31.6500, -68.5833),
    "san martin san juan": (-31.5167, -68.3500),
    "caucete san juan": (-31.6518, -68.2811),
    "albardon san juan": (-31.4333, -68.5333),
    "angaco san juan": (-31.4500, -68.4000),
    "9 de julio san juan": (-31.6667, -68.3833),
    "25 de mayo san juan": (-31.7333, -68.3167),
    "sarmiento san juan": (-31.9833, -68.4333),
    "jachal san juan": (-30.2406, -68.7469),
    "iglesia san juan": (-30.2167, -69.1333),
    "calingasta san juan": (-31.4667, -69.4167),
    "ullum san juan": (-31.4667, -68.7500),
    "zonda san juan": (-31.5500, -68.7333),
    "valle fertil san juan": (-30.6333, -67.4667),
    "capital san luis": (-33.3017, -66.3378),
    "pueyrredon san luis": (-33.3017, -66.3378),
    "pedernera san luis": (-33.6757, -65.4578),
    "chacabuco san luis": (-32.5600, -65.2450),
    "junin san luis": (-32.3431, -65.2053),
    "ayacucho san luis": (-32.6000, -66.1333),
    "belgrano san luis": (-32.6667, -66.4500),
    "pringles san luis": (-33.0500, -65.6167),
    "dupuy san luis": (-34.7500, -65.2500),
    "san martin san luis": (-32.4167, -65.6833),
    "capital cordoba": (-31.4201, -64.1888),
    # Córdoba and Santa Fe departments named like a GBA town (their seats).
    # Never a bare "san martin cordoba": it ties with "general san martin".
    "san justo cordoba": (-31.4278, -62.0828),           # San Francisco
    "general san martin cordoba": (-32.4075, -63.2402),  # Villa María
    "san justo santa fe": (-30.7891, -60.5919),          # San Justo
    "san martin santa fe": (-31.7676, -61.8285),         # Sastre
    "chacabuco buenos aires": (-34.6417, -60.4731),
    # Towns Mercado Libre, Autocosmos and rosariogarage write as "<town>, Buenos
    # Aires" once clean_location_text() drops their region decoration. Always
    # with the province: "San Vicente" or "Azul" alone are also other places.
    "necochea buenos aires": (-38.5545, -58.7396),
    "chivilcoy buenos aires": (-34.8957, -60.0173),
    "san nicolas buenos aires": (-33.3358, -60.2250),
    "san nicolas de los arroyos buenos aires": (-33.3358, -60.2250),
    "roque perez buenos aires": (-35.4000, -59.3333),
    "las flores buenos aires": (-36.0167, -59.1000),
    "san vicente buenos aires": (-35.0250, -58.4228),
    "san antonio de areco buenos aires": (-34.2500, -59.4667),
    "azul buenos aires": (-36.7770, -59.8585),
    "balcarce buenos aires": (-37.8467, -58.2556),
    "tres arroyos buenos aires": (-38.3739, -60.2798),
    "bragado buenos aires": (-35.1167, -60.4833),
    "berisso buenos aires": (-34.8731, -57.8856),
    "mar de ajo buenos aires": (-36.7186, -56.6764),
    "ramallo buenos aires": (-33.4833, -60.0167),
    "rojas buenos aires": (-34.1944, -60.7333),
    "san andres de giles buenos aires": (-34.4500, -59.4500),
    "carlos casares buenos aires": (-35.6167, -61.3667),
    "navarro buenos aires": (-34.6833, -59.2833),
    "general madariaga buenos aires": (-37.0000, -57.1333),
    "canuelas buenos aires": (-35.0500, -58.7500),
    "marcos paz buenos aires": (-34.7833, -58.8333),
    "la tablada buenos aires": (-34.6906, -58.5272),
    "villa ballester buenos aires": (-34.5500, -58.5500),
    "wilde buenos aires": (-34.7000, -58.3167),
    "grand bourg buenos aires": (-34.4800, -58.7300),
    "fray luis beltran santa fe": (-32.8167, -60.7333),
    # Nominatim put "Monte, Buenos Aires" in Tierra del Fuego.
    "monte buenos aires": (-35.4472, -58.8083),
    # Facebook towns ("Centenario, NQ" once expand_province_code spells it
    # out) that Nominatim misses or misplaces (Centenario: 90 km west).
    "centenario neuquen": (-38.8292, -68.1311),
    "plottier neuquen": (-38.9500, -68.2333),
    "villa santos tesei buenos aires": (-34.6150, -58.6400),
    "villa gobernador udaondo buenos aires": (-34.6250, -58.6900),
    "jose leon suarez": (-34.5328, -58.5797),
}
# deRuedas also writes "Capital, <Provincia>" for the other provinces. Left to
# Nominatim, "Capital, Santa Fe" landed in San Juan. Never Buenos Aires: CABA
# or La Plata is ambiguous there, so it stays with the geocoder.
for _province, _capital in (
        ("santa fe", "santa fe"), ("entre rios", "parana"), ("tucuman", "tucuman"),
        ("salta", "salta"), ("jujuy", "jujuy"), ("catamarca", "catamarca"),
        ("la rioja", "la rioja"), ("santiago del estero", "santiago del estero"),
        ("corrientes", "corrientes"), ("chaco", "resistencia"), ("misiones", "posadas"),
        ("formosa", "formosa"), ("neuquen", "neuquen"), ("rio negro", "viedma"),
        ("la pampa", "santa rosa"), ("chubut", "chubut"), ("santa cruz", "rio gallegos"),
        ("tierra del fuego", "ushuaia")):
    _KNOWN_LOCATIONS_RAW[f"capital {_province}"] = _KNOWN_LOCATIONS_RAW[_capital]

KNOWN_LOCATIONS: dict[str, Coords] = {
    normalize_location_query(name): coords for name, coords in _KNOWN_LOCATIONS_RAW.items()
}

# When a listing string matches BOTH a specific city and a province-level
# fallback (e.g., "Munro - Buenos Aires" matches both "munro" and "buenos
# aires"), prefer the specific one. These broad keys lose the tiebreak.
_PROVINCE_FALLBACKS: set[str] = {
    normalize_location_query(name)
    for name in (
        "argentina", "buenos aires", "cordoba", "santa fe", "mendoza",
        "tucuman", "salta", "san juan", "san luis", "entre rios",
        "corrientes", "neuquen", "rio negro", "chubut", "santa cruz",
        "jujuy", "formosa", "catamarca", "la rioja", "la pampa",
        "santiago del estero", "tierra del fuego",
        "g b a norte", "g b a oeste", "g b a sur",
        "zona norte", "zona oeste", "zona sur",
    )
}

_VEHICLE_TERMS = {
    "ford", "chevrolet", "volkswagen", "vw", "toyota", "fiat", "renault",
    "peugeot", "citroen", "honda", "nissan", "jeep", "mercedes", "benz",
    "audi", "bmw", "fiesta", "onix", "gol", "trend", "ka", "polo",
    "yaris", "corolla", "ranger", "hilux", "cruze",
}
_DISTANCE_NOISE_RE = re.compile(
    r"\b\d+(?:\s+\d+)?\s*(?:mil\s+)?(?:km|kilometros?|miles?)\b"
)
_YEAR_TOKEN_RE = re.compile(r"\b(19[8-9]\d|20[0-3]\d)\b")


def _looks_like_non_location_query(normalized: str) -> bool:
    """Reject card noise before it can spend Nominatim quota."""
    if _DISTANCE_NOISE_RE.search(normalized):
        return True
    tokens = set(normalized.split())
    return bool(_YEAR_TOKEN_RE.search(normalized) and tokens.intersection(_VEHICLE_TERMS))


def _fallback_can_stand_alone(normalized: str, fallback_key: str) -> bool:
    """Allow broad fallbacks only for exact or duplicate broad labels."""
    tokens = normalized.split()
    key_tokens = set(fallback_key.split())
    return bool(tokens) and all(token in key_tokens for token in tokens)


_NOT_A_PLACE = {"recien publicado", "publicado recientemente", "just listed", "recientemente"}
# Facebook Marketplace ends a place with its province's two-letter code
# ("Centenario, NQ", "Yerba Buena, TM"). Left as is, "neuquen nq" is neither a
# known place nor something Nominatim finds. The codes as Facebook writes them.
FACEBOOK_PROVINCE_CODES: dict[str, str] = {
    "BA": "Buenos Aires", "CF": "Ciudad de Buenos Aires", "CB": "Córdoba",
    "SF": "Santa Fe", "MZ": "Mendoza", "ER": "Entre Ríos", "CC": "Chaco",
    "CN": "Corrientes", "NQ": "Neuquén", "RN": "Río Negro", "TM": "Tucumán",
    "SA": "Salta", "JY": "Jujuy", "FM": "Formosa", "SJ": "San Juan",
    "SL": "San Luis", "LP": "La Pampa", "LR": "La Rioja", "CT": "Catamarca",
    "SE": "Santiago del Estero", "MN": "Misiones", "CH": "Chubut",
    "SC": "Santa Cruz", "TF": "Tierra del Fuego",
}
_PROVINCE_CODE_RE = re.compile(r",\s*([A-Z]{2})\s*$")
# Abbreviations a place name carries that Nominatim doesn't expand.
_PLACE_ABBREVIATIONS = {"ing": "ingeniero", "dr": "doctor", "gral": "general", "pte": "presidente",
                        "cnel": "coronel", "tte": "teniente", "sgto": "sargento", "sta": "santa",
                        "sto": "santo"}
# A make, a model or a part in the text: a listing title (Facebook puts the
# title of a part's ad where the place goes), not a place. "mercedes" is also a
# town (Mercedes, Buenos Aires): never on its own here.
_TITLE_TERMS = (_VEHICLE_TERMS | {
    "citroen", "kia", "hyundai", "chery", "suzuki", "mitsubishi", "dodge", "ram", "chrysler",
    "mini", "cooper", "renegade", "compass", "camaro", "corsa", "palio", "versa", "march",
    "falcon", "kuga", "astra", "meriva", "prisma", "cobalt", "civic", "vento", "bora",
    "suran", "virtus", "amarok", "ecosport", "focus", "mondeo", "bronco", "f100",
    "repuesto", "repuestos", "auxilio", "llanta", "llantas", "embrague", "radiador",
    "bisagra", "bisagras", "paragolpe", "optica", "butaca", "vendo", "permuto", "oportunidad",
    "financiacion", "oferta", "original", "juguete", "escala",
}) - {"mercedes"}
_TITLE_LIKE_RE = re.compile(r"^(?:19[6-9]\d|20[0-3]\d)\s+[a-z]")
_AMBA_RE = re.compile(r"\(\s*a\.?\s*m\.?\s*b\.?\s*a\.?\s*\)", re.IGNORECASE)
# rosariogarage: "Fray Luis Beltran ,est.tte.cnl.l.beltran, Santa Fe" (a station slug in the middle).
_STATION_RE = re.compile(r"\s*,\s*est\.[^,]*", re.IGNORECASE)
# Mercado Libre: "Necochea - Bs.As. Costa Atlántica", "Cañuelas - Buenos Aires Interior".
_ML_REGION_RE = re.compile(
    r"\s+-\s+(?:buenos aires interior|bs\.?\s*as\.?\s*(?:interior|costa atl[aá]ntica))\s*$", re.IGNORECASE)


def is_not_a_place(value: str | None) -> bool:
    """A card line the collector took for a location that isn't one: a
    publication cue ("Recién publicado") or a listing title ("2017 Ford ...",
    "Bisagra de capot Peugeot 308/408"). A text that ends in a Facebook
    province code ("Mercedes, BA") is a place."""
    normalized = normalize_location_query(value)
    if not normalized:
        return False
    if (normalized in _NOT_A_PLACE or _TITLE_LIKE_RE.match(normalized)
            or _looks_like_non_location_query(normalized)):
        return True
    return not _PROVINCE_CODE_RE.search(value or "") and bool(set(normalized.split()) & _TITLE_TERMS)


def expand_province_code(value: str) -> str:
    """"Centenario, NQ" → "Centenario, Neuquén"; any other text as it is."""
    m = _PROVINCE_CODE_RE.search(value)
    province = FACEBOOK_PROVINCE_CODES.get(m.group(1)) if m else None
    return f"{value[:m.start()]}, {province}" if province else value


def clean_location_text(value: str | None) -> str | None:
    """The place a source's location text names, without the source's own
    decoration. None when the text is not a place at all."""
    if not value or not value.strip() or is_not_a_place(value):
        return None
    text = _AMBA_RE.sub("", value)
    text = _STATION_RE.sub("", text)
    text = _ML_REGION_RE.sub(", Buenos Aires", text)
    text = re.sub(r"\s+,", ",", text)
    text = re.sub(r"\s{2,}", " ", text).strip(" ,")
    return text or None


# Dealer sources that do not say where a unit is: the town the source sells in.
# Coordinates only, never shown as the listing's location_text.
SOURCE_DEFAULT_LOCATIONS: dict[str, str] = {
    "rosariogarage": "Rosario, Santa Fe",
}
# Sources that read their feed around a place (Facebook Marketplace, by city):
# a listing without a place of its own gets the center of the area of the
# target that found it (normalization.listing.Target.area), as coordinates only.
AREA_DEFAULT_SOURCES: frozenset[str] = frozenset({"facebook"})


def known_location(name: str | None) -> Coords | None:
    """The coordinates of a place of the known table, without the network."""
    return _lookup_known_location(name) if name else None


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2 * _EARTH_RADIUS_KM * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _lookup_known_location(query: str) -> Coords | None:
    normalized = normalize_location_query(query)
    if not normalized:
        return None
    if normalized in KNOWN_LOCATIONS:
        return KNOWN_LOCATIONS[normalized]

    matches: list[tuple[int, str, Coords, bool]] = []  # (key_len, key, coords, is_specific)
    for key, coords in KNOWN_LOCATIONS.items():
        if key and re.search(rf"\b{re.escape(key)}\b", normalized):
            is_specific = key not in _PROVINCE_FALLBACKS
            matches.append((len(key), key, coords, is_specific))
    if not matches:
        return None
    # Specific city beats province-level fallback ("Munro - Buenos Aires" → Munro)
    specific = [m for m in matches if m[3]]
    if specific:
        return max(specific, key=lambda item: item[0])[2]

    fallback = max(matches, key=lambda item: item[0])
    if _fallback_can_stand_alone(normalized, fallback[1]):
        return fallback[2]
    return None


def nearest_known_location_name(lat: float, lon: float, names: Iterable[str]) -> str | None:
    best_name: str | None = None
    best_distance: float | None = None
    for name in names:
        coords = _lookup_known_location(name)
        if not coords:
            continue
        distance = haversine_km(lat, lon, coords[0], coords[1])
        if best_distance is None or distance < best_distance:
            best_name = name
            best_distance = distance
    return best_name


def _expanded_query(clean: str) -> str:
    """The query with Facebook's province code and the place abbreviations
    spelled out: "Ing. Pablo Nogués, BA" → "ingeniero pablo nogues buenos aires"."""
    query = normalize_location_query(expand_province_code(clean))
    return " ".join(_PLACE_ABBREVIATIONS.get(token, token) for token in query.split())


async def geocode_location(location: str) -> Coords | None:
    clean = clean_location_text(location)
    query = normalize_location_query(clean)
    if not query:
        return None
    # The text as it is first (what the cache already holds: "pilar ba"), then
    # spelled out (expand_province_code), which is what Nominatim gets.
    expanded = _expanded_query(clean)

    for candidate in dict.fromkeys((query, expanded)):
        if known := _lookup_known_location(candidate):
            return known

    if _looks_like_non_location_query(query):
        return None

    for candidate in dict.fromkeys((query, expanded)):
        if cached := await db.get_geocode_cache(candidate):
            return cached
    query = expanded

    # If we recently tried this query and Nominatim said "no" (or 429'd us),
    # don't keep hammering — the negative cache TTL will let us retry later.
    if await db.has_fresh_geocode_failure(query):
        return None

    if not GEOCODING_ENABLED:
        return None

    coords = await _geocode_nominatim(query)
    if coords:
        await db.set_geocode_cache(query, coords[0], coords[1], "nominatim")
    else:
        await db.set_geocode_cache_failure(query, "nominatim")
    return coords


# Nominatim public-policy: "absolute maximum 1 request per second". We add a
# small margin and serialize calls across this process via a module-level
# lock + last-call timestamp.
_NOMINATIM_MIN_INTERVAL = 1.1
_nominatim_lock = asyncio.Lock()
_nominatim_last_call = 0.0


async def _geocode_nominatim(query: str) -> Coords | None:
    global _nominatim_last_call
    params = {
        "q": f"{query}, Argentina",
        "format": "jsonv2",
        "limit": "1",
        "countrycodes": "ar",
    }
    headers = {"User-Agent": GEOCODING_USER_AGENT or "AutoMotiveAlerts/1.0"}
    async with _nominatim_lock:
        loop = asyncio.get_running_loop()
        elapsed = loop.time() - _nominatim_last_call
        if elapsed < _NOMINATIM_MIN_INTERVAL:
            await asyncio.sleep(_NOMINATIM_MIN_INTERVAL - elapsed)
        try:
            async with async_client(timeout=8.0, headers=headers) as client:
                response = await client.get(
                    "https://nominatim.openstreetmap.org/search", params=params
                )
                response.raise_for_status()
                data: list[dict[str, Any]] = response.json()
        except Exception as exc:
            log.warning("geocoding failed for %r: %s", query, exc)
            _nominatim_last_call = loop.time()
            return None
        finally:
            _nominatim_last_call = loop.time()

    if not data:
        return None
    try:
        return float(data[0]["lat"]), float(data[0]["lon"])
    except (KeyError, TypeError, ValueError):
        return None


def _origin_from_filters(filters: dict) -> Coords | None:
    try:
        lat = float(filters["origin_lat"])
        lon = float(filters["origin_lon"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon


def _radius_from_filters(filters: dict) -> float | None:
    try:
        radius = float(filters["radio_km"])
    except (KeyError, TypeError, ValueError):
        return None
    return radius if radius > 0 else None


async def filter_listings_by_radius(
    listings: Iterable[Any],
    filters: dict,
    *,
    geocode_fn: GeocodeFn = geocode_location,
) -> list[Any]:
    origin = _origin_from_filters(filters)
    radius = _radius_from_filters(filters)
    items = list(listings)
    if not origin or radius is None:
        return items

    out: list[Any] = []
    cache: dict[str, Coords | None] = {}
    for item in items:
        location = getattr(item, "ubicacion", None)
        if not location:
            if getattr(item, "source", None) == "kavak":
                out.append(item)
            continue
        if location not in cache:
            cache[location] = await geocode_fn(location)
        coords = cache[location]
        if not coords:
            continue
        distance = haversine_km(origin[0], origin[1], coords[0], coords[1])
        if distance <= radius:
            extra = getattr(item, "extra", None)
            if isinstance(extra, dict):
                extra["distance_km"] = round(distance, 1)
            out.append(item)
    return out
