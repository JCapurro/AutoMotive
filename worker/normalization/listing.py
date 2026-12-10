"""Normalization v2: a collector Listing → a `listings` row (sección 5.2).

Pure: the catalog, the crawl target and the day's FX quote are passed in.
Geocoding (paso 4) needs the database cache and happens in pipeline/ingest.py.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from collectors.base import Listing
from normalization import body_type, color, not_vehicle
from normalization import transmission as tx
from normalization.description_facts import DescriptionFacts, parse as parse_facts, resolve_price
from normalization.fx import FxQuote
from normalization.geo import is_not_a_place, normalize_location_query
from normalization.money import doubtful_reason, facebook_currency
from normalization.normalize import normalize_text
from normalization.price_check import keyword_partial
from normalization.vehicle import CatalogModel, resolve_trim, resolve_vehicle


_CURRENCIES = {"USD": "USD", "U$S": "USD", "US$": "USD", "U$D": "USD", "ARS": "ARS", "$": "ARS"}

# Columns whose change is an 'attrs' snapshot (sección 5.3, "hash(attrs clave)").
# published_at is left out on purpose: relative dates ("hace 3 días") drift a
# little on every crawl. body_type and color too: filling them in is no news
# about the car (docs/CARROCERIA.md, docs/PLAN_FILTRO_COLOR.md).
KEY_ATTRS = ("title", "make", "model", "trim", "year", "transmission", "fuel",
             "location_text", "seller_type", "seller_name")


@dataclass(frozen=True)
class Target:
    """The crawl target a card was found through: a hint, never the truth.

    `body_type` is set on a target by body type (no make or model). It never
    becomes the listing's body type by itself: the collector puts the code in
    Listing.carroceria only when the source confirms the filter was applied.

    `area` is the center of the place the source's feed was read around
    (Facebook Marketplace's city, BaseScraper.search_area): the coordinates
    of a listing that says nowhere where it is (pipeline/ingest._geocode_rows).
    """
    make: str | None = None
    model: str | None = None
    body_type: str | None = None
    area: tuple[float, float] | None = None


def _hash(value: Any) -> str:
    return hashlib.md5(json.dumps(value, sort_keys=True, default=str, ensure_ascii=False)
                       .encode()).hexdigest()


def attrs_hash(row: dict[str, Any]) -> str:
    return _hash({k: row.get(k) for k in KEY_ATTRS})


def text_hash(value: Any) -> str | None:
    return _hash(value) if value not in (None, "", [], {}) else None


def fingerprint(row: dict[str, Any]) -> str | None:
    """hash(make, model, year, round(km, -3), seller, location) — sección 5.4.

    Without make, model, year and km the fingerprint would lump unrelated cars
    together, so it is left empty and no repost is inferred.
    """
    if not (row.get("make") and row.get("model") and row.get("year") and row.get("mileage_km")):
        return None
    parts = (
        normalize_text(row["make"]), normalize_text(row["model"]), int(row["year"]),
        int(round(int(row["mileage_km"]), -3)),
        normalize_text(row.get("seller_name")),
        normalize_location_query(row.get("location_text")),
    )
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()


def price_usd(price: float | None, currency: str | None, fx: FxQuote | None) -> float | None:
    if not price or price <= 0 or not currency:
        return None
    if currency == "USD":
        return round(float(price), 2)
    if currency == "ARS" and fx and fx.rate > 0:
        return round(float(price) / fx.rate, 2)
    return None


def facebook_price(source: str | None, amount: float | None, currency: str | None, *,
                   make: str | None = None, model: str | None = None, sign: str | None = None
                   ) -> tuple[float | None, str | None, dict[str, Any] | None]:
    """A Facebook price with money.facebook_currency applied: (amount,
    currency, what was read when it changed). A bare "$" amount that is no
    credible price of a car in either currency (FB_USD_CEILING <= amount < a
    million, not high-end) is no price: (None, None, note with "as": None and
    the price_partial_reason, doubtful_price). `sign`: the symbol the price
    was written with (attributes._price_sign), None when unknown."""
    if source != "facebook" or not amount or not currency:
        return amount, currency, None
    fixed = facebook_currency(amount, currency, make=make, model=model, sign=sign)
    if fixed == currency:
        return amount, currency, None
    note = {"amount": amount, "currency": currency, "as": fixed}
    if fixed is None:
        return None, None, {**note, "reason": doubtful_reason(amount)}
    return amount, fixed, note


def doubtful_price(note: dict[str, Any] | None) -> str | None:
    """The price_partial_reason of a Facebook price facebook_price could not
    read (attributes._currency_read with "as": None), else None. Notes stored
    before the reason was (the peso amounts too small for a car) are the same
    case."""
    if not note or note.get("as") is not None or not note.get("amount"):
        return None
    return note.get("reason") or doubtful_reason(float(note["amount"]))


def catalog_entry(catalog: list[CatalogModel], make: str | None,
                  model: str | None) -> CatalogModel | None:
    return next((m for m in catalog if m.make == make and m.model == model), None)


def stored_body_type(row: dict[str, Any], catalog: list[CatalogModel]) -> tuple[str | None, dict[str, Any]]:
    """normalize_listing's body type for a stored `listings` row, from what it
    kept: the title, the URL, and in `attributes` the version and the source's
    value (Listing.carroceria or the page's own attribute).
    Returns (code or None, attributes._body_type)."""
    attrs = row.get("attributes") or {}
    entry = catalog_entry(catalog, row.get("make"), row.get("model"))
    code, method, raw = body_type.resolve(
        row.get("make"), row.get("model"), entry.body_types if entry else (),
        attrs.get("carroceria") or body_type.raw_from_attributes(attrs),
        attrs.get("version") or row.get("trim"), row.get("title"), row.get("url"),
        doors_value=attrs.get("Puertas"), listing_source=row.get("source"))
    return code, {"method": method, "raw": raw}


def stored_color(row: dict[str, Any]) -> tuple[str | None, dict[str, Any] | None]:
    """normalize_listing's color for a stored `listings` row, from what it
    kept: the source's value in `attributes`, else the anchored title or
    description (normalization/color.py). (code, attributes._color) or
    (None, None). The photos are not read here."""
    return color.resolve(row.get("attributes") or {}, row.get("title"), row.get("description"))


def stored_color_update(row: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
    """(color, attributes._color) to write on a stored row, or None when what
    it has stands: nothing found (not knowing never erases a color), a
    stronger method already decided it (a source value over this text; the
    photos never overwrite either, color.merge_color), or the same color read
    the same way. tools/backfill_color.py and tools/reprocess.py --facts."""
    code, how = stored_color(row)
    if code is None or how is None:
        return None
    current = (row.get("attributes") or {}).get("_color")
    if color.merge_color(current, how) is None:
        return None
    if code == row.get("color") and isinstance(current, dict)             and (current.get("method"), current.get("raw")) == (how["method"], how["raw"]):
        return None
    return code, how


def listing_facts(item: Listing, *, now_year: int | None = None) -> DescriptionFacts | None:
    """What the item's title and description state, or what the LLM already
    read from them (item.extra["description_facts"], pipeline/enrich.py)."""
    if pre := item.extra.get("description_facts"):
        return DescriptionFacts.from_json(pre)
    return parse_facts(item.descripcion, item.titulo, now_year=now_year)


def normalize_listing(item: Listing, *, catalog: list[CatalogModel], target: Target | None = None,
                      fx: FxQuote | None = None) -> dict[str, Any]:
    """Map one scraped (or detail) Listing onto `listings` columns.

    Values that don't fit a column's domain are kept in `attributes`, like
    the F0 mapping did, together with how make/model were resolved.

    The price is the effective one (normalization v3): the description may
    say the published number is a list price (the cash one wins) or a down
    payment (the total wins). The published number goes to price_published.
    Year, km, transmission and fuel fall back to what the description says.
    The body type never does (docs/CARROCERIA.md): see normalization/body_type.py.
    The color comes from the source's value or an anchored text ("color
    blanco"), never a bare word: see normalization/color.py.
    """
    target = target or Target()
    vehicle = resolve_vehicle(
        catalog, title=item.titulo, source_make=item.marca, source_model=item.modelo,
        source_version=item.version, target_make=target.make, target_model=target.model,
        year=item.anio,
    )
    entry = catalog_entry(catalog, vehicle.make, vehicle.model)
    raw_currency = (item.moneda or "").strip().upper() or None
    currency = _CURRENCIES.get(raw_currency) if raw_currency else None
    facts = listing_facts(item, now_year=datetime.now(timezone.utc).year)
    # A version mentioned only in the description may fill a missing trim,
    # but must match the resolved model's catalog. Never replace a page/title trim.
    described_trim = None
    if facts and not vehicle.trim and facts.claims.get("trim") and entry:
        described_trim = resolve_trim(entry, facts.claims["trim"])

    attributes: dict[str, Any] = dict(item.atributos)
    for key, value in (("transmision", item.transmision), ("carroceria", item.carroceria),
                       ("vendedor", item.vendedor),
                       ("moneda", item.moneda), ("version", item.version),
                       ("marca", item.marca), ("modelo", item.modelo)):
        if value:
            attributes.setdefault(key, value)
    attributes["_normalization"] = {"method": vehicle.method, "notes": list(vehicle.notes)}
    body, body_method, body_raw = body_type.resolve(
        vehicle.make, vehicle.model, entry.body_types if entry else (),
        item.carroceria or body_type.raw_from_attributes(item.atributos),
        item.version, item.titulo, item.url, doors_value=item.atributos.get("Puertas"),
        listing_source=item.source)
    attributes["_body_type"] = {"method": body_method, "raw": body_raw}
    # The source's value, else the anchored text; the photos come later
    # (merge in pipeline/ingest.py keeps the stronger method).
    paint, paint_how = color.resolve(item.atributos, item.titulo, item.descripcion)
    if paint_how:
        attributes["_color"] = paint_how
    described = {
        "year": not item.anio,
        "mileage_km": item.km is None,
        "transmission": not tx.transmission(item.transmision, item.version, item.titulo),
        "fuel": not tx.fuel(item.combustible, item.version, item.titulo),
        "trim": bool(described_trim),
    }

    published = item.precio if item.precio and item.precio > 0 else None
    # The symbol the source wrote the price with (collectors/facebook.py): a
    # bare "$" is ambiguous, «US$» is not.
    if sign := item.extra.get("price_sign"):
        attributes["_price_sign"] = sign
    published, currency, currency_note = facebook_price(item.source, published, currency,
                                                        make=vehicle.make, model=vehicle.model, sign=sign)
    if currency_note:
        attributes["_currency_read"] = currency_note
    # The published currency, as the price columns have it (it may have been
    # reinterpreted above): a raw copy diverged from them (listing 21327).
    if currency:
        attributes["moneda"] = currency
    elif currency_note:
        attributes.pop("moneda", None)
    # Why the title or the page's structure (Autocosmos' "Anticipo" block)
    # already say the published number isn't the total. A Facebook price that
    # can't be read leaves no price, flagged partial: no match, no comparable.
    partial_reason = doubtful_price(currency_note) or (
        (item.price_partial_reason or "parcial") if item.price_partial else keyword_partial(item.titulo, item.descripcion))
    usd_rate = fx.rate if fx and fx.rate > 0 else None
    price = resolve_price(published, currency, partial_reason=partial_reason, facts=facts,
                          usd_rate=usd_rate)
    if facts is not None:
        facts.price_check = price.check()

    row: dict[str, Any] = {
        "source": item.source,
        "external_id": str(item.listing_id),
        "url": item.url,
        "title": item.titulo,
        "description": item.descripcion or None,
        "make": vehicle.make,
        "model": vehicle.model,
        "trim": vehicle.trim or described_trim,
        "year": item.anio or (facts.year if facts else None),
        "price": price.price,
        "currency": price.currency,
        "price_published": published,
        "price_published_currency": currency,
        "price_source": price.source,
        "mileage_km": item.km if item.km is not None else (facts.mileage_km if facts else None),
        "transmission": tx.transmission(item.transmision, item.version, item.titulo)
                        or (facts.transmission if facts else None),
        "fuel": tx.fuel(item.combustible, item.version, item.titulo) or (facts.fuel if facts else None),
        "body_type": body,
        "color": paint,
        "location_text": None if is_not_a_place(item.ubicacion) else item.ubicacion or None,
        "seller_name": item.vendedor_nombre or None,
        "seller_type": tx.seller_type(item.vendedor),
        "images": list(dict.fromkeys(i for i in item.imagenes if i)),
        "attributes": attributes,
        "published_at": (datetime.fromtimestamp(item.published_at, tz=timezone.utc)
                         if item.published_at else None),
        "price_partial": price.partial,
        "price_partial_reason": price.partial_reason,
        "description_facts": facts.to_json() if facts is not None and not facts.is_empty() else None,
        "normalization_confidence": vehicle.confidence,
    }
    row["price_usd"] = price_usd(row["price"], row["currency"], fx)
    row["fx_rate"] = fx.rate if fx and row["currency"] == "ARS" and row["price_usd"] else None
    attributes["_description_filled"] = [key for key, missing in described.items() if missing and row.get(key) is not None]
    # Not columns: what merge() needs to re-resolve the price against stored facts.
    row["usd_rate"] = usd_rate
    row["published_partial_reason"] = partial_reason
    row["fingerprint"] = fingerprint(row)
    # Not a column: a part or an accessory, not a car (ingest_rows skips it).
    row["not_vehicle"] = not_vehicle.classify_row(row)
    # Not a column: the card says the ad was sold (collectors/facebook.card_status,
    # «Sold · ...»): ingest_rows ends a stored listing and stores no new one. A
    # «Pending · ...» one may open again: it stays a listing like any other.
    row["card_gone"] = "sold" if item.extra.get("card_status") == "sold" else None
    return row
