"""Kavak Argentina scraper.

Search reads `/ar/usados/{marca-modelo}` with plain GETs: the pages are
rendered on the server, 30 cars each, `?page=N` from 0, and the model page
lists every car of the model, whatever its order, so reading all of it
misses no new arrival. (The first versions drove the headless browser and
scrolled and stopped at 30 cars, so a model with more lost the rest:
COVERAGE_VERSION 2.) Each card links to `/ar/venta/{slug}` (marca,
modelo, version, year) and carries the car's numeric id in `data-testid`;
the slug is shared by every car of the same version and year, so the id is
the listing id and the detail URL is `/ar/venta/{slug}?id={id}`.

Item pages are server-rendered with schema.org JSON-LD and read with a plain
GET. When a car is sold Kavak serves another car of the same model at that
URL, so fetch_detail compares the page's canonical slug with the one asked for.

Prices are the cash price (26/12/2026; before, the financed one, lower): see
FINANCED_ONLY for how cards and pages show each.

A target by body type (docs/CARROCERIA.md) reads `/ar/usados/{carroceria}`
the same way.

Since 06/11/2026 Kavak is an INVENTORY_TARGET: one target, without filters,
reads the whole catalog (`/ar/usados`, every page) for every search, and the
searches by model or by body type are matched from it. The search by make
and model (and by body type) stays for tools and probes.
"""
from __future__ import annotations
import asyncio
from dataclasses import dataclass, replace
import logging
import random
import re
import unicodedata
from urllib.parse import parse_qs, urlparse

from bs4 import BeautifulSoup

from .base import BaseScraper, CollectorBlocked, Listing, ListingDetail, SearchResults
from ._dates import publication_date
from ._http import Page, dedupe, fetch_page, slim_html, json_ld_of_type, soup, text_of, to_int
from normalization import body_type
from normalization.fx import usd_ars_rate


log = logging.getLogger("collectors.kavak")


_KM_RE = re.compile(r"([\d\.\,]+)\s*km", re.IGNORECASE)
_YEAR_RE = re.compile(r"\b(19[8-9]\d|20[0-3]\d)\b")
_PRICE_RE = re.compile(r"(US\$|u\$s|\$)\s*([\d\.\,]+)", re.IGNORECASE)
_TESTID_RE = re.compile(r"(\d{4,})$")
_CARD_SELECTOR = "a[data-testid][href*='/ar/venta/']"
# The slug's components are joined by "-", their words by "_": the body
# type is the one before the year ("…-16_se-hatchback-2018").
_SLUG_BODY_RE = re.compile(r"-([a-z_]+)-(?:19|20)\d{2}$")

# Kavak's "Carrocería" filter (/ar/usados/{value}, 15/10/2026) for each code
# it has. Its "camioneta" is an SUV or a pick-up: no code searches it.
BODY_TYPE_SLUGS = {"sedan": "sedan", "hatchback": "hatchback", "suv": "suv", "pickup": "pickup",
                   "rural": "wagon", "monovolumen": "minivan", "utilitario": "van"}


def _slug(s: str) -> str:
    s = s.lower().strip()
    # Every accent off: "Citroën" as citro-n (Kavak's own links say citroen, 06/11/2026).
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def _to_int(s: str) -> int | None:
    digits = re.sub(r"\D", "", s or "")
    return int(digits) if digits else None


def _venta_slug(url: str) -> str:
    return urlparse(url).path.rstrip("/").rsplit("/ar/venta/", 1)[-1]


def _slug_body(slug: str) -> str | None:
    """The body type the card's slug names, as Kavak writes it ("suv",
    "minivan", "wagon"), when it is one: normalization maps it."""
    m = _SLUG_BODY_RE.search(slug)
    return m.group(1) if m and body_type.from_source(m.group(1)) else None


