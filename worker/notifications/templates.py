"""Alert copy (§22, sección 7.2) and its three renderings: Telegram HTML,
email (subject, text, HTML) and the web inbox.

Each alert starts with the lines of §22, in order:

    new_match     🚗 Nuevo vehículo encontrado · vehículo · km · precio
    opportunity   🔥 Nueva oportunidad · vehículo · km · precio · Opportunity Score ·
                  "% debajo de publicaciones comparables" · "Publicado hace X" · Ver publicación
    price_drop    📉 Bajó de precio · vehículo · Antes · Ahora · -X,X%

and then what explains it (the search, place, source, red flags). Without a
published_at the alert uses first_seen_at and says "Detectado hace X"
(§11, principio 5). Prices are always "publicados" (§19); the copy lint
(tests/test_notifications_templates.py) checks FORBIDDEN_TERMS here too.

Rendering is pure: payload + links + now → text. Telegram uses HTML parse
mode because Mercado Libre URLs end in underscores (`_JM`) that break
Markdown.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from html import escape
from typing import Any, Mapping

from intelligence import copy
from intelligence import cost_estimator
from intelligence import margin
from notifications.channels.base import Notification
from notifications.email_html import render as render_email_html
from notifications.links import Links
from notifications.media import image_urls


HEADER = {
    "new_match": "🚗 Nuevo vehículo encontrado",
    "opportunity": "🔥 Nueva oportunidad",
    "price_drop": "📉 Bajó de precio",
    "listing_gone": "🚫 Ya no está disponible",
    "digest": "🗓 Tu resumen del día",
}
REPOST = "🔁 Re-publicado"
VIEW_LISTING = "Ver publicación"
VIEW_IN_APP = "🔎 Ver en Ese Auto"
INTERESTED, DISCARD = "⭐ Me interesa", "✖ Descartar"
INTERESTED_DONE, DISCARD_DONE = "✅ Te interesa", "✖ Descartada"
DIGEST_SECTIONS = {
    "matches": "Publicaciones nuevas",
    "price_drops": "Bajaron de precio",
    "gone": "Ya no están disponibles",
}
DIGEST_DEGRADED = ("1 alerta superó el tope diario de avisos inmediatos y quedó en este resumen.",
                   "{n} alertas superaron el tope diario de avisos inmediatos y quedaron en este resumen.")
# Free searches only ask for an email, with no confirmation (no double
# opt-in): the alert footer works for whoever typed the address and for whoever
# owns it. "¿No fuiste vos?" only goes with the unsubscribe link right below it.
EMAIL_FOOTER = "Recibís este email porque se creó una búsqueda en Ese Auto con esta dirección."
EMAIL_NOT_YOU = "¿No fuiste vos?"
UNSUBSCRIBE_ALERTS = "Dejá de recibirlos"
UNSUBSCRIBE = "Dejar de recibir estos emails"
# Red flags shown in an alert, warnings first.
MAX_FLAGS = 2
# Oferta en el momento, pieza A (docs/superpowers/specs/2026-11-29-oferta-en-el-momento-design.md):
# under the car of a match alert, from the account's 2nd alert on, while
# app_config.in_moment_offer.email is on. The worker puts the 7-day pass's
# price in payload.in_moment_offer at send time (public.in_moment_offer).
IN_MOMENT_KINDS = ("new_match", "opportunity")
IN_MOMENT_LINE = "Con el pase de {days} días te seguimos avisando de los nuevos."
IN_MOMENT_CTA = "Activar por {price}"


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------

def vehicle(listing: Mapping[str, Any]) -> str:
    """Ford Fiesta Titanium 2017; the title when make/model aren't known."""
    if listing.get("make") and listing.get("model"):
        parts = [listing["make"], listing["model"], listing.get("trim"), listing.get("year")]
        return " ".join(str(p) for p in parts if p)
    return str(listing.get("title") or "Vehículo")


def ago_long(since: datetime, now: datetime) -> str:
    minutes = max(int((now - since).total_seconds() // 60), 1)
    if minutes < 60:
        return f"{minutes} minuto" + ("s" if minutes != 1 else "")
    hours = minutes // 60
    if hours < 48:
        return f"{hours} hora" + ("s" if hours != 1 else "")
    return f"{hours // 24} días"


def age_line(listing: Mapping[str, Any], now: datetime) -> str | None:
    published = _ts(listing.get("published_at"))
    if published:
        return f"Publicado hace {ago_long(published, now)}."
    detected = _ts(listing.get("first_seen_at"))
    if detected:
        return f"Detectado hace {ago_long(detected, now)}."
    return "Fecha de publicación no informada."


def half_up(value: float | Decimal, decimals: int = 0) -> Decimal:
    """Rounds halves up, as the web's toFixed()/Math.round() do on the figures
    it shows (Python's round() and f"{:.1f}" send 6.25 to 6.2 and 2500.5 to
    2500). Rounds the number as written (repr), not its binary value."""
    return Decimal(str(value)).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)


def pct(value: float, decimals: int = 1) -> str:
    return f"{half_up(value, decimals):.{decimals}f}".replace(".", ",")


def price_track_line(track: Mapping[str, Any] | None) -> str | None:
    """PAR-03: "Bajó 2 veces desde que la vimos: -USD 1.500 (-6,3%)." from
    payload["price_track"] (notifications/service.price_track_payload). None
    without a net drop: no track (an old payload), no drop counted, or a price
    that is now the same or higher than the first one we saw."""
    if not track:
        return None
    drops, cum_pct = int(track.get("drops") or 0), track.get("cum_pct")
    if drops <= 0 or cum_pct is None or cum_pct <= 0:
        return None
    usd = int(half_up(track["cum_usd"])) if track.get("cum_usd") else None
    if track.get("currency") == "ARS" and track.get("cum_ars"):
        amount = f"$ {copy.number(int(half_up(track['cum_ars'])))}"
        about = copy.PRICE_TRACK_ABOUT_USD.format(usd=copy.money(usd, "USD")) if usd else ""
    elif usd:
        amount, about = copy.money(usd, "USD"), ""
    else:
        return None
    return copy.PRICE_TRACK.format(n=drops, times=copy.PRICE_TRACK_TIMES[drops != 1], amount=amount,
                                   pct=pct(float(cum_pct)), about=about)


def total_cost_line(cost: Mapping[str, Any] | None) -> str | None:
    """PAR-01: "Costo total estimado: USD 16.290 – 16.560 (ARS 21.188.000 –
    21.518.000). Parámetros al 30/10." from payload["total_cost"]
    (cost_estimator.email_payload: totals already rounded, frozen when the
    row was created). None without it: an old payload, or a plan without
    total_cost. Missing terms go in the header's "(sin …)"; a USD listing
    without a dollar says it cannot be estimated. Without the buyer's
    locality (missing zone, or a row frozen before 02/11 with no
    jurisdiction and a partial total) the line says so, with no amount:
    Juan wants it explicit, and the email is where the plan sees it first."""
    if not cost:
        return None
    if "zone" in (cost.get("missing") or []) or not cost.get("jurisdiction"):
        return copy.TOTAL_COST["email_no_fx"].format(line=copy.TOTAL_COST["line_no_zone"])
    def pair(lo: str, hi: str) -> dict[str, Any] | None:
        return {"min": cost[lo], "max": cost[hi]} if cost.get(lo) is not None and cost.get(hi) is not None else None
    ars, usd = pair("ars_min", "ars_max"), pair("usd_min", "usd_max")
    line = cost_estimator.headline(ars, usd, cost.get("missing") or [])
    as_of = cost.get("as_of")
    if ars is None or not isinstance(as_of, str):
        return copy.TOTAL_COST["email_no_fx"].format(line=line)
    return copy.TOTAL_COST["email"].format(line=line, date=cost_estimator.day_month(as_of))


def margin_line(m: Mapping[str, Any] | None) -> str | None:
    """PRO-02: "Margen bruto estimado: USD 1.210 a 1.230 (contra la mediana …;
    sin impuestos). Parámetros al 30/10." from payload["margin"]
    (margin.email_payload: rounded, frozen when the row was created). None
    without it: an old payload, or a plan without dealer_margin. Without
    enough dealers, the line that says so (Juan, 02/11), without a date."""
    if margin.few_dealers(m):
        return copy.MARGIN["email_no_date"].format(line=margin.headline(m))
    if not m or any(not isinstance(m.get(k), int) or isinstance(m.get(k), bool)
                    for k in ("usd_min", "usd_max", "dealer_median", "dealer_n")):
        return None
    line = margin.headline(m)
    as_of = m.get("as_of")
    if not isinstance(as_of, str):
        return copy.MARGIN["email_no_date"].format(line=line)
    return copy.MARGIN["email"].format(line=line, date=cost_estimator.day_month(as_of))


def km(listing: Mapping[str, Any]) -> str | None:
    value = listing.get("mileage_km")
    return None if value is None else f"{copy.number(value)} km"


CASH, FINANCEABLE = "de contado", "💳 También se puede financiar."


def price(listing: Mapping[str, Any]) -> str:
    """USD 10.900, or "USD 10.900 de contado" when the description says so."""
    text = copy.money(listing.get("price"), listing.get("currency"))
    cash = listing.get("price") is not None and listing.get("price_kind") == "cash"
    return f"{text} {CASH}" if cash else text


def _ts(value: Any) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value))


