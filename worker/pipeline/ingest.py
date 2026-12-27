"""Canonical upsert, snapshots and change detection (secciones 5.2–5.4).

    insert → first_seen_at = last_seen_at = now(); snapshot 'new'; event listing_new
    update → last_seen_at = now(); status = 'active'
             if price, km, description, images or key attributes changed:
                 snapshot with change_kind; event listing_updated
                 if the price dropped ≥ app_config.price_drop_min_pct: event price_drop
                 (a price that moved because the source's basis did is a 'restate': see PRICE_BASIS)

One transaction per batch. Events are an in-memory list returned to the
caller (the crawl loop), which feeds them to matching and notifications
without polling (sección 5.3).

Cards and detail pages disagree on details (Kavak's card title has no body
type, the detail's does). So that a listing doesn't flip between the two on
every crawl, once a listing is enriched only fetch_detail() rewrites its
descriptive fields; cards keep refreshing price and mileage.

The color (docs/PLAN_FILTRO_COLOR.md) goes by method instead: the source's
value beats an anchored text, which beats the photos (the color pass writes
those itself). It is no key attribute: filling it is no snapshot and no event.

Prices (normalization v3): cards and detail pages report the *published*
price (price_published); the effective one (price) is re-resolved on every
merge against the stored description facts, so a card showing the list
price doesn't undo the cash price a detail page's description gave. The
'price' change kind, snapshots and price drops follow the published price:
what the seller moved, not how we read the text.
"""
from __future__ import annotations

import logging
import math
import traceback
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Iterable

import db
from collectors.base import Listing
from db.repos import listings as repo
from db.repos.catalog import load_models
from db.repos.fx import quote_for_today
from db.repos.runs import log_error
from intelligence.config import config_number
from normalization.description_facts import PARTIAL_KINDS, DescriptionFacts, resolve_price
from normalization import color as paint, not_vehicle
from normalization.geo import AREA_DEFAULT_SOURCES, SOURCE_DEFAULT_LOCATIONS, clean_location_text, geocode_location
from normalization.listing import Target, attrs_hash, doubtful_price, facebook_price, fingerprint, normalize_listing
from normalization.seller import seller_key
from pipeline.risk_duplicates import detect_for as detect_duplicates_for
from pipeline.seller_classification import classify_groups


log = logging.getLogger("ingest")

GeocodeFn = Callable[[str], Awaitable[tuple[float, float] | None]]

# Snapshot change kinds, most important first: a snapshot row carries one.
CHANGE_KINDS = ("restate", "price", "mileage", "description", "images", "attrs")

# Which of the source's prices a collector stores (attributes._price_basis, e.g. Kavak's "contado" since
# 26/12/2026, where before it stored the financed one). A published price that moves because the basis changed
# is no price move: it is a 'restate', not a 'price' change. Its snapshot starts the listing's price history
# over (listing_price_tracks, price_check_listing and the web read from the last 'restate'), and it is never a
# price drop. docs/KAVAK_PRECIO_CONTADO.md.
PRICE_BASIS = "_price_basis"

_DESCRIPTIVE = ("title", "description", "year", "transmission", "fuel", "body_type",
                "location_text", "seller_name", "seller_type", "images")
_VEHICLE = ("make", "model", "trim", "normalization_confidence")


@dataclass
class ListingEvent:
    kind: str                      # listing_new | listing_updated | price_drop | listing_gone | listing_stale
    listing_id: int
    source: str
    external_id: str
    changes: tuple[str, ...] = ()
    snapshot_id: int | None = None
    old_price: float | None = None
    new_price: float | None = None
    currency: str | None = None
    old_currency: str | None = None
    drop_pct: float | None = None
    repost_of: int | None = None


# PAR-02 resto: the events that may add or remove a duplicate pair.
_DUPLICATE_EVENTS = frozenset({"listing_new", "listing_updated", "price_drop", "listing_gone"})