def _parse_card(a) -> Listing | None:
    href = a.get("href") or ""
    if "/ar/venta/" not in href:
        return None
    full_url = (href if href.startswith("http") else "https://www.kavak.com" + href).split("?")[0]
    slug = _venta_slug(full_url)
    m = _TESTID_RE.search(a.get("data-testid") or "")
    car_id = m.group(1) if m else None
    lid = car_id or slug
    if not lid:
        return None

    # "Ford • Fiesta Kinetic Design" / "2018 • 106.000 km • 1.6 SE • Manual"
    header = text_of(a.select_one("h3"))
    subtitle = text_of(a.select_one("h3 + p")) or ""
    marca = modelo = None
    if header and "•" in header:
        marca, modelo = (p.strip() for p in header.split("•", 1))
    parts = [p.strip() for p in subtitle.split("•")]
    anio = next((int(m.group(1)) for p in parts if (m := _YEAR_RE.fullmatch(p))), None)
    km = next((_to_int(p) for p in parts if _KM_RE.search(p)), None)
    rest = [p for p in parts if p and not _YEAR_RE.fullmatch(p) and not _KM_RE.search(p)]
    transmision = rest[-1] if len(rest) >= 2 else None
    version = rest[0] if rest else None

    lines = [ln.strip() for ln in a.get_text("\n").splitlines() if ln.strip()]
    precio, moneda, cash_known = _card_price(lines)
    location = lines[-1] if lines and not _PRICE_RE.search(lines[-1]) and not _to_int(lines[-1]) else None

    title = " ".join(p for p in (marca, modelo, version, str(anio) if anio else None) if p) \
        or slug.replace("_", " ").replace("-", " ").title()
    img = a.select_one("img")
    return Listing(
        source="kavak",
        listing_id=lid,
        titulo=title[:200],
        url=f"{full_url}?id={car_id}" if car_id else full_url,
        precio=precio,
        moneda=moneda,
        marca=marca,
        modelo=modelo,
        version=version,
        anio=anio or (int(m.group(1)) if (m := _YEAR_RE.search(slug)) else None),
        km=km,
        transmision=transmision,
        carroceria=_slug_body(slug),
        ubicacion=location,
        vendedor="concesionaria",  # Kavak is dealer-only
        vendedor_nombre="Kavak",
        published_at=publication_date(a),
        imagenes=[img["src"]] if img and img.get("src") else [],
        atributos=({PRICE_BASIS: CASH} if precio is not None else {}) if cash_known else {FINANCED_ONLY: "1"},
    )


# Kavak publishes two prices per car: cash ("Precio contado") and with 45 % or
# more financed by Kavak Crédito, usually ~3 % lower. We store the cash price
# (26/12/2026; before, the lower one): the financed one makes Kavak look cheaper
# than it is and a promotion that changes it looks like a price move.
#
# The card's label says which one it shows (26/12/2026, 9 cars checked against
# their pages):
#   "Precio de contado" [struck $ A] $ B   cash; B is the current one (Outlet).
#   "Precio desde" $ A $ B (no Outlet)     financed B; the struck A is the cash
#                                          price ("Precio financiando desde 45%",
#                                          "¡Entrega Inmediata!").
#   "Precio desde" $ B                     financed B; the card doesn't show the
#                                          cash price (new arrivals): only the page.
#   "Outlet" "Precio desde" $ A $ B        financed B; A is the old list price,
#                                          not the cash promotion: only the page.
# (Until ~10/2026 a single price was labeled "Precio de contado".) A card whose
# cash price is only on its page carries FINANCED_ONLY: the collector reads the
# page (_cash_price_of) before the card goes anywhere.
FINANCED_ONLY = "_kavak_financed_only"
# Every cash price read carries attributes._price_basis = "contado": the rows stored before it hold the
# financed one, and pipeline/ingest stores the first cash price of each as a 'restate', not a rise.
PRICE_BASIS, CASH = "_price_basis", "contado"
_CASH_LABEL, _FROM_LABEL = "precio de contado", "precio desde"


def _amount(sym: str, num: str) -> tuple[float | None, str]:
    return float(_to_int(num) or 0) or None, "USD" if "us" in sym.lower() else "ARS"


def _card_price(lines: list[str]) -> tuple[float | None, str | None, bool]:
    """(price, currency, whether it is the cash price) of a card's text lines."""
    labels = [i for i, ln in enumerate(lines) if ln.lower().startswith((_CASH_LABEL, _FROM_LABEL))]
    start = labels[-1] if labels else 0
    prices = _PRICE_RE.findall(" ".join(lines[start:]))
    if not prices:
        return None, None, True
    if not labels:
        # A price under a label we don't know (Kavak renaming "Precio desde"): not taken for cash, or every
        # financed price would come in as a cash one, a ~3 % drop on each. Its page says (FINANCED_ONLY).
        return (*_amount(*prices[-1]), False)
    label = lines[start].lower()
    if label.startswith(_CASH_LABEL):
        return (*_amount(*prices[-1]), True)
    outlet = any(ln.lower() == "outlet" for ln in lines[:start])
    if len(prices) >= 2 and not outlet:
        return (*_amount(*prices[0]), True)
    return (*_amount(*prices[-1]), False)