def before_after(drop: Mapping[str, Any], listing: Mapping[str, Any]) -> tuple[str, str]:
    """Old and new published price, each in its own currency (a listing can
    move from ARS to USD; the drop is then measured in USD)."""
    currency = drop.get("currency") or listing.get("currency")
    return (copy.money(drop.get("old_price"), drop.get("old_currency") or currency),
            copy.money(drop.get("new_price"), currency))


def _level_emoji(level: str | None) -> str:
    return copy.LEVEL_LABEL[level].split()[0] if level in copy.LEVEL_LABEL else "•"


# ---------------------------------------------------------------------------
# Content: what an alert says, independent of the channel
# ---------------------------------------------------------------------------

@dataclass
class Link:
    label: str
    url: str


@dataclass
class DigestItem:
    text: str                 # vehicle line, linked
    url: str
    prefix: str = ""
    suffix: str = ""
    details: list[str] = field(default_factory=list)
    price: str | None = None
    previous_price: str | None = None
    badge: str | None = None
    highlighted: bool = False
    score: int | float | None = None
    images: list[str] = field(default_factory=list)
    detail_url: str | None = None


@dataclass
class Content:
    header: str
    subject: str
    vehicle: str | None = None
    lines: list[str] = field(default_factory=list)       # §22 body, in order
    link: Link | None = None
    notes: list[str] = field(default_factory=list)       # what explains it
    questions: list[str] = field(default_factory=list)   # for the seller (email only)
    contact_message: str | None = None                   # PRO-01: ready to send (email only)
    margin_teaser: bool = False                          # Pro's margin, locked (email only)
    contact_teaser: bool = False                         # Pro's ready message, locked (email only)
    sections: list[tuple[str, list[DigestItem]]] = field(default_factory=list)   # digest
    images: list[str] = field(default_factory=list)
    price: str | None = None
    previous_price: str | None = None
    offer_line: str | None = None                        # oferta en el momento (email only)
    offer: Link | None = None


def dealer_line(listing: Mapping[str, Any]) -> str | None:
    """Agencias: «Promocionado · TT Autos» for a visible dealer's car
    (payload listing.dealer, notifications/service.listing_payload); None otherwise."""
    tag = listing.get("dealer") if isinstance(listing, Mapping) else None
    name = tag.get("name") if isinstance(tag, Mapping) else None
    return dealer_name_line(name)


def dealer_services_line(listing: Mapping[str, Any]) -> str | None:
    """AG-01: «La agencia ofrece: Financiación propia · Toma tu usado» when the
    payload's dealer tag carries services (only with services_enabled, set by
    intelligence/dealer.label); None otherwise."""
    tag = listing.get("dealer") if isinstance(listing, Mapping) else None
    raw = tag.get("services") if isinstance(tag, Mapping) else None
    names = [copy.DEALER_SERVICES[c] for c in copy.DEALER_SERVICES if isinstance(raw, list) and c in raw]
    return copy.DEALER_SERVICES_LINE.format(services=" · ".join(names)) if names else None


def dealer_name_line(name: Any) -> str | None:
    """The same line from a bare dealer name (welcome_cars, missed_car)."""
    if not isinstance(name, str) or not name.strip():
        return None
    return f"{copy.DEALER_LABEL} · {name.strip()}"


def _notes(p: Mapping[str, Any], listing: Mapping[str, Any]) -> list[str]:
    # A dealer's own listing ('directo') has no portal to name: the «Agencia» line says who sells it.
    source = listing.get("source") if listing.get("source") != "directo" else None
    where = [x for x in (f"🔎 {p['profile_name']}" if p.get("profile_name") else None,
                         f"📍 {listing['location_text']}" if listing.get("location_text") else None,
                         f"🏷 {source}" if source else None) if x]
    notes = [" · ".join(where)] if where else []
    notes += [f"⚠️ {t}" for t in (p.get("red_flags") or [])[:MAX_FLAGS]]
    return notes


def content(n: Notification, links: Links, now: datetime, *, owner: str | None = None) -> Content:
    """Build notification content; navigation links never grant account access."""
    p = n.payload
    if n.kind == "digest":
        return _digest(n, links, now, owner)
    listing = p.get("listing") or {}
    match = p.get("match") or {}
    car = vehicle(listing)
    link = Link(VIEW_LISTING, links.listing(n.id, listing.get("url") or ""))
    c = Content(HEADER[n.kind], f"{HEADER[n.kind]}: {car}", vehicle=car, link=link,
                notes=_notes(p, listing), images=image_urls(listing.get("images")))

    if n.kind in ("new_match", "opportunity"):
        c.price = price(listing)
        c.lines += [x for x in (km(listing), price(listing)) if x]
        if listing.get("financing"):
            c.notes.append(FINANCEABLE)
        if n.kind == "opportunity":
            c.subject += f" · {match.get('score')}/100"
            c.lines.append(f"Opportunity Score {match.get('score')}/100")
            diff = match.get("diff_pct")
            if why := p.get("price_why"):
                # «¿Por qué a este precio?»: the gap and what the ad says about it, in one line.
                c.lines.append(f"{why[0].upper()}{why[1:]}.")
            elif diff is not None and round(diff) > 0:
                c.lines.append(f"{round(diff)}% debajo de publicaciones comparables.")
            if age := age_line(listing, now):
                c.lines.append(age)
            if track := price_track_line(p.get("price_track")):
                c.lines.append(track)
            if cost := total_cost_line(p.get("total_cost")):
                c.lines.append(cost)
        else:
            if p.get("repost"):
                c.lines.insert(0, REPOST)
            if match.get("level"):
                c.notes.insert(0, f"{copy.LEVEL_LABEL[match['level']]} · {match.get('score')}/100")
        if dealer := margin_line(p.get("margin")):
            c.lines.append(dealer)
        else:
            c.margin_teaser = p.get("margin_teaser") is True
        c.questions = list(p.get("questions") or [])
        if n.kind == "opportunity" and p.get("contact_message"):
            c.contact_message = str(p["contact_message"])
        elif n.kind == "opportunity":
            c.contact_teaser = p.get("contact_teaser") is True
    elif n.kind == "price_drop":
        drop = p.get("price_drop") or {}
        before, after = before_after(drop, listing)
        c.price, c.previous_price = after, before
        c.lines += [f"Antes: {before}", f"Ahora: {after}", f"-{pct(drop.get('drop_pct') or 0)}%"]
        c.subject += f" (-{pct(drop.get('drop_pct') or 0)}%)"
        if dealer := margin_line(p.get("margin")):
            c.lines.append(dealer)
        else:
            c.margin_teaser = p.get("margin_teaser") is True
        if match.get("score") is not None:
            c.notes.insert(0, f"Opportunity Score {match['score']}/100")
    elif n.kind == "listing_gone":
        c.lines.append("La publicación que seguías se pausó, se vendió o se dio de baja.")
    if tag := dealer_line(listing):
        # After the km and the price of a match; last otherwise.
        at = len([x for x in (km(listing), price(listing)) if x]) if n.kind in ("new_match", "opportunity")             else len(c.lines)
        c.lines.insert(at, tag)
        if services := dealer_services_line(listing):
            c.lines.insert(at + 1, services)
    return c


