"""From pipeline events to notifications rows (sección 7).

    new matches (pipeline/scheduler.py)          ─┐
    price_drop / listing_gone (ingest, enrich,    ├─▶ engine.decide_all ─▶ notifications
      watchlist: pipeline/ingest.ListingEvent)   ─┘         (queued | digest)

The `Notifier` owns the channels: an event only becomes rows for the
channels the user can receive (Telegram linked, an email, a configured
adapter). `deliver()` then sends what is queued (notifications/dispatch.py).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Mapping, Sequence

import db
from db.repos import fx as fx_repo
from db.repos import guides as guides_repo
from db.repos import listings as listings_repo
from db.repos import notifications as repo
from intelligence import cost_estimator, margin
from intelligence import config
from intelligence import contact_message, price_why
from intelligence import dealer as dealer_rules
from intelligence.matching import strict_seller_unknown
from intelligence.guides import GuideIndex, pick as pick_guide
from intelligence.seller_questions import question_texts
from intelligence.config import listing_noise
from notifications import decision_log, dispatch, repost_groups
from notifications.channels.base import Channel
from notifications.engine import (LISTING_GONE, MATCH, NONE, PRICE_DROP, R_HIDDEN_TRIAL, Audience, Event, Outcome,
                                  Rules, decide_all)
from notifications.media import image_urls
from notifications.templates import MAX_FLAGS


log = logging.getLogger("notifications")

# America/Argentina/Buenos_Aires (no DST since 2009): "today" for the daily cap.
AR = timezone(timedelta(hours=-3))


@dataclass(frozen=True)
class MatchCandidate:
    """A new, non-backfill match the crawl just stored."""
    profile_id: int
    listing_id: int
    match_id: int | None
    evaluation: Mapping[str, Any]        # Evaluation.row(): score, level, price_ref, red_flags
    repost: bool = False


async def load_noise() -> dict[str, bool]:
    """app_config.listing_noise: the switches of notifications' ruido de avisos (all off when unset).
    Never raises: a config read that fails leaves the alerts as they were."""
    try:
        return listing_noise(await db.get_config("listing_noise"))
    except Exception:
        log.warning("notifications: listing_noise unreadable, switches off", exc_info=True)
        return listing_noise(None)


def active(row: Mapping[str, Any] | None) -> bool:
    """A listing row that is no longer active (status gone) is never announced as a match or a drop."""
    return row is None or row.get("status") in (None, "active")


async def load_rules() -> Rules:
    gate = config.opportunity_gate(await db.get_config("opportunity_gate"))
    return Rules(alerts_max_per_user_day=int(config.config_number(
                     "alerts_max_per_user_day", await db.get_config("alerts_max_per_user_day"))),
                 price_drop_min_pct=float(config.config_number(
                     "price_drop_min_pct", await db.get_config("price_drop_min_pct"))),
                 opportunity_gate=gate["enabled"], opportunity_min_pct=float(gate["min_pct"]),
                 opportunity_min_n=int(gate["min_n"]))


def start_of_day(now: datetime) -> datetime:
    return now.astimezone(AR).replace(hour=0, minute=0, second=0, microsecond=0)


def deliverable(channels: Iterable[str], contact: Mapping[str, Any], available: Iterable[str]) -> tuple[str, ...]:
    """The profile's channels the user can actually receive."""
    available = set(available)
    out = []
    for ch in channels or ():
        if ch not in available:
            continue
        if ch == "telegram" and not contact.get("telegram_chat_id"):
            continue
        if ch == "email" and not contact.get("email"):
            continue
        out.append(ch)
    return tuple(dict.fromkeys(out))


# ---------------------------------------------------------------------------
# Payloads: what a notification needs to be rendered later, on any channel
# ---------------------------------------------------------------------------

def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value