@dataclass
class IngestResult:
    found: int = 0
    new: int = 0
    updated: int = 0
    events: list[ListingEvent] = field(default_factory=list)
    ids: dict[tuple[str, str], int] = field(default_factory=dict)
    # Stored listings that got a body type in this batch, from unknown or
    # from another one (a detail page filled or corrected it). No event says
    # so: body_type is not a key attribute, but searches by body type alone
    # have to see them.
    body_type_filled: list[int] = field(default_factory=list)
    # F-02: the (source, seller_key) groups this batch changed (an insert, a
    # key that changed, a listing back to active) and the listings that lost
    # their key; ingest() classifies them before anything scores the batch.
    seller_groups: set[tuple[str, str]] = field(default_factory=set)
    seller_keyless: list[int] = field(default_factory=list)
    # Rows that are not a car (normalization/not_vehicle.py): not stored, and
    # a stored one ended (listings.mark_not_vehicle). They count as found.
    not_vehicle: int = 0
    # Cards that say the ad was sold (row card_gone): a stored one ended, none
    # stored. They count as found.
    card_gone: int = 0

    def extend(self, other: "IngestResult") -> None:
        self.found += other.found
        self.new += other.new
        self.updated += other.updated
        self.events += other.events
        self.ids.update(other.ids)
        self.body_type_filled += other.body_type_filled
        self.seller_groups |= other.seller_groups
        self.seller_keyless += other.seller_keyless
        self.not_vehicle += other.not_vehicle
        self.card_gone += other.card_gone


@dataclass(frozen=True)
class IngestConfig:
    price_drop_min_pct: float = 3.0
    repost_window_days: int = 60
    repost_price_tol_pct: float = 10.0

    @classmethod
    async def load(cls) -> "IngestConfig":
        repost = await db.get_config("repost", {}) or {}
        return cls(
            price_drop_min_pct=float(config_number("price_drop_min_pct", await db.get_config("price_drop_min_pct"))),
            repost_window_days=int(repost.get("window_days", 60)),
            repost_price_tol_pct=float(repost.get("price_tol_pct", 10)),
        )


# ---------------------------------------------------------------------------
# Pure part: merging and diffing
# ---------------------------------------------------------------------------

def _empty(v: Any) -> bool:
    return v is None or v == "" or v == [] or v == {}