def _digest(n: Notification, links: Links, now: datetime, owner: str | None = None) -> Content:
    p = n.payload
    items = p.get("items") or []

    def item(it: Mapping[str, Any]) -> DigestItem:
        out = _digest_item(it)
        if tag := dealer_line(it.get("listing") or {}):
            out.details.insert(0, tag)
            out.suffix += f" · {tag}"
            if services := dealer_services_line(it.get("listing") or {}):
                out.details.insert(1, services)
        return out

    def _digest_item(it: Mapping[str, Any]) -> DigestItem:
        listing = it.get("listing") or {}
        url = links.listing(n.id, listing.get("url") or "", it.get("listing_id"))
        visual = {"images": image_urls(listing.get("images")),
                  "detail_url": links.detail(n.id, it["listing_id"], owner=owner) if it.get("listing_id") is not None else None}
        match = it.get("match") or {}
        details = [str(x) for x in (km(listing), listing.get("location_text")) if x]
        if it["section"] == "price_drops":
            drop = it.get("price_drop") or {}
            before, after = before_after(drop, listing)
            return DigestItem(vehicle(listing), url, "📉 ",
                              f" · {before} → {after} (-{pct(drop.get('drop_pct') or 0)}%)",
                              details=details, price=after, previous_price=before,
                              badge=f"Bajó {pct(drop.get('drop_pct') or 0)}%", **visual)
        if it["section"] == "gone":
            return DigestItem(vehicle(listing), url, "🚫 ", details=details,
                              badge="Ya no está disponible", **visual)
        extra = [x for x in (km(listing), price(listing)) if x]
        # PAR-03: the listing's age and its drops, recomputed when the digest
        # was built (digest.run_digest).
        details += [x for x in (age_line(listing, now), price_track_line(it.get("price_track"))) if x]
        prefix =f"{_level_emoji(match.get('level'))} {match.get('score')} · " if match else ""
        label = copy.LEVEL_LABEL.get(match.get("level"))
        return DigestItem(vehicle(listing), url, prefix, "".join(f" · {x}" for x in extra),
                          details=details, price=price(listing),
                          badge=label.split(" ", 1)[1] if label else None,
                          highlighted=match.get("level") == "high", score=match.get("score"), **visual)

    sections = [(DIGEST_SECTIONS[s], [item(it) for it in items if it["section"] == s])
                for s in DIGEST_SECTIONS]
    sections = [(title, rows) for title, rows in sections if rows]
    count = sum(len(rows) for _, rows in sections)
    c = Content(HEADER["digest"], f"{HEADER['digest']} en Ese Auto: {count} novedad"
                + ("es" if count != 1 else ""), sections=sections)
    if p.get("degraded"):
        c.lines.append(DIGEST_DEGRADED[p["degraded"] != 1].format(n=p["degraded"]))
    return c


# ---------------------------------------------------------------------------
# Renderings
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Button:
    text: str
    callback_data: str | None = None
    url: str | None = None


@dataclass(frozen=True)
class TelegramMessage:
    text: str
    buttons: tuple[tuple[Button, ...], ...] = ()


def telegram_buttons(n: Notification, links: Links, *, chosen: str | None = None) -> tuple[tuple[Button, ...], ...]:
    """⭐ Me interesa · ✖ Descartar · 🔎 Ver en Ese Auto (sección 7.2).
    Callback data: nt:<action>:<notification_id> (bot/notification_actions.py)."""
    if n.kind == "digest" or n.listing_id is None:
        return ()
    rows: list[tuple[Button, ...]] = [(
        Button(INTERESTED_DONE if chosen == "interested" else INTERESTED, callback_data=f"nt:interested:{n.id}"),
        Button(DISCARD_DONE if chosen == "discarded" else DISCARD, callback_data=f"nt:discarded:{n.id}"),
    )]
    if links.buttons_allowed and (detail := links.detail(n.id)):
        rows.append((Button(VIEW_IN_APP, url=detail),))
    return tuple(rows)


def telegram(n: Notification, links: Links, now: datetime) -> TelegramMessage:
    c = content(n, links, now)
    e = escape
    out = [f"<b>{e(c.header)}</b>"]
    if c.vehicle:
        out.append(f"<b>{e(c.vehicle)}</b>")
    out += [e(x) for x in c.lines]
    if c.link:
        out.append(f'<a href="{e(c.link.url)}">{e(c.link.label)}</a>')
    for title, rows in c.sections:
        out += ["", f"<b>{e(title)}</b>"]
        out += [f'{e(r.prefix)}<a href="{e(r.url)}">{e(r.text)}</a>{e(r.suffix)}' for r in rows]
    if c.notes:
        out += [""] + [e(x) for x in c.notes]
    return TelegramMessage("\n".join(out), telegram_buttons(n, links))


@dataclass(frozen=True)
class EmailMessage:
    subject: str
    text: str
    html: str
    # Replies to the remarketing emails reach someone who reads them.
    from_name: str | None = None
    reply_to: str | None = None
    logo: bool = True


def in_moment_offer(raw: Any) -> tuple[str, str] | None:
    """The pass's line and button text from payload.in_moment_offer
    ({"amount", "currency": "ARS", "days"}), or None when it isn't usable."""
    if not isinstance(raw, Mapping) or raw.get("currency") != "ARS":
        return None
    amount, days = _pesos(raw.get("amount")), raw.get("days")
    if not amount or isinstance(days, bool) or not isinstance(days, (int, float)) or days <= 0 or days != int(days):
        return None
    return IN_MOMENT_LINE.format(days=int(days)), IN_MOMENT_CTA.format(price=amount)


def email(n: Notification, links: Links, now: datetime) -> EmailMessage:
    c = content(n, links, now, owner=n.user_id)
    if n.kind in IN_MOMENT_KINDS and links.tracked and (offer := in_moment_offer(n.payload.get("in_moment_offer"))):
        c.offer_line, c.offer = offer[0], Link(offer[1], links.pass_offer(n.id, "email"))
    detail = links.detail(n.id, owner=n.user_id) if n.kind != "digest" and n.listing_id is not None else None
    # Keep Telegram/source links as they are. Email's main action brings people
    # to the analysis in Ese Auto, using the existing click-tracking route.
    if detail:
        c.link = Link("Ver auto en Ese Auto", detail)
    if n.kind != "digest":
        c.subject += " · Ese Auto"
    app_url = f"{links.base_url.rstrip('/')}/app" if links.tracked else None

    if n.kind == "opportunity" and n.payload.get("seller_unknown") is True:
        # PRO-01, option C: after the km and the price, email only.
        listing = n.payload.get("listing") or {}
        c.lines.insert(len([x for x in (km(listing), price(listing)) if x]), copy.SELLER_UNKNOWN)

    text = [c.header]
    if c.vehicle:
        text.append(c.vehicle)
    text += c.lines
    plans = links.plans()
    see_plans = f" {copy.PRO_TEASER['cta']}: {plans}" if plans else ""
    if c.margin_teaser:
        # Juan, 03/11: Pro's margin in view, locked; the figure is a fixed placeholder.
        text += [copy.PRO_TEASER["locked"].format(
                     label=f"{copy.PRO_TEASER['margin_label']}: {copy.PRO_TEASER['margin_figure']}"),
                 copy.PRO_TEASER["margin_note"] + see_plans]
    if c.questions:
        # With the block below, the footer («copiá el mensaje desde la ficha») would repeat it.
        text += ["", copy.QUESTIONS_TITLE] + [f"- {q}" for q in c.questions]
        text += [] if c.contact_message else [copy.QUESTIONS_FOOTER]
    if c.contact_message:
        text += ["", copy.CONTACT_MESSAGE["email_title"], *c.contact_message.splitlines(),
                 copy.CONTACT_MESSAGE["email_note"]]
    elif c.contact_teaser:
        text += ["", copy.PRO_TEASER["locked"].format(label=copy.CONTACT_MESSAGE["email_title"]),
                 copy.PRO_TEASER["contact_note"] + see_plans]
    if c.link:
        text.append(f"{c.link.label}: {c.link.url}")
    if c.offer_line and c.offer:
        text += ["", c.offer_line, f"{c.offer.label}: {c.offer.url}"]
    for title, rows in c.sections:
        text += ["", title]
        text += [f"{r.prefix}{r.text}{r.suffix}\n  {r.detail_url or r.url}" for r in rows]
    if app_url:
        text += ["", f"Ver mis búsquedas: {app_url}"]
    if c.notes:
        text += [""] + c.notes
    unsubscribe = links.unsubscribe(n.unsubscribe_token)
    footer = f"{EMAIL_FOOTER} {EMAIL_NOT_YOU}" if unsubscribe else EMAIL_FOOTER
    text += ["", "—", footer]
    if unsubscribe:
        text.append(f"{UNSUBSCRIBE_ALERTS}: {unsubscribe}")

    html = render_email_html(c, kind=n.kind, now=now, day=n.payload.get("date"),
                             detail_url=detail, app_url=app_url,
                             unsubscribe_url=unsubscribe, footer=footer,
                             unsubscribe_label=UNSUBSCRIBE_ALERTS,
                             open_pixel_url=links.open_pixel("n", n.id), plans_url=plans)
    return EmailMessage(c.subject, "\n".join(text), html)


def web(n: Notification, links: Links, now: datetime) -> dict[str, Any]:
    """Title and body lines for the web inbox (F4 renders the row itself)."""
    c = content(n, links, now)
    return {"title": c.header, "vehicle": c.vehicle, "lines": c.lines, "notes": c.notes}


# ---------------------------------------------------------------------------
# Plan emails (docs/MAILS_DE_PLAN.md): one per account and event, sent by
# notifications/lifecycle.py from the lifecycle_emails ledger. Not alerts: no
# listing and no /r/ link; the button goes through /m/<id>, which records
# lifecycle_email_clicked. The copy is the plans document's (fase 2): de vos,
# never «en tiempo real», «todos los portales» or «el más barato», and a
# sentence whose number is 0 is left out.
# ---------------------------------------------------------------------------