def cash_price(doc) -> tuple[float | None, str | None]:
    """The page's "Precio contado $ [struck] $ current" block: its last amount,
    before "Precio financiando …". (None, None) when the page has no such block."""
    text = doc.get_text("\n", strip=True)
    start = text.find("Precio contado")
    if start < 0:
        return None, None
    end = text.find("Precio financiando", start)
    block = text[start:end if end > start else start + 200].replace("\n", " ")
    prices = _PRICE_RE.findall(block)
    return _amount(*prices[-1]) if prices else (None, None)


def parse_search(html: str) -> list[Listing]:
    doc = BeautifulSoup(html, "lxml")
    out: dict[str, Listing] = {}
    unlabeled = 0
    for a in doc.select(_CARD_SELECTOR):
        listing = _parse_card(a)
        if listing and listing.listing_id not in out:
            out[listing.listing_id] = listing
            unlabeled += listing.precio is not None and not _labeled(a)
    if unlabeled:
        log.warning("kavak: %d cards show a price under no known label (%r, %r): their cash price comes "
                    "from their pages", unlabeled, _CASH_LABEL, _FROM_LABEL)
    return list(out.values())


def _labeled(a) -> bool:
    return any(ln.strip().lower().startswith((_CASH_LABEL, _FROM_LABEL)) for ln in a.get_text("\n").splitlines())


def _shows_car(html: str, car_id: str) -> bool:
    """The page's data names the car it shows: …"car_id":549997,… (JSON, maybe escaped)."""
    return re.search(r'car_id\\*"\s*:\s*' + re.escape(car_id) + r'(?!\d)', html) is not None


def parse_detail(html: str, url: str, status: int = 200) -> ListingDetail:
    if status == 404:
        return ListingDetail(url, gone=True, gone_reason="404")
    doc = soup(html)
    car = json_ld_of_type(doc, "Car", "Vehicle")
    if not car:
        return ListingDetail(url, gone=True, gone_reason="sin vehículo en la página")
    asked = _venta_slug(url)
    served = _venta_slug(str(car.get("url") or ""))
    car_id = (parse_qs(urlparse(url).query).get("id") or [None])[0]
    if served != asked or (car_id and not _shows_car(html, car_id)):
        return ListingDetail(url, gone=True, gone_reason="la página muestra otro auto")

    offer = car.get("offers") or {}
    brand = car.get("brand") or {}
    engine = car.get("vehicleEngine") or {}
    images = car.get("image") or []
    # "106.000 km • Buenos Aires" under the title.
    location = None
    for line in doc.get_text("\n", strip=True).splitlines():
        if " km • " in line:
            location = line.split("•", 1)[1].strip()
            break
    # The JSON-LD offer is the financed price (26/12/2026): the cash one is the
    # "Precio contado" block, as the card's (see FINANCED_ONLY). Pages without it: the offer.
    precio, moneda = cash_price(doc)
    basis = {PRICE_BASIS: CASH} if precio is not None else {}
    if precio is None:
        precio = float(offer["price"]) if offer.get("price") else None
        moneda = {"ARS": "ARS", "USD": "USD"}.get(str(offer.get("priceCurrency") or "").upper())
    return ListingDetail(url, listing=Listing(
        source="kavak",
        listing_id=car_id or asked,
        titulo=str(car.get("name") or asked),
        url=url,
        precio=precio,
        moneda=moneda,
        marca=brand.get("name") if isinstance(brand, dict) else brand,
        modelo=car.get("model"),
        version=car.get("vehicleConfiguration"),
        anio=to_int(car.get("vehicleModelDate")),
        km=to_int((car.get("mileageFromOdometer") or {}).get("value")),
        transmision=car.get("vehicleTransmission"),
        combustible=engine.get("fuelType") if isinstance(engine, dict) else None,
        carroceria=car["bodyType"] if isinstance(car.get("bodyType"), str) else None,
        ubicacion=location,
        vendedor="concesionaria",
        vendedor_nombre="Kavak",
        published_at=publication_date(doc, structured=car),
        # The last JSON-LD image is a promotional banner, not the car.
        imagenes=dedupe([i for i in (images if isinstance(images, list) else [images])
                         if "BANNER" not in str(i).upper()]),
        atributos={**{k: str(car[k]) for k in ("bodyType", "color", "vehicleConfiguration")
                      if car.get(k)}, **basis},
    ))


class BodyTypeNotApplied(RuntimeError):
    """A /ar/usados page of a search by body type that doesn't show the filter
    applied. The run fails."""


@dataclass(frozen=True)
class ListState:
    """What a /ar/usados page says about itself in its Next.js flight data
    (JSON inside JS strings, quotes escaped): the body types of its applied
    filter, its page count and its result count."""
    body_types: frozenset[str]
    pages: int | None
    total: int | None