def _same_number(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is b
    return math.isclose(float(a), float(b), abs_tol=0.005)


def _published(row: dict[str, Any]) -> tuple[float | None, str | None]:
    """The source's own price. Rows stored before normalization v3 (or by a
    worker that predates it, and tests' hand-made rows) only have price/currency."""
    if row.get("price_published") is not None:
        return row["price_published"], row.get("price_published_currency") or row.get("currency")
    return row.get("price"), row.get("currency")


def _usd_rate(row: dict[str, Any]) -> float | None:
    """ARS per USD: the day's quote normalization used, or the one that
    produced a stored ARS price_usd."""
    if row.get("usd_rate"):
        return float(row["usd_rate"])
    if row.get("currency") == "ARS" and row.get("price") and row.get("price_usd"):
        return float(row["price"]) / float(row["price_usd"])
    return None


def _to_usd(price: float | None, currency: str | None, rate: float | None) -> float | None:
    if not price or price <= 0 or not currency:
        return None
    if currency == "USD":
        return round(float(price), 2)
    return round(float(price) / rate, 2) if currency == "ARS" and rate else None


def _facts(existing: dict[str, Any], incoming: dict[str, Any], *,
           authoritative: bool) -> dict[str, Any] | None:
    """Which reading of the text stands: the authoritative side's, but a
    card's title-only reading never replaces one of the description, and
    the LLM's reading of the same text is kept."""
    new, old = incoming.get("description_facts"), existing.get("description_facts")
    if authoritative and incoming.get("description") and (
            incoming["description"] != existing.get("description")
            or (incoming.get("title") and incoming["title"] != existing.get("title"))):
        return new  # Old evidence is invalidated even when the new text has no facts.
    if new is None or old is None:
        return old if new is None else new
    if not authoritative:
        return old
    if not incoming.get("description") and existing.get("description"):
        return old
    if old.get("source") == "llm" and new.get("source") != "llm"             and (incoming.get("description") or None) == (existing.get("description") or None):
        return old
    return new


def _reread_currency(attrs_new: dict[str, Any], old_pub: float | None,
                     old_pub_cur: str | None) -> str | None | bool:
    """When the incoming row reinterpreted the currency of the very price
    stored (attributes._currency_read, normalization.listing.facebook_price):
    the currency it is now ("ARS"), or False when it is no price at all
    (unreadable, normalization.listing.doubtful_price). None otherwise."""
    read = attrs_new.get("_currency_read")
    if not read or not _same_number(read.get("amount"), old_pub) or read.get("currency") != old_pub_cur:
        return None
    return read.get("as") or False


def misread_currency(row: dict[str, Any]) -> bool:
    """Whether the stored published price is in a currency read wrong
    (normalization.listing.facebook_price would read it otherwise: a peso
    amount stored as USD before the fix, still unrepaired). Any new price
    compared with it is no price drop (listing 21327: USD 990.000 read again
    as $ 950.000 is no 99% drop)."""
    pub = row.get("price_published") if row.get("price_published") is not None else row.get("price")
    cur = row.get("price_published_currency") or row.get("currency")
    _, _, note = facebook_price(row.get("source"), pub, cur, make=row.get("make"), model=row.get("model"),
                                sign=(row.get("attributes") or {}).get("_price_sign"))
    return note is not None


def merge(existing: dict[str, Any], incoming: dict[str, Any], *,
          detail: bool) -> tuple[dict[str, Any], list[str]]:
    """Values to write over `existing` and the change kinds they amount to.

    `incoming` is a freshly normalized row; missing values never erase stored
    ones. See the module docstring for which side wins on descriptive fields.
    """
    authoritative = detail or existing.get("enriched_at") is None
    out: dict[str, Any] = {"url": incoming.get("url") or existing.get("url")}
    old_filled = set((existing.get("attributes") or {}).get("_description_filled") or [])
    new_filled = set((incoming.get("attributes") or {}).get("_description_filled") or [])

    def preserve_structured(column: str) -> bool:
        return column in new_filled and column not in old_filled and not _empty(existing.get(column))

    for col in _DESCRIPTIVE:
        new, old = incoming.get(col), existing.get(col)
        out[col] = (new if not _empty(new) else old) if authoritative else \
                   (old if not _empty(old) else new)
        if preserve_structured(col):
            out[col] = old
    # Coordinates follow the location text they were geocoded from. The
    # center of a feed's area (coords_from_area) never replaces coordinates:
    # a listing two targets of different cities read stays where it was first.
    loc_from_incoming = out["location_text"] == incoming.get("location_text") \
        and incoming.get("lat") is not None \
        and not (incoming.get("coords_from_area") and existing.get("lat") is not None)
    out["lat"] = incoming.get("lat") if loc_from_incoming else existing.get("lat")
    out["lon"] = incoming.get("lon") if loc_from_incoming else existing.get("lon")
    if out["location_text"] != existing.get("location_text") and not loc_from_incoming:
        out["lat"] = out["lon"] = None

    # make/model/trim: the better-resolved side wins (ties go to the authoritative one).
    new_conf = incoming.get("normalization_confidence") or 0.0
    old_conf = existing.get("normalization_confidence") or 0.0
    take_new = (new_conf > old_conf or (new_conf == old_conf and authoritative)) \
        and incoming.get("make")
    for col in _VEHICLE:
        out[col] = incoming.get(col) if take_new else existing.get(col)
        if col == "trim" and preserve_structured(col) and all(
                existing.get(k) == incoming.get(k) for k in ("make", "model")):
            out[col] = existing.get(col)

    # Never published after it was first seen: a day-level date read on a later
    # visit ("hoy", "hace 1 día": collectors/_dates.py) leaves first detection.
    published = existing.get("published_at") or incoming.get("published_at")
    first_seen = existing.get("first_seen_at")
    out["published_at"] = min(published, first_seen) if published and first_seen else published
    attrs_old, attrs_new = existing.get("attributes") or {}, incoming.get("attributes") or {}
    out["attributes"] = {**attrs_old, **attrs_new} if authoritative else {**attrs_new, **attrs_old}
    # Merged rows are cars (ingest_rows skips the rest): a listing once taken
    # for a part and read as a car again is one.
    out["attributes"].pop("_not_vehicle", None)
    # How the body type was decided follows the side whose value stood.
    side = attrs_new if out["body_type"] == incoming.get("body_type") else attrs_old
    if "_body_type" in side:
        out["attributes"]["_body_type"] = side["_body_type"]
    out["color"], color_how = merge_color_columns(existing, incoming, authoritative=authoritative)
    if color_how is None:
        out["attributes"].pop("_color", None)
    else:
        out["attributes"]["_color"] = color_how

    # Price: the newest published value wins (cards are for that); the
    # effective one is resolved again from it and the stored facts.
    old_pub, old_pub_cur = _published(existing)
    new_pub, new_pub_cur = _published(incoming)
    if attrs_old.get(PRICE_BASIS) and not attrs_new.get(PRICE_BASIS):
        # A price without the basis the stored one has (Kavak's page without its "Precio contado" block falls
        # back to the financed offer) is a price we don't have: it never replaces the stored one, or it would
        # read as a drop.
        new_pub = new_pub_cur = None
    published_changed = new_pub is not None and (
        not _same_number(new_pub, old_pub) or (new_pub_cur or old_pub_cur) != old_pub_cur)
    pub, pub_cur = (new_pub, new_pub_cur or old_pub_cur) if published_changed else (old_pub, old_pub_cur)
    if (reread := _reread_currency(attrs_new, old_pub, old_pub_cur)) is not None:
        # The same number read in another currency (money.facebook_currency):
        # no seller moved the price, so no 'price' change and no price drop.
        published_changed = False
        pub, pub_cur = (old_pub, reread) if reread else (None, None)
    elif new_pub is None and doubtful_price(attrs_new.get("_currency_read")):
        # The card now shows a Facebook price that can't be read (a part's, a
        # down payment's): the stored one is stale. No price, flagged partial
        # (incoming's published_partial_reason); no 'price' change, no drop.
        pub, pub_cur = None, None
    out["price_published"], out["price_published_currency"] = pub, pub_cur
    if pub is None and doubtful_price(attrs_new.get("_currency_read")):
        # The unreadable read is the latest word on the price, whichever
        # side's attributes stood (an enriched row read by card).
        out["attributes"]["_currency_read"] = attrs_new["_currency_read"]
    if pub is not None and doubtful_price(out["attributes"].get("_currency_read")):
        # Read again with a credible price: the unreadable one is history.
        out["attributes"].pop("_currency_read")
    # attributes.moneda follows the published price, never the other way round.
    if pub_cur:
        out["attributes"]["moneda"] = pub_cur
    else:
        out["attributes"].pop("moneda", None)
    facts_json = _facts(existing, incoming, authoritative=authoritative)
    out["description_facts"] = facts_json
    facts = DescriptionFacts.from_json(facts_json)
    rate = _usd_rate(incoming) if published_changed else (_usd_rate(existing) or _usd_rate(incoming))
    partial_reason = incoming["published_partial_reason"] if "published_partial_reason" in incoming         else (incoming.get("price_partial_reason") or "parcial" if incoming.get("price_partial") else None)
    if not published_changed and partial_reason is None and "published_partial_reason" not in incoming:
        # A legacy row without the reason: keep what was stored.
        partial_reason = existing.get("price_partial_reason") if existing.get("price_partial") else None
    if pub is None and (doubtful := doubtful_price(out["attributes"].get("_currency_read"))):
        # Still no price since the unreadable one (a detail page or a card
        # that shows none): the flag stands, or it would match as a car.
        partial_reason = doubtful
    price = resolve_price(pub, pub_cur, partial_reason=partial_reason, facts=facts, usd_rate=rate)
    if facts is not None:
        out["description_facts"] = {**facts_json, "price_check": price.check()}
    out["price"], out["currency"], out["price_source"] = price.price, price.currency, price.source
    out["price_partial"], out["price_partial_reason"] = price.partial, price.partial_reason
    effective_changed = not _same_number(price.price, existing.get("price"))         or price.currency != existing.get("currency")
    if not effective_changed and existing.get("price_usd") is not None:
        # Kept while the price in pesos is the same: the rate it was converted with is the stored one, which
        # pipeline/fx_restate.py moves to the day's quote (app_config.fx_restate), and a stale one is never put back.
        out["price_usd"] = existing["price_usd"]
    elif published_changed and _same_number(price.price, incoming.get("price"))             and price.currency == incoming.get("currency") and incoming.get("price_usd") is not None:
        out["price_usd"] = incoming["price_usd"]
    else:
        out["price_usd"] = _to_usd(price.price, price.currency, rate)
    new_km = incoming.get("mileage_km")
    out["mileage_km"] = new_km if new_km is not None and not preserve_structured("mileage_km") else existing.get("mileage_km")
    derived = []
    for col in ("year", "mileage_km", "transmission", "fuel", "body_type", "trim"):
        if not _empty(incoming.get(col)) and col not in new_filled and out[col] == incoming[col] and authoritative:
            continue
        if (col in new_filled and out[col] == incoming.get(col) and
                (_empty(existing.get(col)) or col in old_filled or out[col] != existing.get(col))) \
                or (col in old_filled and out[col] == existing.get(col)):
            derived.append(col)
    out["attributes"]["_description_filled"] = derived
    out["fingerprint"] = fingerprint(out)

    changes: list[str] = []
    if published_changed:
        new_basis = attrs_new.get(PRICE_BASIS)
        changes.append("restate" if new_basis and new_basis != attrs_old.get(PRICE_BASIS) else "price")
    if out["mileage_km"] is not None and out["mileage_km"] != existing.get("mileage_km"):
        changes.append("mileage")
    old_facts, new_facts = existing.get("description_facts") or {}, out.get("description_facts") or {}
    analysis_changed = any(old_facts.get(key) != new_facts.get(key) for key in ("claims", "evidence"))
    if (not _empty(out["description"]) and out["description"] != existing.get("description")) \
            or (effective_changed and not published_changed) or analysis_changed:
        # The effective price moved because of how the text reads.
        changes.append("description")
    if not _empty(out["images"]) and out["images"] != (existing.get("images") or []):
        changes.append("images")
    if attrs_hash(out) != attrs_hash(existing):
        changes.append("attrs")
    return out, changes


def merge_color_columns(existing: dict[str, Any], incoming: dict[str, Any], *,
                        authoritative: bool) -> tuple[str | None, dict[str, Any] | None]:
    """(color, attributes._color) after a merge. The incoming color stands
    when normalization/color.merge_color lets its method overwrite the
    stored one (source > text > vision); not knowing never erases a color.
    Between two readings of the same method a card doesn't overwrite an
    enriched listing (a card's title against the detail's description would
    flip on every crawl), and the same color read the same way keeps its _color."""
    old_color = existing.get("color")
    old_how = (existing.get("attributes") or {}).get("_color")
    new_color = incoming.get("color")
    new_how = (incoming.get("attributes") or {}).get("_color")
    if not new_color or not new_how or paint.merge_color(old_how, new_how) is None:
        return old_color, old_how
    same_rank = paint.rank(new_how) == paint.rank(old_how)
    if same_rank and old_color and not authoritative:
        return old_color, old_how
    if same_rank and new_color == old_color and (old_how or {}).get("raw") == new_how.get("raw"):
        return old_color, old_how
    return new_color, new_how


def published_view(row: dict[str, Any]) -> dict[str, Any]:
    """The row with its published price as price/currency/price_usd: what
    snapshots store and price drops compare."""
    pub, cur = _published(row)
    if _same_number(pub, row.get("price")) and cur == row.get("currency"):
        pub_usd = row.get("price_usd")
    else:
        pub_usd = _to_usd(pub, cur, _usd_rate(row))
    return {**row, "price": pub, "currency": cur, "price_usd": pub_usd}


def published_partial(row: dict[str, Any]) -> bool:
    """The published price is a down payment or an installment, not a price
    (PAR-03): resolve_price said so when it resolved the row
    (price_check.published_partial, at that day's rate), or, on rows stored
    before that flag, the description calls it so (published_kind) or it
    stands as partial (price_partial). Lowering it is no price drop."""
    check = (row.get("description_facts") or {}).get("price_check") or {}
    return bool(check.get("published_partial")) or check.get("published_kind") in PARTIAL_KINDS \
        or bool(row.get("price_partial"))


def price_drop_pct(old: dict[str, Any], new: dict[str, Any]) -> float | None:
    """How much the price fell, in %. In the listing's own currency when it
    didn't change (an ARS price that stays put is not a drop just because the
    dollar moved), otherwise in USD."""
    if old.get("currency") and old.get("currency") == new.get("currency"):
        before, after = old.get("price"), new.get("price")
    else:
        before, after = old.get("price_usd"), new.get("price_usd")
    if not before or not after or before <= 0 or after >= before:
        return None
    return round((before - after) / before * 100, 2)


# ---------------------------------------------------------------------------
# Database part
# ---------------------------------------------------------------------------

async def ingest_rows(rows: Iterable[dict[str, Any]], *, detail: bool = False,
                      config: IngestConfig | None = None, seen: bool = True) -> IngestResult:
    """Upsert normalized rows in one transaction. Duplicates in the batch (the
    same ad returned by two search pages) collapse to the last one."""
    config = config or IngestConfig()
    batch: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        batch[(row["source"], row["external_id"])] = row
    result = IngestResult(found=len(batch))
    if not batch:
        return result

    async with db.connection() as cx:
        existing = await repo.lock_existing(cx, list(batch))
        for key, row in batch.items():
            old = existing.get(key)
            # A part, not a car: never stored; one stored before ends here. A
            # stored listing is judged with what it already knows too (its
            # description, the mileage of an earlier read): a card alone
            # carries neither. One taken for a part and read as a car again
            # is merged, which brings it back.
            if row.get("not_vehicle") and (reason := not_vehicle.classify_update(row, old)):
                result.not_vehicle += 1
                if old is not None and "_not_vehicle" not in (old.get("attributes") or {}):
                    await repo.mark_not_vehicle(cx, [(old["id"], reason)])
                continue
            # The card says the ad was sold («Sold ·», «Vendido ·»): it ends as a
            # sold detail page ends it (pipeline/enrich.ingest_detail), and one
            # never stored isn't. Read again without the mark, it comes back
            # (update_listing sets it active).
            if status := row.get("card_gone"):
                result.card_gone += 1
                if old is not None and await repo.mark_gone(cx, old["id"]):
                    result.events.append(ListingEvent("listing_gone", old["id"], old["source"],
                                                      old["external_id"], changes=(status,)))
                continue
            if old is None:
                stored = await repo.insert_listing(cx, row, detail=detail)
                if stored is None:
                    # Inserted by a concurrent transaction since we looked: diff against it.
                    old = (await repo.lock_existing(cx, [key]))[key]
                else:
                    await _on_insert(cx, stored, row, result, config)
                    continue
            await _on_update(cx, old, row, result, config, detail=detail, seen=seen)
    return result


async def _on_insert(cx, stored: dict[str, Any], row: dict[str, Any], result: IngestResult,
                     config: IngestConfig) -> None:
    lid = stored["id"]
    snap = await repo.insert_snapshot(cx, lid, published_view(stored), "new", attrs_hash(stored))
    original = await repo.find_repost_of(
        cx, listing_id=lid, fingerprint=stored.get("fingerprint"), price_usd=stored.get("price_usd"),
        window_days=config.repost_window_days, price_tol_pct=config.repost_price_tol_pct)
    if original:
        await repo.set_repost_of(cx, lid, original)
    result.new += 1
    result.ids[(stored["source"], stored["external_id"])] = lid
    if stored.get("seller_key"):
        result.seller_groups.add((stored["source"], stored["seller_key"]))
    result.events.append(ListingEvent(
        "listing_new", lid, stored["source"], stored["external_id"], snapshot_id=snap,
        new_price=stored.get("price"), currency=stored.get("currency"), repost_of=original))


async def _on_update(cx, old: dict[str, Any], row: dict[str, Any], result: IngestResult,
                     config: IngestConfig, *, detail: bool, seen: bool = True) -> None:
    lid = old["id"]
    values, changes = merge(old, row, detail=detail)
    await repo.update_listing(cx, lid, values, detail=detail, seen=seen)
    result.ids[(old["source"], old["external_id"])] = lid
    _seller_groups(old, values, result, seen=seen)
    if values.get("body_type") and values.get("body_type") != old.get("body_type"):
        result.body_type_filled.append(lid)
    if not changes:
        return
    before, after = published_view(old), published_view(values)
    snap = await repo.insert_snapshot(cx, lid, after, changes[0], attrs_hash(values))
    result.updated += 1
    base = dict(listing_id=lid, source=old["source"], external_id=old["external_id"],
                changes=tuple(changes), snapshot_id=snap, old_price=before.get("price"),
                new_price=after.get("price"), currency=after.get("currency"),
                old_currency=before.get("currency"), repost_of=old.get("probable_repost_of"))
    result.events.append(ListingEvent("listing_updated", **base))
    # A lower down payment or installment is no price drop: no event, no alert.
    # The old row as stored, the new one as merge() just resolved it.
    partial = published_partial(old) or published_partial(values)
    if "price" in changes and not partial and not misread_currency(old) \
            and (drop := price_drop_pct(before, after)) is not None \
            and drop >= config.price_drop_min_pct:
        result.events.append(ListingEvent("price_drop", drop_pct=drop, **base))


def _seller_groups(old: dict[str, Any], values: dict[str, Any], result: IngestResult, *, seen: bool) -> None:
    """F-02: an update moves a listing between seller groups when its key
    changes (update_listing writes it from the merged seller_name) or brings it
    back to active: both groups are counted again. Its group is also classified
    again when seller_type crosses 'dealer' (a detail that says «dueño
    directo» on a card that said concesionaria, or the reverse): the rule
    never infers an explicit dealer, so dealer_inferred changes with it."""
    before = old.get("seller_key")
    after = seller_key(values["seller_name"]) if "seller_name" in values else before
    back = seen and old.get("status") != "active"
    was_dealer = old.get("seller_type") == "dealer"
    is_dealer = values.get("seller_type", old.get("seller_type")) == "dealer"
    if after == before and not back and was_dealer == is_dealer:
        return
    for key in (before, after):
        if key:
            result.seller_groups.add((old["source"], key))
    if after is None and (old.get("seller_listing_count") is not None or old.get("dealer_inferred")):
        result.seller_keyless.append(old["id"])


# ---------------------------------------------------------------------------
# From collector output to rows
# ---------------------------------------------------------------------------

async def _geocode_rows(rows: list[dict[str, Any]], geocode: GeocodeFn,
                        area: tuple[float, float] | None = None) -> None:
    cache: dict[str, tuple[float, float] | None] = {}
    for row in rows:
        loc = row.get("location_text")
        if not loc:
            # A source that never says where its units are: the town it sells in.
            loc = SOURCE_DEFAULT_LOCATIONS.get(row.get("source"))
        if (area is not None and row.get("source") in AREA_DEFAULT_SOURCES
                and clean_location_text(loc) is None):
            # No place of its own: the center of the area its feed was read
            # around. Coordinates only; merge() never lets them replace others.
            row["lat"], row["lon"] = area
            row["coords_from_area"] = True
            continue
        if not loc:
            continue
        if loc not in cache:
            try:
                cache[loc] = await geocode(loc)
            except Exception:
                log.warning("geocode failed for %r", loc, exc_info=True)
                cache[loc] = None
        if cache[loc]:
            row["lat"], row["lon"] = cache[loc]


async def normalize_items(items: Iterable[Listing], *, target: Target | None = None,
                          geocode: GeocodeFn | None = geocode_location) -> list[dict[str, Any]]:
    """Normalize collector output. An item that fails is recorded in
    pipeline_errors (stage 'normalize') and skipped; the rest go on."""
    async with db.connection() as cx:
        catalog = await load_models(cx)
        fx = await quote_for_today(cx)
    rows: list[dict[str, Any]] = []
    for item in items:
        try:
            rows.append(normalize_listing(item, catalog=catalog, target=target, fx=fx))
        except Exception:
            await log_error("normalize", f"{item.source}:{item.listing_id}", traceback.format_exc())
    if geocode is not None:
        await _geocode_rows(rows, geocode, area=target.area if target is not None else None)
    return rows


async def ingest(items: Iterable[Listing], *, target: Target | None = None, detail: bool = False,
                 seen: bool = True,
                 geocode: GeocodeFn | None = geocode_location,
                 config: IngestConfig | None = None,
                 keep: Callable[[dict[str, Any]], bool] | None = None) -> IngestResult:
    """normalize → keep → geocode → upsert. The whole batch is one transaction.
    `keep` (a body-type target's prefilter, pipeline/crawl.py) drops normalized
    rows before they cost a geocode or a row; they still count as found."""
    items = list(items)
    rows = await normalize_items(items, target=target, geocode=None)
    # A sold card is never stored, only ends a stored listing: past the
    # prefilter whatever its values, and no geocode.
    kept = [r for r in rows if r.get("card_gone") or keep(r)] if keep is not None else rows
    if dropped := len(rows) - len(kept):
        log.info("prefilter (%s): %d of %d listings dropped", target, dropped, len(rows))
    if geocode is not None:
        await _geocode_rows([r for r in kept if not r.get("card_gone")], geocode,
                            area=target.area if target is not None else None)
    result = await ingest_rows(kept, detail=detail, config=config or await IngestConfig.load(), seen=seen)
    result.found += dropped
    # F-02 (decision 7a): after the batch commits and before the caller scores
    # it, so a new listing of a known group is a «posible agencia» from its
    # first alert. Its own short transactions; never raises.
    await classify_groups(result.seller_groups, result.seller_keyless)
    # PAR-02 resto: the duplicate pairs of the groups this batch changed, after
    # the seller classification (the data level reads dealer_inferred). Never raises.
    await detect_duplicates_for([e.listing_id for e in result.events if e.kind in _DUPLICATE_EVENTS])
    # Legacy consumers (the Telegram opportunity engine) read make/model from
    # the Listing: give them the catalog's names instead of the raw ones.
    by_key = {(r["source"], r["external_id"]): r for r in rows}
    for item in items:
        if row := by_key.get((item.source, str(item.listing_id))):
            item.marca, item.modelo = row["make"] or item.marca, row["model"] or item.modelo
    return result