LIFECYCLE_EYEBROW = {"trial_no_matches": "TU PRUEBA GRATIS", "trial_ended": "TU PRUEBA GRATIS",
                     "pass_expiring": "TU PLAN PARTICULAR", "pass_expires_today": "TU PLAN PARTICULAR",
                     "count_after_expiry": "TU BÚSQUEDA", "search_activated": "TU BÚSQUEDA",
                     "bonus_trial_offer": "7 DÍAS GRATIS", "bonus_trial_ending": "TUS 7 DÍAS GRATIS",
                     "bonus_trial_ended": "TUS 7 DÍAS GRATIS", "trial_complete": "TU PRUEBA GRATIS",
                     "sell_reference_ready": "VENDER TU AUTO"}
# The free-trial ones reach email-only accounts too (nobody confirmed the
# address), so they don't say the reader created the search.
LIFECYCLE_FOOTER = {
    "trial_no_matches": "Recibís este email porque se activó una búsqueda gratis en Ese Auto con esta dirección.",
    "trial_ended": "Recibís este email porque se activó una búsqueda gratis en Ese Auto con esta dirección.",
    "trial_complete": "Recibís este email porque se activó una búsqueda gratis en Ese Auto con esta dirección.",
    "pass_expiring": "Recibís este email porque tenés Particular en Ese Auto.",
    "pass_expires_today": "Recibís este email porque tenés Particular en Ese Auto.",
    "count_after_expiry": "Recibís este email porque hubo una búsqueda activa en Ese Auto con esta dirección.",
    "search_activated": "Recibís este email porque se activó una búsqueda gratis en Ese Auto con esta dirección.",
    "bonus_trial_offer": "Recibís este email porque hubo una búsqueda activa en Ese Auto con esta dirección.",
    "bonus_trial_ending": "Recibís este email porque se activaron 7 días gratis en Ese Auto con esta dirección.",
    "bonus_trial_ended": "Recibís este email porque se activaron 7 días gratis en Ese Auto con esta dirección.",
    "sell_reference_ready": "Recibís este email porque pediste este aviso en Ese Auto. Es el único que te mandamos sobre esto.",
}

# search_activated: the first email an account gets, 45 minutes after its first search.
WELCOME_SUBJECT = "Tu búsqueda de {model} ya está activa"
WELCOME_SUBJECT_ANY = "Tu búsqueda ya está activa"
# Counts are what the person sees: with a free trial's quota, payload.found
# is the visible results and payload.hidden what the trial hides
# (20261207120000_trial_reserve.sql); trial_limit and trial_left say what's left.
WELCOME_FOUND = {1: "Ya encontramos 1 auto que coincide con tu búsqueda{model}{below}.",
                 "n": "Ya encontramos {n} autos que coinciden con tu búsqueda{model}{below}."}
WELCOME_BELOW = {1: ", y 1 está por debajo de publicaciones comparables",
                 "n": ", y {n} están por debajo de publicaciones comparables"}
WELCOME_HIDDEN = {1: "Hay 1 más que coincide y tu prueba no muestra.",
                  "n": "Hay {n} más que coinciden y tu prueba no muestra."}
WELCOME_ONLY_HIDDEN = {1: "Encontramos 1 auto que coincide con tu búsqueda{model}, pero tu prueba no lo muestra.",
                       "n": "Encontramos {n} autos que coinciden con tu búsqueda{model}, pero tu prueba no los muestra."}
WELCOME_NONE = "Ya estamos revisando las publicaciones{model}. Todavía no apareció ninguno que coincida."
WELCOME_NEXT = "De los nuevos que coincidan te avisamos por email."
WELCOME_TRIAL_LEFT = {1: "Tu prueba muestra hasta {limit} resultados y te queda 1: de los nuevos que coincidan te avisamos por email.",
                      "n": "Tu prueba muestra hasta {limit} resultados y te quedan {n}: de los nuevos que coincidan te avisamos por email."}
WELCOME_TRIAL_FULL = ("Tu prueba ya usó sus {limit} resultados, así que no vamos a avisarte de los nuevos. "
                      "Con Particular los ves todos y seguimos avisándote.")
# Notice mode (docs/PRUEBA_COMPLETA.md, payload.trial_notice): the trial is its
# limit, «50 publicaciones»; the first line counts everything that matches and
# nothing says what the trial shows or hides.
WELCOME_NOTICE_LEFT = "Tu prueba incluye {limit} publicaciones: de las nuevas que coincidan te avisamos por email."
WELCOME_NOTICE_FULL = ("Ya recibiste las {limit} publicaciones de tu prueba. "
                       "Con Particular las ves todas y seguimos avisándote.")
WELCOME_INBOX = ("Para que nuestras alertas no terminen en Spam o Promociones, agregá este remitente a tus "
                 "contactos o mové este email a Principal.")
WELCOME_CTA = "Ver mis resultados"
# The search's best matches so far, as cards under the button (payload.cars).
WELCOME_MAX_CARS = 3
WELCOME_CARS = {1: "El mejor hasta ahora", "n": "Los mejores hasta ahora"}
WELCOME_CAR_BELOW = "{d}% debajo de publicaciones comparables"
# PAR-05, Prueba B: one question under the button, while app_config.sell_intent.ask
# is on. Each answer opens /vender-mi-auto, which asks to confirm it.
SELL_INTENT_QUESTION = "¿Tenés que vender tu auto actual para comprar?"
SELL_INTENT_ANSWERS = (("si", "Sí"), ("no", "No"))

# sell_reference_ready (TPA-14): the notice promised after «Sí» («¿Querés que te
# avisemos cuando esté?»). The button leads to /a-cuanto-publico-mi-auto, free and
# without signing in. Published prices, never an appraisal.
SELL_REFERENCE_SUBJECT = "Ya podés ver a cuánto publicar tu auto"
SELL_REFERENCE_LINES = (
    "Nos pediste que te avisáramos cuando estuviera la referencia de precios para el auto que vas a vender. Ya está.",
    "Cargás marca, modelo, año y kilómetros, y ves cuánto piden hoy por autos parecidos. Es gratis.",
    "Son precios publicados, no de venta cerrada. Te sirven para decidir a cuánto publicar; no son una valuación de tu auto.",
)
SELL_REFERENCE_CTA = "Ver cuánto piden"

NO_MATCHES_SUBJECT = "Tu búsqueda de {model} todavía no tuvo coincidencias nuevas"
NO_MATCHES_SUBJECT_ANY = "Tu búsqueda todavía no tuvo coincidencias nuevas"
NO_MATCHES_BODY = ("En las primeras 24 horas no apareció ningún auto nuevo con tus filtros. "
                   "Si ampliás años, kilómetros o zona, vas a ver más opciones en lo que queda de la prueba.")
NO_MATCHES_CTA = "Ajustar filtros"

TRIAL_ENDED_SUBJECT = "Terminó tu prueba: encontramos {found} para tu búsqueda"
TRIAL_ENDED_TITLE = "Terminó tu prueba"
TRIAL_ENDED_FOUND = "En 3 días encontramos {found} para tu búsqueda{model}{below}."
TRIAL_ENDED_BELOW = ", y {n} {verb} por debajo de publicaciones comparables"
TRIAL_ENDED_HIDDEN = {1: "Hay 1 más que coincidía y tu prueba no mostraba: podés verla con Particular.",
                      "n": "Hay {n} más que coincidían y tu prueba no mostraba: podés verlas con Particular."}
TRIAL_ENDED_ONLY_HIDDEN = {1: "En 3 días encontramos 1 auto para tu búsqueda{model} que tu prueba no mostraba: podés verlo con Particular.",
                           "n": "En 3 días encontramos {n} autos para tu búsqueda{model} que tu prueba no mostraba: podés verlos con Particular."}
TRIAL_ENDED_OFFER = ("Para seguir recibiendo avisos, Particular sale {price} por {days} días, "
                     "con {searches} búsquedas y pago único.")
TRIAL_ENDED_OFFER_FALLBACK = "Para seguir recibiendo avisos, elegí Particular."
TRIAL_ENDED_KEEP = "Tu historial y tus favoritos quedan guardados."
TRIAL_ENDED_CTA = "Seguir con Particular"
# With payload.offer 'pass_7' (20270212120000_post_trial_week.sql) the button
# lands on the 7-day pass: the email names both prices and the button the lower one.
TRIAL_ENDED_OFFER_WEEK = ("Para seguir recibiendo avisos, Particular sale {price_7} por {days_7} días "
                          "o {price_30} por {days_30}, pago único.")
TRIAL_ENDED_CTA_WEEK = "Seguir por {price}"

