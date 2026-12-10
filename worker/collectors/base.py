from __future__ import annotations
from dataclasses import dataclass, asdict, field
from typing import Any

from normalization import body_type
from normalization.price_check import keyword_partial
from ._http import Page, slim_html


@dataclass
class Listing:
    """One ad as a collector read it, before normalization.

    `marca`/`modelo`/`version` are only set when the page states them
    structurally (a spec table, microdata); otherwise normalization resolves
    them from the title against vehicle_catalog (sección 5.2).
    """
    source: str
    listing_id: str
    titulo: str
    url: str
    precio: float | None = None
    moneda: str | None = None
    marca: str | None = None
    modelo: str | None = None
    anio: int | None = None
    km: int | None = None
    ubicacion: str | None = None
    combustible: str | None = None
    transmision: str | None = None
    # The source's body type: its own label ("Pick-up B", "452759", a Kavak
    # slug) or already a code of normalization/body_type.py, which maps it.
    # A body-type target sets the code only when the source confirms the
    # filter was applied.
    carroceria: str | None = None
    vendedor: str | None = None
    # When the platform exposes how recently the ad was posted, store it as
    # a unix timestamp. None = unknown; consumers use the immutable first_seen_at
    # as the effective date, while keeping its detection origin visible.
    published_at: int | None = None
    # True when the advertised price is suspected to be a down payment,
    # installment, or savings-plan slot rather than the total. Such listings
    # are excluded from comparables and never flagged as opportunities.
    price_partial: bool = False
    price_partial_reason: str | None = None
    version: str | None = None
    descripcion: str | None = None
    imagenes: list[str] = field(default_factory=list)
    vendedor_nombre: str | None = None
    # Raw structured attributes as the page labels them ("Transmisión": "MT").
    atributos: dict[str, str] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("extra", None)
        return d


class CollectorBlocked(RuntimeError):
    """The source answered with a login wall, a security challenge or no
    session. The run fails (collector_runs) instead of looking like "0 results"."""


class FeedUnconfirmed(RuntimeError):
    """The source showed no results and didn't say so: a block, or a page that
    didn't render. The run fails, but one of them doesn't pause the source:
    pipeline/breaker.py pauses it after SOURCE_SUSPECT_STREAK in a row with no
    good run between them (Facebook, 26 pauses of 30 min in 2 days for rare
    models such as Scirocco or Up, 2026-10-31)."""


# How a run that read only part of the source is recorded in collector_runs.error:
# "partial: <the collector's reason>". Not a failure of the collector, so
# tools/platform_health.py alerts only past PARTIAL_RUNS of them in a row.
PARTIAL_PREFIX = "partial: "


class SearchResults(list[Listing]):
    """Keep usable results from a partial crawl without advancing its checkpoint.

    `date_skips`: the target's date memory after this scan (collectors/_recency.py,
    Facebook), None when the collector keeps none. `probe`: counters about the
    search page's own data, only logged (facebook.py, _FeedProbe)."""

    def __init__(self, items=(), *, complete: bool = True, reason: str | None = None,
                 unknown_dates: int = 0, date_skips: list[str] | None = None,
                 probe: dict | None = None):
        super().__init__(items)
        self.complete = complete
        self.reason = reason
        self.unknown_dates = unknown_dates
        self.date_skips = date_skips
        self.probe = probe


@dataclass
class ListingDetail:
    """What fetch_detail() found at a listing's URL (sección 5.5).

    `gone` means the page proves the ad is over: 404, paused, sold, or the
    source now serves a different vehicle there. A fetch that merely failed
    raises instead, so it is never mistaken for a removal.
    """
    url: str
    listing: Listing | None = None
    gone: bool = False
    gone_reason: str | None = None