def list_state(html: str) -> ListState:
    text = html.replace('\\"', '"')
    active = re.search(r'"active":\[(.*?)\]', text)
    pages = re.search(r'"pagination":\{"pages":(\d+)', text)
    total = re.search(r'"resultsQuantity":"(\d[\d.]*) Resultados?"', text)
    return ListState(
        body_types=frozenset(re.findall(r'"key":"body_type","value":"([^"]+)"', active.group(1))
                             if active else ()),
        pages=int(pages.group(1)) if pages else None,
        total=to_int(total.group(1)) if total else None,
    )


def _searched_body_type(filters: dict) -> str | None:
    """The code a target by body type searches (docs/CARROCERIA.md):
    filters["carroceria"] without a make or model. None for any other search."""
    code = filters.get("carroceria")
    if not code or filters.get("marca") or filters.get("modelo"):
        return None
    return str(code)


async def _get_list(url: str) -> str:
    page = await fetch_page(url, timeout=45.0)
    if page.status in (403, 429):
        raise CollectorBlocked(f"kavak search: HTTP {page.status}; destination={url}")
    if page.status >= 400:
        raise RuntimeError(f"kavak search HTTP {page.status}: {url}")
    return page.html


async def _page_pause() -> None:
    await asyncio.sleep(random.uniform(2.0, 4.0))


# The cash price of each car whose card shows only the financed one, by (car
# id, card price): the page is read once per car and price, not on every pass.
# In memory: a restart reads them again (~90 pages, 26/12/2026).
_CASH_BY_CARD: dict[tuple[str, float], tuple[float, str | None]] = {}


async def _cash_price_of(listing: Listing) -> tuple[float, str | None] | None:
    """The cash price on the car's page, or None when it can't be read (the
    page fails, shows another car or has no "Precio contado")."""
    key = (listing.listing_id, listing.precio or 0.0)
    if key in _CASH_BY_CARD:
        return _CASH_BY_CARD[key]
    page = await fetch_page(listing.url)
    if page.status in (403, 429):
        raise CollectorBlocked(f"kavak detail: HTTP {page.status}; destination={listing.url}")
    if page.status >= 400:
        return None
    detail = parse_detail(page.html, listing.url, page.status)
    if detail.gone or not detail.listing or detail.listing.precio is None \
            or cash_price(soup(page.html))[0] is None:
        return None
    _CASH_BY_CARD[key] = (detail.listing.precio, detail.listing.moneda)
    return _CASH_BY_CARD[key]


async def resolve_cash_price(listing: Listing) -> bool:
    """A card that carries FINANCED_ONLY gets its page's cash price, or no
    price at all (a missing price never erases the stored one: pipeline/ingest.merge),
    so the financed one is never stored. Whether a page was read for it."""
    if not listing.atributos.pop(FINANCED_ONLY, None):
        return False
    cached = (listing.listing_id, listing.precio or 0.0) in _CASH_BY_CARD
    try:
        cash = await _cash_price_of(listing)
    except CollectorBlocked:
        raise
    except Exception as exc:  # a page that fails costs the price of this pass, not the run
        log.warning("kavak: cash price of %s: %s: %s", listing.listing_id, type(exc).__name__, exc)
        cash = None
    if cash is None:
        listing.precio = listing.moneda = None
    else:
        listing.precio, listing.moneda = cash
        listing.atributos[PRICE_BASIS] = CASH
    return not cached