# trial_complete (docs/PRUEBA_COMPLETA.md): once, an hour after the trial used
# its publicaciones (payload.total, the account's limit). shown and hidden are
# the picked search's, as the page counts them.
TRIAL_COMPLETE_TITLE = "Ya recibiste las {total} publicaciones de tu prueba"
TRIAL_COMPLETE_HIDDEN = {1: "Hay 1 más que coincide con tu búsqueda{model}.",
                         "n": "Hay {n} más que coinciden con tu búsqueda{model}."}
TRIAL_COMPLETE_CTA = "Seguir recibiendo"
TRIAL_COMPLETE_OFFER = ("Para seguir recibiendo, Particular sale {price_7} por {days_7} días "
                        "o {price_30} por {days_30}, pago único.")

PASS_SUBJECT = {"pass_expiring": "Te quedan 5 días de Ese Auto",
                "pass_expires_today": "Hoy vence tu acceso a Ese Auto"}
# A short pass's notice (payload.days_left, docs/PASE_7_Y_PERDIDAS.md): 2 days before.
PASS_SUBJECT_DAYS = "Te quedan {days} días de Ese Auto"
PASS_FOUND = "Desde que activaste Particular encontramos {found}{below}."
PASS_BELOW = ", {n} por debajo de comparables"
PASS_EXTEND = "Si todavía no lo encontraste, extendé 30 días más: se suman a tu vencimiento."
# A pass that already ended (early on its last day) restarts from the payment.
PASS_EXTEND_ENDED = "Si todavía no lo encontraste, extendé 30 días más."
PASS_LAST_DAY = "Desde mañana dejamos de buscar y de avisarte. Tu historial y tus favoritos quedan guardados."
PASS_KEEP = "Tu historial y tus favoritos quedan guardados."
PASS_CTA = "Extender 30 días"
# Renewing a 7-day pass (payload.offer = pass_7): the same pass first, with both
# prices from app_config.pro_offer. Without both usable, the lines above.
PASS_EXTEND_WEEK = ("Si todavía no lo encontraste, extendé {days_7} días más por {price_7}, "
                    "o {days_30} por {price_30}: se suman a tu vencimiento.")
PASS_EXTEND_WEEK_ENDED = "Si todavía no lo encontraste, extendé {days_7} días más por {price_7}, o {days_30} por {price_30}."
PASS_CTA_DAYS = "Extender {days} días"

# 2.5: the best car that appeared since access ended (payload.car, picked by
# public.missed_car), «la oportunidad que te perdiste»; without one, the count.
# N is never 0 (no email then).
MISSED_SUBJECT = {True: "Te perdiste este {car}", False: "Apareció este {car} y tu búsqueda estaba pausada"}
MISSED_SUBJECT_DIFF = ", {d}% debajo de comparables"
MISSED_TITLE = {True: "La oportunidad que te perdiste", False: "Esto apareció mientras tu búsqueda estaba pausada"}
MISSED_DIFF = "{d}% debajo de publicaciones comparables."
MISSED_BELOW = "Por debajo de publicaciones comparables."
MISSED_GONE = {1: "Estuvo publicado 1 día y ya no está.", "n": "Estuvo publicado {n} días y ya no está."}
MISSED_GONE_ANY = "Ya no está publicado."
MISSED_ACTIVE = "Todavía está publicado: reactivá tu búsqueda para verlo."
MISSED_ALERT = "Con tu búsqueda activa, te hubiéramos avisado."
MISSED_MORE = "Y no fue el único: desde que venció tu acceso aparecieron {n} autos nuevos para tu búsqueda{below}."
MISSED_MORE_BELOW = ", {n} por debajo de comparables"
COUNT_SUBJECT = {1: "Apareció 1 auto nuevo para tu búsqueda{model}",
                 "n": "Aparecieron {n} autos nuevos para tu búsqueda{model}"}
COUNT_FOUND = {1: "Desde que venció tu acceso apareció 1 auto nuevo que coincide con tu búsqueda{below}.",
               "n": "Desde que venció tu acceso aparecieron {n} autos nuevos que coinciden con tu búsqueda{below}."}
COUNT_BELOW = {1: ", y 1 está por debajo de comparables", "n": ", y {n} están por debajo de comparables"}
COUNT_REACTIVATE = {1: "Reactivá para verlo.", "n": "Reactivá para verlos."}
COUNT_CTA = "Reactivar por {price}"
COUNT_CTA_FALLBACK = "Reactivar"
COUNT_CTA_WEEK = "Reactivar desde {price}"

# The extra 7-day trial: once per account, on day 7 after the 72 h trial ended.
BONUS_SUBJECT = "Te damos 7 días más para tu búsqueda de {model}"
BONUS_SUBJECT_ANY = "Te damos 7 días más para tu búsqueda"
BONUS_NEW = {1: "Desde que pausamos tu búsqueda apareció 1 auto nuevo.",
             "n": "Desde que pausamos tu búsqueda aparecieron {n} autos nuevos."}
BONUS_FOUND = {1: "En tu prueba encontramos 1 auto.", "n": "En tu prueba encontramos {n} autos."}
BONUS_BODY = "Reactivala gratis 7 días, sin tarjeta."
BONUS_CTA = "Activar mis 7 días"

BONUS_ENDING_SUBJECT = "Te quedan 2 días gratis para tu búsqueda{model}"
BONUS_ENDING_TITLE = "Te quedan 2 días gratis"
BONUS_ENDING_FOUND = {1: "Ya encontramos 1 auto.", "n": "Ya encontramos {n} autos."}
BONUS_ENDING_LAST = "El {day} tu búsqueda se pausa."
BONUS_ENDING_CTA = "Ver mis resultados"

BONUS_ENDED_TITLE = "Terminaron tus 7 días"
BONUS_ENDED_SUBJECT = "Terminaron tus 7 días: encontramos {found} para tu búsqueda"
BONUS_ENDED_FOUND = "Encontramos {found} para tu búsqueda{model}."
BONUS_ENDED_NONE = "Tu búsqueda queda guardada para cuando quieras seguir."