def listing_payload(row: Mapping[str, Any], program: Mapping[str, Any] | None = None, *,
                    now: datetime | None = None) -> dict[str, Any]:
    """`program` (app_config.dealer_program, sanitized): with it, a visible
    dealer's car carries listing.dealer = {"label": "Promocionado", "name": …}
    (intelligence/dealer.label). Without a dealer, the same payload as before."""
    keys = ("title", "make", "model", "trim", "year", "mileage_km", "price", "currency", "url",
            "source", "location_text", "published_at", "first_seen_at")
    out = {k: _iso(row.get(k)) for k in keys}
    if out["price"] is not None:
        out["price"] = float(out["price"])
    out["id"] = row.get("id")
    out["images"] = image_urls(row.get("images"))
    # What the description says (normalization/description_facts.py): the
    # price is the cash one, the car can be financed.
    facts = row.get("description_facts") or {}
    if (facts.get("price_check") or {}).get("effective_kind") == "cash":
        out["price_kind"] = "cash"
    if (facts.get("financing") or {}).get("offered"):
        out["financing"] = True
    if row.get("price_source") == "description":
        # The price above isn't the published one: no PAR-03 drop line (digest).
        out["price_source"] = "description"
    if program is not None and (tag := dealer_rules.label(row, program, now=now or datetime.now(timezone.utc))):
        out["dealer"] = tag
    return out


def match_payload(match: Mapping[str, Any], min_n: int) -> dict[str, Any]:
    """Score and level; diff_pct only with enough comparables (§19). Also, when the match carries
    them, its scoring_version and the price reference it was decided with (n, level_used, median,
    p25, p75, diff_pct; f3 shadow, spec §4.4): data for the analysis only, no template, digest or
    engine rule reads them."""
    ref = match.get("price_ref") or {}
    enough = int(ref.get("n") or 0) >= min_n and ref.get("median")
    diff = ref.get("diff_pct") if enough else None
    out = {"score": match.get("score"), "level": match.get("level"),
           "diff_pct": float(diff) if diff is not None else None}
    if match.get("scoring_version"):
        out["scoring_version"] = match["scoring_version"]
    if decision_ref := decision_log.price_ref_json(ref):
        out["price_ref"] = decision_ref
    return out


def flag_texts(red_flags: Iterable[Mapping[str, Any]] | None,
               order: Sequence[str] | None = None) -> list[str]:
    """The first MAX_FLAGS texts by app_config.red_flags.order (PAR-02 resto,
    decision 8), read again at send time so it also reorders older matches;
    ids it does not list go last, in their stored order. Without an order,
    warnings first (the order before it existed)."""
    flags = list(red_flags or [])
    if order is None:
        flags.sort(key=lambda f: f.get("severity") != "warning")
    else:
        rank = {flag_id: i for i, flag_id in enumerate(order)}
        flags.sort(key=lambda f: rank.get(f.get("id"), len(rank)))
    return [f["text"] for f in flags[:MAX_FLAGS]]


async def flag_order() -> tuple[str, ...]:
    """app_config.red_flags.order as intelligence/config.flag_order reads it."""
    return config.flag_order((await db.get_config("red_flags", {}) or {}).get("order"))