class KavakScraper(BaseScraper):
    DETAIL_PARSER_VERSION = 3  # 3: the cash price ("Precio contado"), not the JSON-LD offer (financed)
    name = "kavak"
    SITE = "https://www.kavak.com"
    BODY_TYPES = frozenset(BODY_TYPE_SLUGS)
    # Reads /ar/usados/{make-model} to its last page, where before it stopped at
    # 30 cars (a second page was never loaded): the targets already in the pool
    # reload in silence (targets.sync_targets). Bump it if this read grows again.
    COVERAGE_VERSION = 2
    # One target reads the whole catalog (/ar/usados) for every search, and
    # ingest tells each car's model from its card: the cost no longer grows
    # with the models searched (06/11/2026: 1.326 cars, 45 pages, about 3
    # minutes a read). Without make/model hints the catalog resolves the cards
    # as the model pages did (95 of 95 stored cars, 06/11/2026).
    INVENTORY_TARGET = True
    # The pages a run reads at most: the whole catalog had 45 (1.326 cars) on
    # 06/11/2026, 47 on 15/10/2026; SUV 15 (422 cars). A catalog past it is a
    # partial read: raise it.
    MAX_PAGES = 80
    # Car pages a run reads at most for cash prices the cards don't show
    # (FINANCED_ONLY): ~90 after a restart, a few a pass after that (26/12/2026).
    # Past it a card goes without price this pass (the stored one stays).
    MAX_PRICE_PAGES = 150

    @staticmethod
    def matches_filters(item: Listing, f: dict) -> bool:
        filters = {k: v for k, v in f.items() if k != "vendedor"}
        wanted_currency = (filters.get("moneda") or "").upper()
        item_currency = (item.moneda or "").upper()
        if item.precio and wanted_currency and item_currency and wanted_currency != item_currency:
            rate = usd_ars_rate()
            if wanted_currency == "USD" and item_currency == "ARS":
                item = replace(item, precio=item.precio / rate, moneda="USD")
            elif wanted_currency == "ARS" and item_currency == "USD":
                item = replace(item, precio=item.precio * rate, moneda="ARS")
        return BaseScraper.matches_filters(item, filters)

    @staticmethod
    def _listing_slug(f: dict) -> str:
        """The /ar/usados/{slug} of a search by make and model ("" = the whole catalog)."""
        return "-".join(_slug(f[k]) for k in ("marca", "modelo") if f.get(k))

    async def search(self, filters: dict) -> SearchResults:
        if code := _searched_body_type(filters):
            slug = BODY_TYPE_SLUGS.get(code)
            if not slug:
                raise ValueError(f"kavak: no listing for body type {code!r}")
            return await self._read_pages(slug, filters, code)
        return await self._read_pages(self._listing_slug(filters), filters)

    async def _read_pages(self, slug: str, filters: dict, code: str | None = None) -> SearchResults:
        """The pages of /ar/usados/{slug} up to the count the first one states
        (or one without new cars), at most MAX_PAGES. A page holds 30 cars,
        `?page=N` from 0, server-rendered (the browser's scroll stopped at the first).
        A search that stops short is a partial read.

        With `code` (a target by body type), each card's slug names its body.
        A card whose slug doesn't gets the code, and only from a page that
        shows the filter applied; a page that doesn't show it fails the run:
        Kavak ignoring the filter would serve its whole catalog."""
        path = f"/ar/usados/{slug}" if slug else "/ar/usados"
        results = SearchResults()
        seen: set[str] = set()
        page, pages, price_pages = 0, None, 0
        try:
            while pages is None or page < pages:
                if page >= self.MAX_PAGES:
                    results.complete = False
                    results.reason = f"kavak: read the first {page} pages of {path}" + (f", of {pages}" if pages else "")
                    break
                if page:
                    await _page_pause()
                url = f"{self.SITE}{path}" + (f"?page={page}" if page else "")
                html = await _get_list(url)
                state = list_state(html)
                cards = parse_search(html)
                if not cards:
                    if page == 0 and state.total != 0:
                        raise RuntimeError(f"kavak: {url} shows no cars and doesn't say it has none")
                    break
                if code and slug not in state.body_types:
                    raise BodyTypeNotApplied(f"kavak: {url} doesn't show its body type filter applied")
                pages = pages or state.pages
                page += 1
                fresh = [c for c in cards if c.listing_id not in seen]
                if not fresh:
                    if pages is not None and page < pages:
                        results.complete, results.reason = False, "kavak: pagination repeated a page"
                    break
                for listing in fresh:
                    seen.add(listing.listing_id)
                    if FINANCED_ONLY in listing.atributos:
                        if price_pages >= self.MAX_PRICE_PAGES:
                            listing.atributos.pop(FINANCED_ONLY)
                            listing.precio = listing.moneda = None
                        elif await resolve_cash_price(listing):
                            price_pages += 1
                            await asyncio.sleep(random.uniform(1.0, 2.0))
                    if code and body_type.from_source(listing.carroceria) is None:
                        listing.carroceria = code
                    self.annotate_partial_price(listing)
                    if self.matches_filters(listing, filters):
                        results.append(listing)
        except BodyTypeNotApplied:
            raise
        except Exception as exc:
            if not seen:
                raise
            results.complete, results.reason = False, f"kavak: {type(exc).__name__}: {exc}"
        log.info("kavak %s: pages=%d of %s kept=%d complete=%s reason=%s",
                 path, page, pages, len(results), results.complete, results.reason)
        return results

    parse_detail = staticmethod(parse_detail)

    async def fetch_detail_page(self, url: str) -> Page:
        return await fetch_page(url)

    def slim_page(self, page: Page) -> str:
        # parse_detail() checks the car_id in the page's data script.
        return slim_html(page.html, scripts_with="car_id")