def _count(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def _cars(n: int) -> str:
    return f"{n} auto" if n == 1 else f"{n} autos"


def _pesos(amount: Any) -> str | None:
    """$15.000, as the plans document writes prices; None if the amount isn't usable."""
    if isinstance(amount, bool):
        return None
    try:
        value = float(amount)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    return "$" + f"{value:,.0f}".replace(",", ".")


def _plural(texts: Mapping[Any, str], n: int, **kw: Any) -> str:
    return texts[1].format(**kw) if n == 1 else texts["n"].format(n=n, **kw)


_AR = timezone(timedelta(hours=-3))


def _day_month(value: Any) -> str | None:
    """An ISO timestamp as 31/10, in Argentina; None if it isn't one."""
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.astimezone(_AR).strftime("%d/%m").lstrip("0")


def particular_price(offer: Mapping[str, Any] | None) -> str | None:
    """Particular's price from app_config.pro_offer ("$15.000"), or None if it isn't usable."""
    price = offer.get("pass_30") if isinstance(offer, Mapping) else None
    if isinstance(price, Mapping) and price.get("currency") == "ARS":
        return _pesos(price.get("amount"))
    return None


def _pass(offer: Mapping[str, Any] | None, key: str) -> tuple[str, int] | None:
    """A pass's price and days from app_config.pro_offer ("$5.000", 7), or None if it isn't usable."""
    price = offer.get(key) if isinstance(offer, Mapping) else None
    if not (isinstance(price, Mapping) and price.get("currency") == "ARS"):
        return None
    amount, days = _pesos(price.get("amount")), price.get("days")
    if amount and isinstance(days, int) and not isinstance(days, bool) and days > 0:
        return amount, days
    return None


def _pass_searches(limits: Mapping[str, Any] | None) -> int:
    """The pass plan's searches from app_config.plan_limits, 3 if unreadable."""
    pass_limits = limits.get("pass") if isinstance(limits, Mapping) else None
    searches = pass_limits.get("max_profiles") if isinstance(pass_limits, Mapping) else None
    return searches if isinstance(searches, int) and not isinstance(searches, bool) and searches > 0 else 3


def particular_offer(offer: Mapping[str, Any] | None, limits: Mapping[str, Any] | None) -> str:
    """Particular's price, days and searches from app_config (pro_offer,
    plan_limits); without a usable price, the plan without numbers (never a wrong one)."""
    month = _pass(offer, "pass_30")
    if month:
        return TRIAL_ENDED_OFFER.format(price=month[0], days=month[1], searches=_pass_searches(limits))
    return TRIAL_ENDED_OFFER_FALLBACK


def trial_complete_offer(offer: Mapping[str, Any] | None, limits: Mapping[str, Any] | None) -> str:
    """Both passes, the 7-day one first; without both usable, particular_offer's line."""
    week, month = _pass(offer, "pass_7"), _pass(offer, "pass_30")
    if week and month:
        return TRIAL_COMPLETE_OFFER.format(price_7=week[0], days_7=week[1], price_30=month[0], days_30=month[1])
    return particular_offer(offer, limits)


def _week_offer(payload: Mapping[str, Any], offer: Mapping[str, Any] | None) -> tuple[tuple[str, int], tuple[str, int]] | None:
    """Both passes when the email's button lands on the 7-day one (payload.offer)
    and both prices are usable; None keeps the 30-day copy."""
    week, month = _pass(offer, "pass_7"), _pass(offer, "pass_30")
    return (week, month) if payload.get("offer") == "pass_7" and week and month else None


def _missed(car: Any, found: int, below: int, link: Link) -> tuple[Content, str] | None:
    """2.5 with the car it missed: photo, price and why it mattered. None when
    the payload has no showable car (no price), so the email falls back to the count."""
    if not isinstance(car, Mapping) or car.get("price") is None or not (car.get("title") or car.get("model")):
        return None
    listing = {"make": car.get("make"), "model": car.get("model"), "trim": car.get("trim"),
               "year": car.get("year"), "title": car.get("title"), "price": car.get("price"),
               "currency": car.get("currency"), "mileage_km": car.get("km")}
    name, gone = vehicle(listing), car.get("gone") is True
    diff = car.get("diff_pct")
    diff = round(diff) if isinstance(diff, (int, float)) and not isinstance(diff, bool) and math.isfinite(diff) else 0
    subject = MISSED_SUBJECT[gone].format(car=name) + (MISSED_SUBJECT_DIFF.format(d=diff) if diff > 0 else "")
    lines = []
    if diff > 0:
        lines.append(MISSED_DIFF.format(d=diff))
    elif car.get("below") is True:
        lines.append(MISSED_BELOW)
    where = " · ".join(x for x in (km(listing), car.get("location") if isinstance(car.get("location"), str) else None)
                       if x)
    if where:
        lines.append(where)
    if tag := dealer_name_line(car.get("dealer_name")):
        lines.append(tag)
    if gone:
        days = _count(car.get("days_listed"))
        lines.append(_plural(MISSED_GONE, days) if days else MISSED_GONE_ANY)
    else:
        lines.append(MISSED_ACTIVE)
    lines.append(MISSED_ALERT)
    if found > 1:
        lines.append(MISSED_MORE.format(n=found, below=MISSED_MORE_BELOW.format(n=below) if below else ""))
    title = MISSED_TITLE[gone]
    return Content(title, subject, vehicle=name, lines=lines, link=link,
                   images=image_urls(car.get("images")), price=price(listing)), title


def _welcome_cars(cars: Any, url: str) -> list[DigestItem]:
    """The welcome's cars (payload.cars, public.welcome_cars): the search's
    best visible matches, as cards. Each one opens the email's own tracked
    link, which lands on the search. A malformed entry is left out."""
    out: list[DigestItem] = []
    for car in cars if isinstance(cars, list) else []:
        if not isinstance(car, Mapping) or car.get("price") is None:
            continue
        listing = {"make": car.get("make"), "model": car.get("model"), "trim": car.get("trim"),
                   "year": car.get("year"), "title": car.get("title"), "price": car.get("price"),
                   "currency": car.get("currency"), "mileage_km": car.get("km")}
        diff = car.get("diff_pct")
        diff = round(diff) if isinstance(diff, (int, float)) and not isinstance(diff, bool) and math.isfinite(diff) else 0
        details = [str(x) for x in (km(listing), car.get("location") if isinstance(car.get("location"), str) else None)
                   if x]
        if tag := dealer_name_line(car.get("dealer_name")):
            details.append(tag)
        out.append(DigestItem(vehicle(listing), url, details=details, price=price(listing),
                              badge=WELCOME_CAR_BELOW.format(d=diff) if diff > 0 else None, highlighted=diff > 0,
                              images=image_urls([car.get("image")]), detail_url=url))
    return out[:WELCOME_MAX_CARS]


def lifecycle_content(kind: str, payload: Mapping[str, Any], url: str, *,
                      offer: Mapping[str, Any] | None = None,
                      limits: Mapping[str, Any] | None = None) -> tuple[Content, str]:
    """The email of one ledger row: its Content and its title."""
    model = payload.get("model") if isinstance(payload.get("model"), str) and payload["model"].strip() else None
    if kind == "search_activated":
        found, below = _count(payload.get("found")), _count(payload.get("below"))
        hidden = _count(payload.get("hidden"))
        subject = WELCOME_SUBJECT.format(model=model) if model else WELCOME_SUBJECT_ANY
        of_model = f" de {model}" if model else ""
        limit = _count(payload.get("trial_limit"))
        notice = bool(limit) and payload.get("trial_notice") is True
        if notice and found + hidden:
            lines = [_plural(WELCOME_FOUND, found + hidden, model=of_model,
                             below=_plural(WELCOME_BELOW, below) if below else "")]
        elif found and not notice:
            lines = [_plural(WELCOME_FOUND, found, model=of_model, below=_plural(WELCOME_BELOW, below) if below else "")]
            if hidden:
                lines.append(_plural(WELCOME_HIDDEN, hidden))
        elif hidden and not notice:
            lines = [_plural(WELCOME_ONLY_HIDDEN, hidden, model=of_model)]
        else:
            lines = [WELCOME_NONE.format(model=f" para tu búsqueda{of_model}")]
        if not limit:
            lines.append(WELCOME_NEXT)
        elif notice:
            lines.append((WELCOME_NOTICE_LEFT if _count(payload.get("trial_left")) else WELCOME_NOTICE_FULL).format(limit=limit))
        elif left := _count(payload.get("trial_left")):
            lines.append(_plural(WELCOME_TRIAL_LEFT, left, limit=limit))
        else:
            lines.append(WELCOME_TRIAL_FULL.format(limit=limit))
        cars = _welcome_cars(payload.get("cars"), url)
        return Content(subject, subject, lines=[*lines, WELCOME_INBOX], link=Link(WELCOME_CTA, url),
                       sections=[(_plural(WELCOME_CARS, len(cars)), cars)] if cars else []), subject
    if kind == "trial_no_matches":
        subject = NO_MATCHES_SUBJECT.format(model=model) if model else NO_MATCHES_SUBJECT_ANY
        return Content(subject, subject, lines=[NO_MATCHES_BODY], link=Link(NO_MATCHES_CTA, url)), subject
    if kind == "trial_ended":
        found, below = _count(payload.get("found")), _count(payload.get("below"))
        hidden = _count(payload.get("hidden"))
        lines = []
        if found:
            below_text = (TRIAL_ENDED_BELOW.format(n=below, verb="estaba" if below == 1 else "estaban")
                          if below else "")
            lines.append(TRIAL_ENDED_FOUND.format(found=_cars(found), model=f" de {model}" if model else "",
                                                  below=below_text))
            if hidden:
                lines.append(_plural(TRIAL_ENDED_HIDDEN, hidden))
        elif hidden:
            lines.append(_plural(TRIAL_ENDED_ONLY_HIDDEN, hidden, model=f" de {model}" if model else ""))
        cta = TRIAL_ENDED_CTA
        if both := _week_offer(payload, offer):
            (price_7, days_7), (price_30, days_30) = both
            lines.append(TRIAL_ENDED_OFFER_WEEK.format(price_7=price_7, days_7=days_7, price_30=price_30, days_30=days_30))
            cta = TRIAL_ENDED_CTA_WEEK.format(price=price_7)
        else:
            lines.append(particular_offer(offer, limits))
        lines.append(TRIAL_ENDED_KEEP)
        subject = TRIAL_ENDED_SUBJECT.format(found=_cars(found)) if found else TRIAL_ENDED_TITLE
        return Content(TRIAL_ENDED_TITLE, subject, lines=lines, link=Link(cta, url)), TRIAL_ENDED_TITLE
    if kind == "trial_complete":
        total, hidden = _count(payload.get("total")), _count(payload.get("hidden"))
        if not total:
            raise ValueError("trial_complete without its total")
        title = TRIAL_COMPLETE_TITLE.format(total=total)
        lines = [_plural(TRIAL_COMPLETE_HIDDEN, hidden, model=f" de {model}" if model else "")] if hidden else []
        lines.append(trial_complete_offer(offer, limits))
        return Content(title, title, lines=lines, link=Link(TRIAL_COMPLETE_CTA, url)), title
    if kind in PASS_SUBJECT:
        found, below = _count(payload.get("found")), _count(payload.get("below"))
        ended = payload.get("ended") is True
        lines = [PASS_FOUND.format(found=_cars(found), below=PASS_BELOW.format(n=below) if below else "")] if found else []
        # The pass it would renew (the claim's payload.offer): the 7-day one names both prices.
        week, month = _pass(offer, "pass_7"), _pass(offer, "pass_30")
        cta = PASS_CTA
        if payload.get("offer") == "pass_7" and week and month:
            lines.append((PASS_EXTEND_WEEK_ENDED if ended else PASS_EXTEND_WEEK).format(
                price_7=week[0], days_7=week[1], price_30=month[0], days_30=month[1]))
            cta = PASS_CTA_DAYS.format(days=week[1])
        else:
            lines.append(PASS_EXTEND_ENDED if ended else PASS_EXTEND)
        if kind == "pass_expires_today":
            lines.append(PASS_KEEP if ended else PASS_LAST_DAY)
        days = payload.get("days_left")
        subject = (PASS_SUBJECT_DAYS.format(days=days)
                   if kind == "pass_expiring" and isinstance(days, int) and not isinstance(days, bool) and days > 1
                   else PASS_SUBJECT[kind])
        return Content(subject, subject, lines=lines, link=Link(cta, url)), subject
    if kind == "count_after_expiry":
        found, below = _count(payload.get("found")), _count(payload.get("below"))
        if not found:
            raise ValueError("count_after_expiry without new listings")
        price_label = particular_price(offer)
        cta = COUNT_CTA.format(price=price_label) if price_label else COUNT_CTA_FALLBACK
        if both := _week_offer(payload, offer):
            cta = COUNT_CTA_WEEK.format(price=both[0][0])
        if (missed := _missed(payload.get("car"), found, below, Link(cta, url))) is not None:
            return missed
        subject = _plural(COUNT_SUBJECT, found, model=f" de {model}" if model else "")
        lines = [_plural(COUNT_FOUND, found, below=_plural(COUNT_BELOW, below) if below else ""),
                 _plural(COUNT_REACTIVATE, found)]
        return Content(subject, subject, lines=lines, link=Link(cta, url)), subject
    if kind == "bonus_trial_offer":
        found, new = _count(payload.get("found")), _count(payload.get("new"))
        subject = BONUS_SUBJECT.format(model=model) if model else BONUS_SUBJECT_ANY
        lead = _plural(BONUS_NEW, new) if new else _plural(BONUS_FOUND, found) if found else ""
        return Content(subject, subject, lines=[f"{lead} {BONUS_BODY}".strip()],
                       link=Link(BONUS_CTA, url)), subject
    if kind == "bonus_trial_ending":
        found = _count(payload.get("found"))
        subject = BONUS_ENDING_SUBJECT.format(model=f" de {model}" if model else "")
        day = _day_month(payload.get("ends_at"))
        line = " ".join(x for x in (_plural(BONUS_ENDING_FOUND, found) if found else "",
                                    BONUS_ENDING_LAST.format(day=day) if day else "") if x)
        return Content(BONUS_ENDING_TITLE, subject, lines=[line] if line else [],
                       link=Link(BONUS_ENDING_CTA, url)), BONUS_ENDING_TITLE
    if kind == "bonus_trial_ended":
        found = _count(payload.get("found"))
        line = (BONUS_ENDED_FOUND.format(found=_cars(found), model=f" de {model}" if model else "")
                if found else BONUS_ENDED_NONE)
        subject = BONUS_ENDED_SUBJECT.format(found=_cars(found)) if found else BONUS_ENDED_TITLE
        both = _week_offer(payload, offer)
        cta = TRIAL_ENDED_CTA_WEEK.format(price=both[0][0]) if both else TRIAL_ENDED_CTA
        return Content(BONUS_ENDED_TITLE, subject, lines=[line], link=Link(cta, url)), BONUS_ENDED_TITLE
    if kind == "sell_reference_ready":
        return Content(SELL_REFERENCE_SUBJECT, SELL_REFERENCE_SUBJECT, lines=list(SELL_REFERENCE_LINES),
                       link=Link(SELL_REFERENCE_CTA, url)), SELL_REFERENCE_SUBJECT
    raise ValueError(f"unknown plan email kind: {kind}")


def sell_intent_settings(raw: Any) -> dict[str, bool]:
    """app_config.sell_intent: `ask` only when explicitly true (no row, no question)."""
    cfg = raw if isinstance(raw, Mapping) else {}
    return {"ask": cfg.get("ask") is True}


def lifecycle_email(row: Mapping[str, Any], links: Links, now: datetime, *,
                    offer: Mapping[str, Any] | None = None,
                    limits: Mapping[str, Any] | None = None,
                    remarketing: Mapping[str, Any] | None = None,
                    sell_intent: Mapping[str, Any] | None = None) -> EmailMessage:
    """A plan email for a lifecycle_emails row (id, kind, payload, unsubscribe_token).
    The welcome (search_activated) adds the PAR-05 question while
    app_config.sell_intent.ask is on and the links are tracked."""
    kind = row["kind"]
    if kind in REMARKETING_KINDS:
        return remarketing_email(row, links, now, remarketing=remarketing)
    if kind in WINBACK_KINDS:
        return winback_email(row, links, now, remarketing=remarketing)
    c, title = lifecycle_content(kind, row.get("payload") or {}, links.lifecycle(row["id"], owner=row.get("user_id")),
                                 offer=offer, limits=limits)
    footer = LIFECYCLE_FOOTER[kind]
    unsubscribe = links.unsubscribe(row.get("unsubscribe_token"))
    question = None
    if kind == "search_activated" and links.tracked and sell_intent_settings(sell_intent)["ask"]:
        question = (SELL_INTENT_QUESTION,
                    tuple(Link(label, links.sell_intent(row["id"], answer, owner=row.get("user_id")))
                          for answer, label in SELL_INTENT_ANSWERS))

    text = [c.header, *[x for x in (c.vehicle, c.price) if x], *c.lines, f"{c.link.label}: {c.link.url}"]
    for section, items in c.sections:
        text += ["", f"{section}:", *[" · ".join(x for x in (it.text, it.price, *it.details, it.badge) if x)
                                      for it in items]]
    if question:
        text += ["", question[0], *[f"{a.label}: {a.url}" for a in question[1]]]
    text += ["", "—", footer]
    if unsubscribe:
        text.append(f"{UNSUBSCRIBE}: {unsubscribe}")

    html = render_email_html(c, kind=kind, now=now, day=None, detail_url=None, app_url=None,
                             unsubscribe_url=unsubscribe, footer=footer, unsubscribe_label=UNSUBSCRIBE,
                             eyebrow=LIFECYCLE_EYEBROW[kind], title=title, preheader=_preheader(c, title),
                             open_pixel_url=links.open_pixel("m", row["id"]), question=question)
    return EmailMessage(c.subject, "\n".join(text), html)


def _preheader(c: Content, title: str) -> str:
    first = c.lines[0] if c.lines else title
    return f"{c.vehicle}, {c.price}. {first}" if c.vehicle and c.price else first


# ---------------------------------------------------------------------------
# Remarketing (docs/MAILS_DE_PLAN.md, «Remarketing»): accounts without a
# search. Same brand template as the plan emails: one short line and one
# button into the app. The follow-up adds a small link to /f/<id>, where the
# person picks why they stopped (it asks to confirm: mail scanners open every
# link). app_config.remarketing.reply_to, when set, receives the replies.
# ---------------------------------------------------------------------------

REMARKETING_KINDS = ("search_abandoned", "search_not_started", "search_feedback")
REMARKETING_DEFAULTS = {"reply_to": None}

# (reason, label), in the order the page /f lists them (web/lib/email-feedback-reasons.ts).
FEEDBACK_REASONS = (("browsing", "Solo estaba mirando"),
                    ("missing_model", "No encontré mi modelo o versión"),
                    ("wrong_search", "La búsqueda que armaron no era lo que pedí"),
                    ("unclear", "No entendí qué hace Ese Auto"),
                    ("bought", "Ya compré un auto"),
                    ("other", "Otro motivo"))

REMARKETING_EYEBROW = "TU BÚSQUEDA"
ABANDONED_TITLE = "Tu búsqueda de {model} está lista"
ABANDONED_TITLE_ANY = "Tu búsqueda está lista"
ABANDONED_BODY = "La armamos con lo que nos escribiste. Activala y te avisamos cuando aparezca."
ABANDONED_CTA = "Activar mi búsqueda"

NOT_STARTED_TITLE = "¿Qué auto estás buscando?"
NOT_STARTED_BODY = "Contanos con tus palabras y revisamos las publicaciones por vos."
NOT_STARTED_CTA = "Empezar mi búsqueda"

FEEDBACK_TITLE = "Tu {model} te está esperando"
FEEDBACK_TITLE_ANY = "Tu próximo auto te está esperando"
FEEDBACK_BODY = "Activá tu búsqueda en un minuto y dejá que busquemos por vos."
FEEDBACK_LINK = "¿Algo te frenó? Contanos"
REMARKETING_FOOTER = "Recibís este email porque se creó una cuenta en Ese Auto con esta dirección."


def remarketing_settings(raw: Any) -> dict[str, Any]:
    """app_config.remarketing: reply_to, only when it looks like one address."""
    cfg = raw if isinstance(raw, Mapping) else {}
    reply_to = cfg.get("reply_to")
    reply_to = reply_to.strip() if isinstance(reply_to, str) else ""
    return {"reply_to": reply_to if "@" in reply_to and "\n" not in reply_to else None}


def remarketing_email(row: Mapping[str, Any], links: Links, now: datetime, *,
                      remarketing: Mapping[str, Any] | None = None) -> EmailMessage:
    """One remarketing email for a lifecycle_emails row (id, kind, payload, user_id, unsubscribe_token)."""
    kind, payload = row["kind"], row.get("payload") or {}
    owner = row.get("user_id")
    action = links.lifecycle(row["id"], owner=owner)
    model = payload.get("model") if isinstance(payload.get("model"), str) and payload["model"].strip() else None
    feedback = None
    if kind == "search_abandoned":
        title = ABANDONED_TITLE.format(model=model) if model else ABANDONED_TITLE_ANY
        line, cta = ABANDONED_BODY, ABANDONED_CTA
    elif kind == "search_not_started":
        title, line, cta = NOT_STARTED_TITLE, NOT_STARTED_BODY, NOT_STARTED_CTA
    elif kind == "search_feedback":
        title = FEEDBACK_TITLE.format(model=model) if model else FEEDBACK_TITLE_ANY
        line = FEEDBACK_BODY
        cta = ABANDONED_CTA if payload.get("after") == "search_abandoned" else NOT_STARTED_CTA
        feedback = Link(FEEDBACK_LINK, links.feedback(row["id"], owner=owner))
    else:
        raise ValueError(f"unknown remarketing kind: {kind}")

    c = Content(title, title, lines=[line], link=Link(cta, action))
    unsubscribe = links.unsubscribe(row.get("unsubscribe_token"))
    text = [title, line, f"{cta}: {action}"]
    if feedback:
        text.append(f"{feedback.label}: {feedback.url}")
    text += ["", "—", REMARKETING_FOOTER]
    if unsubscribe:
        text.append(f"{UNSUBSCRIBE}: {unsubscribe}")
    html = render_email_html(c, kind=kind, now=now, day=None, detail_url=None, app_url=None,
                             unsubscribe_url=unsubscribe, footer=REMARKETING_FOOTER, unsubscribe_label=UNSUBSCRIBE,
                             eyebrow=REMARKETING_EYEBROW, title=title, preheader=line,
                             open_pixel_url=links.open_pixel("m", row["id"]), secondary=feedback)
    return EmailMessage(title, "\n".join(text), html, reply_to=remarketing_settings(remarketing)["reply_to"])


# ---------------------------------------------------------------------------
# Reactivación (docs/MAILS_DE_PLAN.md, «Reactivación»): one-off emails for
# trials that ended more than 22 days ago, texts approved by Juan on
# 26/12/2026. Same brand template; the button goes through /m/<id>.
#   winback_seen_car  a car the account looked at, still published, with its
#                     price drop when there is one; button to its public
#                     page /precio/<id>-<sig> (the row's target, set by the worker).
#   winback_found     «¿Encontraste tu {modelo}?», from Juan; button to
#                     /app/bonus and a small «Ya compré» link to /f/<id>?r=bought.
#                     Replies go to app_config.remarketing.reply_to.
# ---------------------------------------------------------------------------

WINBACK_KINDS = ("winback_seen_car", "winback_found")
WINBACK_EYEBROW = "TU BÚSQUEDA"
WINBACK_FOOTER = "Recibís este email porque hubo una búsqueda activa en Ese Auto con esta dirección."
SEEN_DROP_SUBJECT = "Bajó de precio el {car} que miraste"
SEEN_DROP_TITLE = "Bajó de precio el {model} que miraste"
SEEN_DROP_LINE = "Bajó {amount} desde que lo miraste."
SEEN_SUBJECT = "El {car} que miraste sigue publicado"
SEEN_TITLE = "El {model} que miraste sigue publicado"
SEEN_ANY = "auto"
SEEN_CTA = "Ver si está bien de precio"
FOUND_TITLE = "¿Encontraste tu {model}?"
FOUND_TITLE_ANY = "¿Encontraste tu auto?"
FOUND_HELLO = ("Hola, soy Juan, de Ese Auto. Si seguís buscando, te reactivo la búsqueda 7 días gratis, "
               "sin tarjeta.")
FOUND_REPLY = "Y si querés contarme cómo te fue, respondé este mail."
FOUND_CTA = "Sigo buscando"
FOUND_BOUGHT = "Ya compré"


def _amount(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    value = float(value)
    return value if math.isfinite(value) and value > 0 else None


def _text(value: Any) -> str | None:
    return str(value).strip() or None if isinstance(value, (str, int)) and not isinstance(value, bool) else None


def winback_seen_car_content(payload: Mapping[str, Any], url: str) -> tuple[Content, str]:
    """Campaign 1: the car (public.winback_car) with its drop, or that it is still published."""
    now_price = _amount(payload.get("price"))
    if now_price is None or not isinstance(payload.get("listing_id"), int):
        raise ValueError("winback_seen_car without its car")
    model = _text(payload.get("model"))
    car = " ".join(x for x in (model, _text(payload.get("trim")), _text(payload.get("year"))) if x) if model else None
    currency = payload.get("currency") if isinstance(payload.get("currency"), str) else None
    listing = {"make": payload.get("make"), "model": payload.get("model"), "trim": payload.get("trim"),
               "year": payload.get("year"), "title": payload.get("title"), "price": now_price,
               "currency": currency, "mileage_km": payload.get("km")}
    old = _amount(payload.get("old_price"))
    drop = old - now_price if old is not None and old > now_price else None
    lines = [SEEN_DROP_LINE.format(amount=copy.money(drop, currency))] if drop else []
    where = " · ".join(x for x in (km(listing), _text(payload.get("location"))) if x)
    if where:
        lines.append(where)
    if drop:
        subject, title = (SEEN_DROP_SUBJECT.format(car=car or SEEN_ANY),
                          SEEN_DROP_TITLE.format(model=model or SEEN_ANY))
    else:
        subject, title = SEEN_SUBJECT.format(car=car or SEEN_ANY), SEEN_TITLE.format(model=model or SEEN_ANY)
    c = Content(title, subject, vehicle=vehicle(listing), lines=lines, link=Link(SEEN_CTA, url),
                images=image_urls(payload.get("images")), price=price(listing),
                previous_price=copy.money(old, currency) if drop else None)
    return c, title


def winback_email(row: Mapping[str, Any], links: Links, now: datetime, *,
                  remarketing: Mapping[str, Any] | None = None) -> EmailMessage:
    """One winback email for a lifecycle_emails row (id, kind, payload, user_id, unsubscribe_token)."""
    kind, payload = row["kind"], row.get("payload") or {}
    action = links.lifecycle(row["id"], owner=row.get("user_id"))
    reply_to = None
    secondary = None
    if kind == "winback_seen_car":
        c, title = winback_seen_car_content(payload, action)
    elif kind == "winback_found":
        model = _text(payload.get("model"))
        title = FOUND_TITLE.format(model=model) if model else FOUND_TITLE_ANY
        reply_to = remarketing_settings(remarketing)["reply_to"]
        c = Content(title, title, lines=[FOUND_HELLO, *([FOUND_REPLY] if reply_to else [])],
                    link=Link(FOUND_CTA, action))
        secondary = Link(FOUND_BOUGHT, links.feedback(row["id"], "bought", owner=row.get("user_id")))
    else:
        raise ValueError(f"unknown winback kind: {kind}")

    unsubscribe = links.unsubscribe(row.get("unsubscribe_token"))
    text = [title, *[x for x in (c.vehicle, f"Antes: {c.previous_price}" if c.previous_price else None, c.price) if x],
            *c.lines, f"{c.link.label}: {c.link.url}"]
    if secondary:
        text.append(f"{secondary.label}: {secondary.url}")
    text += ["", "—", WINBACK_FOOTER]
    if unsubscribe:
        text.append(f"{UNSUBSCRIBE}: {unsubscribe}")
    html = render_email_html(c, kind=kind, now=now, day=None, detail_url=None, app_url=None,
                             unsubscribe_url=unsubscribe, footer=WINBACK_FOOTER, unsubscribe_label=UNSUBSCRIBE,
                             eyebrow=WINBACK_EYEBROW, title=title, preheader=c.lines[0] if c.lines else title,
                             open_pixel_url=links.open_pixel("m", row["id"]), secondary=secondary)
    return EmailMessage(c.subject, "\n".join(text), html, reply_to=reply_to)