class BaseScraper:
    name: str = "base"
    # Small catalogs/feeds are read once per source, without a model hint.
    INVENTORY_TARGET: bool = False
    # Collectors with verified stable search/detail IDs opt in. Validate before
    # applying detail data, including replay after the original URL redirected.
    STRICT_DETAIL_ID: bool = False
    # With STRICT_DETAIL_ID: hours after which the stored URL serving another
    # vehicle ends the stored one, if the crawl has not seen it since then
    # (a source that reuses a sold car's URL for the next one). None: never,
    # the mismatch stays an error.
    REUSED_URL_GONE_AFTER_HOURS: int | None = None
    # Bump when parse_detail() changes what it reads: tools/reprocess.py --raw
    # --outdated re-parses the raw_pages stored with an older version.
    DETAIL_PARSER_VERSION: int = 1
    # Body-type codes this collector can search without a make or model
    # (search() gets filters["carroceria"] and no "marca"/"modelo").
    BODY_TYPES: frozenset[str] = frozenset()
    # Declare or raise it when search() comes to read more of the source than
    # before (pages it didn't follow, a cap lifted): its targets carry it in
    # query.coverage, and a new value starts their bootstrap over once, so the
    # stock the wider read finds is backfill, not news (targets.sync_targets).
    COVERAGE_VERSION: int | None = None
    # Reads config.REFERENCE_YEAR_BAND past its searches' years (pipeline/crawl.py);
    # off where each extra card costs a detail page.
    YEAR_BAND: bool = True
    # search() and fetch_detail_page() run in a child process that is killed
    # past its timeout (collectors/_isolated.py): the logged-in browser ones.
    ISOLATED: bool = False

    @staticmethod
    def search_area(filters: dict) -> tuple[float, float] | None:
        """The center of the place a search with these filters reads its feed
        around, if the source reads by place (Facebook Marketplace by city).
        A listing that doesn't say where it is gets it as its coordinates
        (normalization.geo.AREA_DEFAULT_SOURCES)."""
        return None

    async def search(self, filters: dict) -> list[Listing]:
        raise NotImplementedError

    async def fetch_detail_page(self, url: str) -> Page:
        """Download the ad's own page, with the source's login-wall and session
        checks, without parsing it (pipeline/enrich.py keeps it in raw_pages
        first, so a page the parser chokes on is still there to look at)."""
        raise NotImplementedError

    @staticmethod
    def parse_detail(html: str, url: str, status: int = 200) -> ListingDetail:
        """Read the ad's page: description, version, transmission, seller
        type, every image and the spec attributes."""
        raise NotImplementedError

    def slim_page(self, page: Page) -> str:
        """What raw_pages keeps of a detail page: enough for parse_detail()."""
        return slim_html(page.html)

    async def fetch_detail(self, url: str) -> ListingDetail:
        page = await self.fetch_detail_page(url)
        return self.parse_detail(page.html, url, page.status)

    @staticmethod
    def annotate_partial_price(item: Listing) -> Listing:
        """Run keyword detection over the title and tag the listing.
        Statistical detection happens later, in the opportunity engine,
        once we have comparables to compare against."""
        if item.price_partial:
            return item
        reason = keyword_partial(item.titulo, item.descripcion)
        if reason:
            item.price_partial = True
            item.price_partial_reason = reason
        return item

    @staticmethod
    def matches_filters(item: Listing, f: dict) -> bool:
        """Apply user filters that the source could not enforce server-side."""
        if (anios := f.get("anios")) and item.anio and item.anio not in anios:
            return False
        if (a := f.get("anio_min")) and item.anio and item.anio < a:
            return False
        if (a := f.get("anio_max")) and item.anio and item.anio > a:
            return False
        if (k := f.get("km_max")) and item.km and item.km > k:
            return False
        if (k := f.get("km_min")) and item.km and item.km < k:
            return False
        if (p := f.get("precio_max")) and item.precio and item.precio > p:
            return False
        if (p := f.get("precio_min")) and item.precio and item.precio < p:
            return False
        if (mon := f.get("moneda")) and item.moneda and mon != item.moneda:
            return False
        if (c := f.get("combustible")) and item.combustible:
            if c.lower() not in item.combustible.lower():
                return False
        if (t := f.get("transmision")) and item.transmision:
            if t.lower() not in item.transmision.lower():
                return False
        if wanted := f.get("carroceria"):
            # As intelligence/matching.py: an unknown body type passes within
            # a model, never in a search by body type alone.
            wanted = {wanted} if isinstance(wanted, str) else set(wanted)
            source = item.carroceria or body_type.raw_from_attributes(item.atributos)
            have, _, _ = body_type.resolve(item.marca, item.modelo, (), source, item.version,
                                           item.titulo, item.url, listing_source=item.source)
            if have is None:
                if not any(f.get(k) for k in ("marca", "modelo", "marcas", "modelos")):
                    return False
            elif have not in wanted:
                return False
        if (u := f.get("ubicacion")) and item.ubicacion:
            if u.lower() not in item.ubicacion.lower():
                return False
        if (v := f.get("vendedor")) and item.vendedor:
            if v.lower() != item.vendedor.lower():
                return False
        return True