def price_track_payload(row: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """PAR-03: what an alert keeps of a listing_price_tracks() row, only with a
    net drop (at least one drop counted and a last price under the first).
    Pesos stay in pesos (cum_ars) only when the listing was always in ARS; a
    currency change is told in dollars."""
    if not row or int(row.get("drops") or 0) <= 0 or row.get("cum_pct") is None or row["cum_pct"] <= 0:
        return None
    ars = row.get("first_currency") == "ARS" and row.get("last_currency") == "ARS"
    out: dict[str, Any] = {"drops": int(row["drops"]), "cum_pct": float(row["cum_pct"]),
                           "cum_usd": _num(row.get("cum_usd")), "currency": "ARS" if ars else "USD",
                           "first_at": _iso(row.get("first_at"))}
    if ars:
        out["cum_ars"] = float(row["first_price"] - row["last_price"])
    return out


def shows_published_price(row: Mapping[str, Any] | None) -> bool:
    """PAR-03: the alert shows the listing's effective price, the drops are of
    the published one; told together only when they are the same number (a
    price read from the description, a cash price say, is not)."""
    return bool(row) and row.get("price_source") != "description"


def payload(listing: Mapping[str, Any], match: Mapping[str, Any] | None, *, min_n: int,
            profile_name: str | None = None, order: Sequence[str] | None = None,
            program: Mapping[str, Any] | None = None, now: datetime | None = None,
            **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"listing": listing_payload(listing, program, now=now), "profile_name": profile_name}
    if match and match.get("level"):
        out["match"] = match_payload(match, min_n)
        out["red_flags"] = flag_texts(match.get("red_flags"), order)
    out.update({k: v for k, v in extra.items() if v is not None})
    return out


async def _price_why_email() -> bool:
    """app_config.price_why.email, only when explicitly true; a failed read keeps it off."""
    try:
        return (await db.get_config("price_why", {}) or {}).get("email") is True
    except Exception:
        log.debug("price_why not read", exc_info=True)
        return False


async def _cost_config() -> dict[str, Any] | None:
    """PAR-01: app_config.cost_estimator, parsed (None without a valid as_of)."""
    return cost_estimator.parse_config(await db.get_config("cost_estimator"))


async def _latest_fx() -> dict[str, Any] | None:
    async with db.connection() as cx:
        return await fx_repo.latest_stored(cx)


def total_cost_payload(listing: Mapping[str, Any], audience: Mapping[str, Any], cfg: Mapping[str, Any] | None,
                       fx_latest: Mapping[str, Any] | None, now: datetime) -> dict[str, Any] | None:
    """PAR-01: what an opportunity alert keeps of the total cost estimate, for
    the search's own zones (origin plus extra_locations). The same rules as the
    web's cards: cost_estimator.build_input on the listing row (partial
    price, effective seller, the dollar of price_usd or the latest stored quote)."""
    zones = cost_estimator.search_zones({"lat": audience.get("origin_lat"), "lon": audience.get("origin_lon"),
                                         "label": audience.get("location_label"),
                                         "extra_locations": audience.get("extra_locations")})
    built = cost_estimator.build_input(listing, zones, fx_latest, cfg, now.astimezone(AR).date())
    if built is None:
        return None
    est = cost_estimator.estimate(built["listing"], built["jurisdiction"], built["seller"], built["fx_latest"], cfg)
    return cost_estimator.email_payload(est) if est else None


def margin_payload(margin_ref: Mapping[str, Any] | None, audience: Mapping[str, Any]) -> dict[str, Any] | None:
    """PRO-02: what an alert keeps of matches.margin_ref (margin.email_payload,
    rounded and frozen), only when the plan has dealer_margin, plus usd_low
    (margin.threshold_low, unrounded), what the USD threshold compares."""
    if not audience.get("dealer_margin") or not isinstance(margin_ref, Mapping):
        return None
    out = margin.email_payload(margin_ref)
    if out is not None:
        out["usd_low"] = margin.threshold_low(margin_ref)
    return out


def margin_teaser(margin_ref: Mapping[str, Any] | None, audience: Mapping[str, Any]) -> bool | None:
    """Juan, 03/11: True when the plan lacks dealer_margin (Pro has it) and Pro
    would see a figure here; the email shows the line locked. Nothing of the
    margin itself reaches the payload."""
    if not audience.get("margin_locked") or not isinstance(margin_ref, Mapping):
        return None
    out = margin.email_payload(margin_ref)
    return True if out is not None and out.get("status") == margin.OK else None


async def _guides() -> tuple[GuideIndex, int]:
    """PAR-04: the published guides' questions and how many a listing gets,
    as the scorer reads them (the email's questions follow matches'). Never
    fails an alert: without them the email keeps the template questions."""
    from pipeline.scoring import guide_questions_limit
    try:
        limit = guide_questions_limit(await db.get_config("llm_limits"))
        async with db.connection() as cx:
            return await guides_repo.published_index(cx), limit
    except Exception:
        log.exception("notifications: model guides")
        return {}, 0


async def dealer_program(rows: Iterable[Mapping[str, Any] | None] | None = None) -> dict[str, Any] | None:
    """Agencias: app_config.dealer_program, sanitized, read once per batch.
    Given the batch's rows, None when none is a dealer's car: an ordinary
    batch reads no new config and its payloads stay as they were."""
    if rows is not None and not any(r is not None and dealer_rules.is_dealer_listing(r) for r in rows):
        return None
    return config.dealer_program(await db.get_config("dealer_program"))


def visible(row: Mapping[str, Any], program: Mapping[str, Any] | None, now: datetime) -> bool:
    """The send gate (intelligence/dealer.hidden_reason): a hidden dealer's
    car never becomes a notification (spec §2, point 5). Without a program
    (no dealer's car in the batch) every row passes."""
    return program is None or dealer_rules.hidden_reason(row, program, now=now) is None


async def _min_n() -> int:
    return int(config.comparables_config(await db.get_config("comparables"))["min_n"])


# ---------------------------------------------------------------------------
# Notifier
# ---------------------------------------------------------------------------

class Notifier:
    def __init__(self, channels: Mapping[str, Channel]) -> None:
        self.channels = dict(channels)

    @property
    def available(self) -> set[str]:
        return set(self.channels)

    def _audience(self, row: Mapping[str, Any]) -> Audience:
        return Audience(user_id=str(row["user_id"]),
                        channels=deliverable(row.get("channels") or (), row, self.available),
                        frequency=row.get("frequency") or "immediate",
                        min_level=row.get("min_level") or "good",
                        profile_id=row.get("profile_id"),
                        threshold_pct=row.get("threshold_pct"),
                        threshold_usd=row.get("threshold_usd"))

    async def on_matches(self, candidates: list[MatchCandidate], rows: Mapping[int, Mapping[str, Any]], *,
                         now: datetime | None = None) -> list[int]:
        """New matches → notifications. `rows` are the listings by id."""
        if not candidates:
            return []
        program = await dealer_program([rows.get(c.listing_id) for c in candidates])
        when = now or datetime.now(timezone.utc)
        candidates = [c for c in candidates
                      if c.listing_id not in rows or visible(rows[c.listing_id], program, when)]
        if candidates and (await load_noise())["ended_guard"]:
            candidates = [c for c in candidates if active(rows.get(c.listing_id))]
        if not candidates:
            return []
        audiences = await repo.profile_audiences(c.profile_id for c in candidates)
        pairs = [(str(audiences[c.profile_id]["user_id"]), c.listing_id)
                 for c in candidates if c.profile_id in audiences]
        states = await repo.interactions(pairs)
        # PAR-03: the drops go only in the opportunity email (engine.classify:
        # level high and not a repost), read once for the batch.
        # Not for a price read from the description: its drops are of another number.
        opportunity_ids = list(dict.fromkeys(c.listing_id for c in candidates if _with_track(c, rows.get(c.listing_id))))
        tracks = await repo.price_tracks(opportunity_ids) if opportunity_ids else {}
        # PAR-01: the total cost goes only in opportunities whose plan has it;
        # the config and the quote are read once for the batch.
        costed = [c for c in candidates if _opportunity(c) and (audiences.get(c.profile_id) or {}).get("total_cost")]
        cost_cfg = await _cost_config() if costed else None
        fx_latest = None
        if cost_cfg and any((rows.get(c.listing_id) or {}).get("currency") == "USD" for c in costed):
            fx_latest = await _latest_fx()
        min_n = await _min_n()
        order = await flag_order()
        guides, guide_limit = await _guides() if candidates else ({}, 0)
        # «¿Por qué a este precio?» (spec 2026-11-27 §5.4): one line in the opportunity email,
        # only with app_config.price_why.email explicitly true.
        why_on = await _price_why_email()
        events = []
        # f3 shadow (spec §4.4): every candidate, as this batch saw it, for the decision log.
        items: list[decision_log.CardItem] = []
        for c in candidates:
            a = audiences.get(c.profile_id)
            listing = rows.get(c.listing_id)
            if a is None or listing is None:
                items.append(decision_log.CardItem(c, None, listing, None))
                continue
            state = states.get((str(a["user_id"]), c.listing_id)) or {}
            ev = c.evaluation
            questions = question_texts(listing, ev.get("red_flags") or [], timing_belt=listing.get("timing_belt"),
                                       now=now or datetime.now(timezone.utc),
                                       guide=pick_guide(guides, listing), guide_limit=guide_limit)
            track = price_track_payload(tracks.get(c.listing_id)) if _with_track(c, listing) else None
            cost = (total_cost_payload(listing, a, cost_cfg, fx_latest, now or datetime.now(timezone.utc))
                    if cost_cfg and _opportunity(c) and a.get("total_cost") else None)
            # PRO-02: the margin line (and the USD threshold) only with the plan's flag.
            dealer = margin_payload(ev.get("margin_ref"), a)
            # PRO-01: the ready-to-send message, already rendered (never raises), Pro's opportunities only.
            contact = (contact_message.render(a.get("contact_template"), listing.get("catalog_model"),
                                              listing.get("year"), questions)
                       if _opportunity(c) and a.get("contact_email") else None)
            # Juan, 03/11: the other plans see both locked, never their data.
            locked_margin = margin_teaser(ev.get("margin_ref"), a)
            locked_contact = True if _opportunity(c) and a.get("contact_locked") else None
            # PRO-01, option C: «vendedor sin dato» in the opportunity email.
            seller_unknown = True if _opportunity(c) and strict_seller_unknown(ev.get("match_reasons")) else None
            why = (price_why.email_line(listing, match_payload(ev, min_n)["diff_pct"])
                   if why_on and _opportunity(c) else None)
            event = Event(
                MATCH, c.listing_id, self._audience(a), level=ev["level"], score=ev["score"],
                match_id=c.match_id, repost=c.repost, saved=bool(state.get("saved")),
                status=state.get("status"),
                payload=payload(listing, ev, min_n=min_n, profile_name=a["profile_name"], order=order,
                                program=program, now=when, questions=questions or None, price_track=track, total_cost=cost,
                                margin=dealer, contact_message=contact, seller_unknown=seller_unknown,
                                margin_teaser=locked_margin, contact_teaser=locked_contact, price_why=why))
            events.append(event)
            items.append(decision_log.CardItem(c, event, listing, a))
        # What f2 did with each event (a side channel: the decisions are the same without it).
        outcomes: dict[int, Outcome] = {}
        ids = await self._commit(events, now=now, outcomes=outcomes)
        # After the notifications committed, in its own transaction; never raises, and does nothing
        # unless the evaluations carry score_breakdown.shadow_f3 (score_model_f3.mode shadow).
        await decision_log.record_card(items, outcomes)
        return ids

    async def on_listing_events(self, listing_events: Iterable[Any], *, now: datetime | None = None,
                                matched_before: datetime | None = None) -> list[int]:
        """price_drop and listing_gone (pipeline/ingest.ListingEvent) → notifications.
        Run after re-scoring, so a price_drop carries the new score.
        `matched_before`: a backfill match counts only if generated before it
        (the first run of a target that ran before,
        pipeline/scheduler.process_batch); news matches and saved listings
        always do. A price_drop reaches a saved listing or a match of level
        match or better (engine.classify); following one only counts for
        listing_gone."""
        wanted = [e for e in listing_events if e.kind in (PRICE_DROP, LISTING_GONE)]
        if not wanted:
            return []
        ids = list(dict.fromkeys(e.listing_id for e in wanted))
        async with db.connection() as cx:
            rows = await listings_repo.rows_for_scoring(cx, ids)
        if (await load_noise())["ended_guard"]:
            # A drop of a listing that already ended is no news (listing_gone itself stays).
            wanted = [e for e in wanted if e.kind == LISTING_GONE or active(rows.get(e.listing_id))]
            if not wanted:
                return []
        by_listing: dict[int, list[dict[str, Any]]] = {}
        for a in await repo.listing_audiences(ids, matched_before=matched_before):
            by_listing.setdefault(a["listing_id"], []).append(a)
        min_n = await _min_n()
        order = await flag_order()
        program = await dealer_program(rows.values())
        when = now or datetime.now(timezone.utc)
        events = []
        for e in wanted:
            listing = rows.get(e.listing_id)
            if listing is None or not visible(listing, program, when):
                continue
            for a in by_listing.get(e.listing_id, []):
                drop = None
                if e.kind == PRICE_DROP:
                    drop = {"old_price": _num(e.old_price), "new_price": _num(e.new_price),
                            "currency": e.currency, "old_currency": e.old_currency or e.currency,
                            "drop_pct": e.drop_pct}
                events.append(Event(
                    e.kind, e.listing_id, self._audience(a), level=a.get("level"), score=a.get("score"),
                    match_id=a.get("match_id"), saved=bool(a.get("saved")), status=a.get("status"),
                    snapshot_id=e.snapshot_id, drop_pct=e.drop_pct,
                    payload=payload(listing, a, min_n=min_n, profile_name=a.get("profile_name"), order=order,
                                    program=program, now=when, price_drop=drop,
                                    margin=margin_payload(a.get("margin_ref"), a) if e.kind == PRICE_DROP else None,
                                    margin_teaser=margin_teaser(a.get("margin_ref"), a)
                                    if e.kind == PRICE_DROP else None)))
        return await self._commit(events, now=now)

    async def _commit(self, events: list[Event], *, now: datetime | None = None,
                      outcomes: dict[int, Outcome] | None = None) -> list[int]:
        """Decide and store the events. `outcomes`, when given, gets what happened to each event
        (engine.decide_all's trace, plus the ones the trial hides): the f3 shadow's decision log."""
        # What the trial hides is never announced: drop it before the engine
        # shares out the alerts of the day.
        hidden = await repo.hidden_pairs((e.audience.user_id, e.listing_id) for e in events)
        if outcomes is not None:
            for e in events:
                if (e.audience.user_id, e.listing_id) in hidden:
                    outcomes[id(e)] = Outcome(NONE, R_HIDDEN_TRIAL)
        events = [e for e in events if (e.audience.user_id, e.listing_id) not in hidden]
        if events and (await load_noise())["repost_groups"]:
            # One alert per car (notifications/repost_groups.py); the dropped ones are logged, not stored.
            matches = [e for e in events if e.kind == MATCH]
            twins = await repo.repost_twins(e.listing_id for e in matches)
            alerted = await repo.alerted_twins({e.audience.user_id for e in matches},
                                               {e.listing_id for e in matches})
            events, dropped = repost_groups.collapse(events, twins, alerted)
            if outcomes is not None:
                outcomes.update(dropped)
            if dropped:
                log.info("notifications: %d match events dropped as reposts of a car already alerted or "
                         "better placed in the batch", len(dropped))
        if not events:
            return []
        now = now or datetime.now(timezone.utc)
        users = {e.audience.user_id for e in events}
        existing = await repo.existing_keys(users, {e.listing_id for e in events})
        counts = await repo.sent_today(users, start_of_day(now))
        caps = await repo.alert_caps(users)
        decisions = decide_all(events, await load_rules(), sent_today=counts, existing=existing, caps=caps,
                               outcomes=outcomes)
        ids = await repo.insert_decisions(decisions)
        if decisions:
            log.info("notifications: %d events → %d decisions, %d new rows", len(events),
                     len(decisions), len(ids))
        return ids

    async def deliver(self) -> int:
        return await dispatch.deliver_pending(self.channels, on_presend=self._after_presend)

    async def _after_presend(self, result: Any) -> None:
        """What the pre-send check read (dispatch.presend_check), as any
        detail pass: re-score what changed, then its price_drop and
        listing_gone go to the engine (sent on the next drain)."""
        from pipeline.enrich import rescore_changed
        await rescore_changed(result)
        await self.on_listing_events(result.events)


def _opportunity(c: MatchCandidate) -> bool:
    """The match would be an opportunity alert (engine.classify), not a new_match."""
    return c.evaluation.get("level") == "high" and not c.repost


def _with_track(c: MatchCandidate, listing: Mapping[str, Any] | None) -> bool:
    """PAR-03: the alert tells the listing's drops (an opportunity whose price
    shown is the published one)."""
    return _opportunity(c) and shows_published_price(listing)


def _num(value: Any) -> float | None:
    return float(value) if value is not None else None
