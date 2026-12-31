"""notifications: the log of every alert (§21–22, sección 7).

One row per (decision, channel). Status: 'queued' (to send now), 'digest'
(waits for the daily summary), 'sent', 'failed'. The engine decides
(notifications/engine.py); this module reads who to notify and writes rows.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from db.pool import connection
from db.repos import dealers as dealers_repo


_CONTACT = "p.telegram_chat_id, p.email, p.email_unsubscribe_token::text AS unsubscribe_token "
# The search's opportunity threshold, only while the plan includes it (Pro, 3.2).
_THRESHOLD = ("CASE WHEN public.plan_feature(sp.user_id, 'threshold_alerts') "
              "THEN sp.opportunity_threshold_pct END AS threshold_pct ")
# PAR-01: whether the plan shows the total cost estimate, and the search's
# zones its jurisdiction comes from (origin plus filters.extra_locations).
# PRO-02: whether the plan shows the estimated dealer margin, and the search's
# threshold by margin in USD, only with that feature and at least the plan's
# min_threshold_usd (a lower value saved before a change of the minimum is ignored).
_MARGIN = ("public.plan_feature(sp.user_id, 'dealer_margin') AS dealer_margin, "
           "CASE WHEN public.plan_feature(sp.user_id, 'dealer_margin') "
           "      AND sp.opportunity_threshold_usd >= public.min_threshold_usd(sp.user_id) "
           "THEN sp.opportunity_threshold_usd END AS threshold_usd ")
_TOTAL_COST = ("public.plan_feature(sp.user_id, 'total_cost') AS total_cost, sp.origin_lat, sp.origin_lon, "
               "sp.filters->>'location_label' AS location_label, sp.filters->'extra_locations' AS extra_locations ")
# PRO-01: whether the opportunity email carries the «mensaje listo» block, and
# the user's template (linted again when rendered, contact_message.render).
_CONTACT_EMAIL = "public.plan_feature(sp.user_id, 'contact_email') AS contact_email, p.contact_template "


def _locked(feature: str, alias: str) -> str:
    """Juan, 03/11: a feature the user's plan lacks and Pro includes; the
    alert email shows it locked, never its data (templates.email)."""
    return (f"NOT public.plan_feature(sp.user_id, '{feature}') AND coalesce((SELECT c.value->'pro'->'{feature}' = 'true'::jsonb "
            f"FROM public.app_config c WHERE c.key = 'plan_limits'), false) AS {alias} ")


_MARGIN_LOCKED = _locked("dealer_margin", "margin_locked")
_CONTACT_LOCKED = _locked("contact_email", "contact_locked")


async def profile_audiences(profile_ids: Iterable[int]) -> dict[int, dict[str, Any]]:
    """Search profiles with their notification settings and the user's contacts
    (and, PAR-01, the total_cost flag and the search's zones; PRO-01, the
    contact_email flag and the user's contact_template; PRO-02, the
    dealer_margin flag and the threshold in USD)."""
    ids = list(dict.fromkeys(profile_ids))
    if not ids:
        return {}
    async with connection() as cx:
        rows = await (await cx.execute(
            "SELECT sp.id AS profile_id, sp.name AS profile_name, sp.user_id, "
            "       public.effective_search_frequency(sp.user_id, sp.notification_frequency)::text AS frequency, "
            "       sp.notify_min_level::text AS min_level, sp.channels, " + _THRESHOLD + ", " + _TOTAL_COST + ", "
            + _CONTACT_EMAIL + ", " + _MARGIN + ", " + _MARGIN_LOCKED + ", " + _CONTACT_LOCKED + ", "
            + _CONTACT +
            "  FROM search_profiles sp JOIN profiles p ON p.id = sp.user_id "
            " WHERE sp.id = ANY(%s) AND public.search_access_active(sp.id)", (ids,))).fetchall()
    return {r["profile_id"]: r for r in rows}


async def interactions(pairs: Iterable[tuple[str, int]]) -> dict[tuple[str, int], dict[str, Any]]:
    """(user_id, listing_id) → {saved, status}."""
    pairs = list(dict.fromkeys(pairs))
    if not pairs:
        return {}
    async with connection() as cx:
        rows = await (await cx.execute(
            "SELECT i.user_id::text AS user_id, i.listing_id, i.saved, i.status::text AS status "
            "  FROM user_listing_interactions i "
            "  JOIN unnest(%s::uuid[], %s::bigint[]) AS k (user_id, listing_id) "
            "    ON k.user_id = i.user_id AND k.listing_id = i.listing_id",
            ([p[0] for p in pairs], [p[1] for p in pairs]))).fetchall()
    return {(r["user_id"], r["listing_id"]): r for r in rows}


async def price_tracks(listing_ids: Iterable[int]) -> dict[int, dict[str, Any]]:
    """PAR-03: listing_id → its public.listing_price_tracks() row (drops,
    cum_pct, cum_usd… since the first snapshot). One query for the batch;
    listings without a priced snapshot are missing."""
    ids = list(dict.fromkeys(listing_ids))
    if not ids:
        return {}
    async with connection() as cx:
        rows = await (await cx.execute(
            "SELECT * FROM public.listing_price_tracks(%s::bigint[])", (ids,))).fetchall()
    return {r["listing_id"]: r for r in rows}


async def listing_audiences(listing_ids: Iterable[int], *,
                            matched_before: datetime | None = None) -> list[dict[str, Any]]:
    """Everyone a listing event concerns (price_drop, listing_gone): users with
    an enabled profile that matched it (their best match: highest level, then
    score) and users who saved or follow it. One row per (user, listing).
    `matched_before`: of the backfill matches, only those generated before it
    (not a first run's own, nor a rematch's for a search created since); a
    news match always counts: a batch that read the listing matched it as
    news, so at the stored price or an earlier one."""
    ids = list(dict.fromkeys(listing_ids))
    if not ids:
        return []
    async with connection() as cx:
        return await (await cx.execute(
            "WITH best AS ( "
            "  SELECT DISTINCT ON (sp.user_id, m.listing_id) sp.user_id, m.listing_id, "
            "         m.id AS match_id, m.level::text AS level, m.score, m.price_ref, m.red_flags, m.margin_ref, "
            "         sp.id AS profile_id, sp.name AS profile_name, "
            "         public.effective_search_frequency(sp.user_id, sp.notification_frequency)::text AS frequency, "
            "         sp.notify_min_level::text AS min_level, sp.channels, " + _THRESHOLD + ", " + _MARGIN + ", " + _MARGIN_LOCKED +
            "    FROM matches m JOIN search_profiles sp ON sp.id = m.search_profile_id "
            "   WHERE m.listing_id = ANY(%(ids)s) AND public.search_access_active(sp.id) "
            "     AND (%(before)s::timestamptz IS NULL OR m.generated_at < %(before)s OR NOT m.is_backfill) "
            "   ORDER BY sp.user_id, m.listing_id, m.level, m.score DESC "
            "), ix AS ( "
            "  SELECT user_id, listing_id, saved, status::text AS status "
            "    FROM user_listing_interactions WHERE listing_id = ANY(%(ids)s) "
            ") "
            "SELECT coalesce(best.user_id, ix.user_id)::text AS user_id, "
            "       coalesce(best.listing_id, ix.listing_id) AS listing_id, "
            "       best.match_id, best.level, best.score, best.price_ref, best.red_flags, "
            "       best.profile_id, best.profile_name, best.threshold_pct, "
            "       best.margin_ref, coalesce(best.dealer_margin, false) AS dealer_margin, best.threshold_usd, "
            "       coalesce(best.margin_locked, false) AS margin_locked, "
            "       coalesce(best.frequency, public.effective_search_frequency(p.id, 'immediate')::text) AS frequency, "
            "       coalesce(best.min_level, 'good') AS min_level, "
            "       coalesce(best.channels, "
            "                (SELECT array_agg(DISTINCT c) FROM search_profiles o, unnest(o.channels) c "
            "                  WHERE o.user_id = coalesce(best.user_id, ix.user_id) AND public.search_access_active(o.id)), "
            "                '{telegram,web}') AS channels, "
            "       coalesce(ix.saved, false) AS saved, ix.status, " + _CONTACT +
            "  FROM best FULL JOIN ix ON ix.user_id = best.user_id AND ix.listing_id = best.listing_id "
            "  JOIN profiles p ON p.id = coalesce(best.user_id, ix.user_id) "
            " WHERE public.commercial_access_active(p.id)",
            {"ids": ids, "before": matched_before})).fetchall()


async def existing_keys(user_ids: Iterable[str], listing_ids: Iterable[int]) -> set[tuple[str, str]]:
    """(user_id, dedupe_key) already notified for these users and listings."""
    users, listings = list(dict.fromkeys(user_ids)), list(dict.fromkeys(listing_ids))
    if not users or not listings:
        return set()
    async with connection() as cx:
        rows = await (await cx.execute(
            "SELECT DISTINCT user_id::text AS user_id, dedupe_key FROM notifications "
            " WHERE user_id = ANY(%s::uuid[]) AND listing_id = ANY(%s)", (users, listings))).fetchall()
    return {(r["user_id"], r["dedupe_key"]) for r in rows}


# The same car: a fingerprint or probable_repost_of link, or the same seller on the same source with the same
# make, model and year, a price within `tol` % and a km that does not contradict (a missing one never does).
# Not for a dealer (declared or inferred): two identical units of its stock are two cars (45 of the 52 repeats
# only this clause found, since 09/11, were dealers').
# The fingerprint alone misses the Facebook reposts without km (notifications/repost_groups.py).
REPOST_PRICE_TOL_PCT = 3.0
REPOST_KM_TOL_PCT = 2.0
_TWIN = (
    "(  (a.fingerprint IS NOT NULL AND a.fingerprint = t.fingerprint) "
    "   OR a.probable_repost_of = t.id OR t.probable_repost_of = a.id "
    "   OR (a.probable_repost_of IS NOT NULL AND a.probable_repost_of = t.probable_repost_of) "
    "   OR (a.source = t.source AND a.seller_key IS NOT NULL AND a.seller_key = t.seller_key "
    "       AND coalesce(a.seller_type::text, '') <> 'dealer' AND NOT coalesce(a.dealer_inferred, false) "
    "       AND coalesce(t.seller_type::text, '') <> 'dealer' AND NOT coalesce(t.dealer_inferred, false) "
    "       AND a.year IS NOT NULL AND a.year = t.year "
    "       AND lower(a.make) = lower(t.make) AND lower(a.model) = lower(t.model) "
    "       AND a.price_usd > 0 AND t.price_usd > 0 "
    "       AND abs(a.price_usd - t.price_usd) <= %(ptol)s / 100.0 * greatest(a.price_usd, t.price_usd) "
    "       AND (a.mileage_km IS NULL OR t.mileage_km IS NULL "
    "            OR abs(a.mileage_km - t.mileage_km) <= %(ktol)s / 100.0 * greatest(a.mileage_km, t.mileage_km)))) "
)


async def repost_twins(listing_ids: Iterable[int]) -> list[tuple[int, int]]:
    """Pairs (listing, twin) where both are among `listing_ids`: the same car listed twice in one batch."""
    ids = list(dict.fromkeys(listing_ids))
    if len(ids) < 2:
        return []
    async with connection() as cx:
        rows = await (await cx.execute(
            "SELECT a.id AS a, t.id AS b FROM listings a JOIN listings t ON t.id > a.id "
            " WHERE a.id = ANY(%(ids)s) AND t.id = ANY(%(ids)s) AND " + _TWIN,
            {"ids": ids, "ptol": REPOST_PRICE_TOL_PCT, "ktol": REPOST_KM_TOL_PCT})).fetchall()
    return [(r["a"], r["b"]) for r in rows]


async def alerted_twins(user_ids: Iterable[str], listing_ids: Iterable[int]) -> set[tuple[str, int]]:
    """(user, listing) of these where the user already got a new_match or opportunity alert
    (not a skipped one) about another listing that is the same car, whatever that listing's status."""
    users, ids = list(dict.fromkeys(user_ids)), list(dict.fromkeys(listing_ids))
    if not users or not ids:
        return set()
    async with connection() as cx:
        rows = await (await cx.execute(
            "SELECT DISTINCT n.user_id::text AS user_id, a.id AS listing_id "
            "  FROM listings a JOIN listings t ON t.id <> a.id AND " + _TWIN +
            "  JOIN notifications n ON n.listing_id = t.id "
            " WHERE a.id = ANY(%(ids)s) AND n.user_id = ANY(%(users)s::uuid[]) "
            "   AND n.kind IN ('new_match', 'opportunity') AND n.status <> 'skipped'",
            {"ids": ids, "users": users, "ptol": REPOST_PRICE_TOL_PCT, "ktol": REPOST_KM_TOL_PCT})).fetchall()
    return {(r["user_id"], r["listing_id"]) for r in rows}


async def sent_today(user_ids: Iterable[str], since: datetime) -> dict[str, int]:
    """Immediate alerts per user since `since` (the start of the day, ART):
    distinct dedupe keys, so one alert on three channels counts once. Alerts
    that reached a search's threshold (payload.threshold_pct, or PRO-02's
    payload.threshold_usd) don't count."""
    users = list(dict.fromkeys(user_ids))
    if not users:
        return {}
    async with connection() as cx:
        rows = await (await cx.execute(
            "SELECT user_id::text AS user_id, count(DISTINCT dedupe_key) AS n FROM notifications "
            " WHERE user_id = ANY(%s::uuid[]) AND created_at >= %s AND kind <> 'digest' "
            "   AND status IN ('queued', 'sent', 'failed') AND NOT (payload ? 'threshold_pct' OR payload ? 'threshold_usd') "
            " GROUP BY user_id", (users, since))).fetchall()
    return {r["user_id"]: r["n"] for r in rows}


async def hidden_pairs(pairs: Iterable[tuple[str, int]]) -> set[tuple[str, int]]:
    """The (user, listing) pairs a free trial's quota hides
    (public.free_result_allowed false): their alerts would be skipped at
    delivery, so they never reach the engine or take an alert of the day."""
    pairs = list(dict.fromkeys(pairs))
    if not pairs:
        return set()
    async with connection() as cx:
        rows = await (await cx.execute(
            "SELECT p.u::text AS user_id, p.l AS listing_id "
            "  FROM unnest(%s::uuid[], %s::bigint[]) AS p(u, l) "
            " WHERE NOT public.free_result_allowed(p.u, p.l)",
            ([u for u, _ in pairs], [lid for _, lid in pairs]))).fetchall()
    return {(r["user_id"], r["listing_id"]) for r in rows}


async def alert_caps(user_ids: Iterable[str]) -> dict[str, int]:
    """Each user's daily limit of immediate alerts (public.immediate_alert_cap:
    the plan's, the largest integer when it has no cap, or
    alerts_max_per_user_day in the open pilot)."""
    users = list(dict.fromkeys(user_ids))
    if not users:
        return {}
    async with connection() as cx:
        rows = await (await cx.execute(
            "SELECT u::text AS user_id, public.immediate_alert_cap(u) AS cap "
            "  FROM unnest(%s::uuid[]) AS u", (users,))).fetchall()
    return {r["user_id"]: r["cap"] for r in rows if r["cap"] is not None}


async def insert_decisions(decisions: Iterable[Any]) -> list[int]:
    """Insert engine Decisions; a (user, channel, dedupe_key) already there is
    skipped (§15). Returns the new ids."""
    ids: list[int] = []
    async with connection() as cx:
        for d in decisions:
            row = await (await cx.execute(
                "INSERT INTO notifications (user_id, match_id, listing_id, search_profile_id, kind, "
                "                           channel, status, dedupe_key, payload) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (user_id, channel, dedupe_key) DO NOTHING RETURNING id",
                (d.user_id, d.match_id, d.listing_id, d.profile_id, d.kind, d.channel, d.status,
                 d.dedupe_key, Jsonb(d.payload)))).fetchone()
            if row:
                ids.append(row["id"])
    return ids


# ---------------------------------------------------------------------------
# Delivery
# ---------------------------------------------------------------------------

async def queued(limit: int = 200) -> list[dict[str, Any]]:
    async with connection() as cx:
        return await (await cx.execute(
            "SELECT n.id, n.user_id::text AS user_id, n.kind::text AS kind, "
            "       n.channel::text AS channel, n.payload, n.listing_id, n.created_at, n.attempts, "
            + _CONTACT +
            "  FROM notifications n JOIN profiles p ON p.id = n.user_id "
            " WHERE n.status = 'queued' ORDER BY n.id LIMIT %s", (limit,))).fetchall()


async def prepare_delivery(notification_id: int) -> bool:
    """Check the current access just before dispatch, including an already queued alert."""
    async with connection() as cx:
        row = await (await cx.execute(
            "SELECT public.prepare_notification_delivery(%s) AS allowed", (notification_id,))).fetchone()
    return bool(row and row["allowed"])


async def in_moment_offer(user_id: str, piece: str) -> dict[str, Any] | None:
    """Oferta en el momento: the 7-day pass's price when `piece` applies to the
    account right now (public.in_moment_offer: its switch, the free plan and,
    for the email, a previous alert sent), else None."""
    async with connection() as cx:
        row = await (await cx.execute(
            "SELECT public.in_moment_offer(%s::uuid, %s) AS offer", (user_id, piece))).fetchone()
    return row["offer"] if row else None


async def delivery_payload(notification_id: int) -> dict[str, Any] | None:
    """The digest's payload after dispatch preparation removed ended ads."""
    async with connection() as cx:
        row = await (await cx.execute(
            "SELECT payload FROM notifications WHERE id = %s AND status = 'queued'",
            (notification_id,))).fetchone()
    return row["payload"] if row else None


async def mark_sent(notification_id: int, *, provider_id: str | None = None,
                    extra: dict[str, Any] | None = None) -> None:
    delivery = {"provider_id": provider_id} if provider_id else {}
    async with connection() as cx:
        row = await (await cx.execute(
            "UPDATE notifications SET status = 'sent', sent_at = now(), error = NULL, "
            "       attempts = attempts + 1, payload = payload || %s "
            " WHERE id = %s RETURNING user_id, kind::text AS kind, channel::text AS channel, "
            "       listing_id, search_profile_id, payload->'match'->>'level' AS level, "
            "       public.plan_limits_for(user_id)->>'plan' AS plan",
            (Jsonb({**(extra or {}), **({"delivery": delivery} if delivery else {})}),
             notification_id))).fetchone()
        if row:
            # Every kind but 'digest' is an immediate alert (the plan's measure).
            await insert_event(cx, row["user_id"], "alert_sent", {
                "notification_id": notification_id, "kind": row["kind"], "channel": row["channel"],
                "listing_id": row["listing_id"], "level": row["level"], "plan": row["plan"],
                "search_profile_id": row["search_profile_id"]})
            if (extra or {}).get("in_moment_offer"):
                # Oferta en el momento, pieza A: the email went out with the pass's line.
                await insert_event(cx, row["user_id"], "in_moment_offer_viewed", {
                    "piece": "email", "notification_id": notification_id, "kind": row["kind"]})


async def mark_retry(notification_id: int, error: str) -> None:
    async with connection() as cx:
        await cx.execute("UPDATE notifications SET attempts = attempts + 1, error = %s WHERE id = %s",
                         (error, notification_id))


async def mark_failed(notification_id: int, error: str) -> None:
    async with connection() as cx:
        await cx.execute("UPDATE notifications SET status = 'failed', attempts = attempts + 1, "
                         "  error = %s WHERE id = %s", (error, notification_id))


async def insert_event(cx: AsyncConnection, user_id: Any, name: str, props: dict[str, Any]) -> None:
    await cx.execute("INSERT INTO events (user_id, name, props) VALUES (%s, %s, %s)",
                     (user_id, name, Jsonb(props)))


# ---------------------------------------------------------------------------
# Digest
# ---------------------------------------------------------------------------

async def digest_users(since: datetime) -> list[dict[str, Any]]:
    """Users with something for the digest: rows waiting for it, or new
    (non-backfill) matches since `since`. With their channels (the union over
    their enabled profiles) and contacts."""
    async with connection() as cx:
        return await (await cx.execute(
            "SELECT p.id::text AS user_id, " + _CONTACT + ", "
            "       coalesce((SELECT array_agg(DISTINCT c) FROM search_profiles sp, unnest(sp.channels) c "
            "                  WHERE sp.user_id = p.id AND public.search_access_active(sp.id)), '{}') AS channels "
            "  FROM profiles p "
            " WHERE public.commercial_access_active(p.id) AND (EXISTS (SELECT 1 FROM notifications n WHERE n.user_id = p.id "
            "                  AND n.status = 'digest' AND n.digested_in IS NULL) "
            "    OR EXISTS (SELECT 1 FROM matches m JOIN search_profiles sp ON sp.id = m.search_profile_id "
            "                WHERE sp.user_id = p.id AND public.search_access_active(sp.id) AND NOT m.is_backfill "
            "                  AND m.generated_at >= %s)) "
            " ORDER BY p.id", (since,))).fetchall()


async def pending_digest(user_id: str, channel: str) -> list[dict[str, Any]]:
    async with connection() as cx:
        return await (await cx.execute(
            "SELECT id, kind::text AS kind, listing_id, match_id, payload FROM notifications "
            " WHERE user_id = %s AND channel::text = %s AND status = 'digest' AND digested_in IS NULL "
            "   AND public.notification_access_active(user_id, search_profile_id, listing_id) "
            "   AND (kind NOT IN ('new_match','opportunity') OR public.search_access_active(search_profile_id)) "
            "   AND (kind = 'listing_gone' OR EXISTS (SELECT 1 FROM listings l "
            "       WHERE l.id = notifications.listing_id AND l.status = 'active')) "
            " ORDER BY id", (user_id, channel))).fetchall()


async def top_matches(user_id: str, channel: str, since: datetime, limit: int) -> list[dict[str, Any]]:
    """The user's best new matches since `since` on profiles that use this
    channel, whatever their level (below notify_min_level they are only seen
    in the web and here, sección 7.1), skipping listings already alerted on
    the channel and the ones the user discarded. One row per listing."""
    async with connection() as cx:
        # Agencias (spec §2, point 4): never a hidden dealer's car, even between two sweeps.
        hidden = f" AND {dealers_repo.visible('l')} " if await dealers_repo.schema_ready(cx) else " "
        return await (await cx.execute(
            "SELECT * FROM ( "
            "  SELECT DISTINCT ON (m.listing_id) m.id AS match_id, m.listing_id, m.score, "
            "         m.level::text AS level, m.price_ref, m.red_flags, sp.name AS profile_name "
            "    FROM matches m "
            "    JOIN search_profiles sp ON sp.id = m.search_profile_id "
            "    JOIN listings l ON l.id = m.listing_id "
            "   WHERE sp.user_id = %(user)s AND public.search_access_active(sp.id) AND %(channel)s = ANY(sp.channels) "
            "     AND NOT m.is_backfill AND m.generated_at >= %(since)s AND l.status = 'active' "
            + hidden +
            "     AND NOT EXISTS (SELECT 1 FROM notifications n WHERE n.user_id = sp.user_id "
            "                        AND n.channel::text = %(channel)s AND n.listing_id = m.listing_id "
            "                        AND n.kind IN ('new_match', 'opportunity')) "
            "     AND NOT EXISTS (SELECT 1 FROM user_listing_interactions i WHERE i.user_id = sp.user_id "
            "                        AND i.listing_id = m.listing_id AND i.status = 'discarded') "
            "   ORDER BY m.listing_id, m.score DESC "
            ") t ORDER BY score DESC, listing_id LIMIT %(limit)s",
            {"user": user_id, "channel": channel, "since": since, "limit": limit})).fetchall()


async def insert_digest(user_id: str, channel: str, day: str, payload: dict[str, Any],
                        attach: list[int]) -> int | None:
    """The day's digest for (user, channel), queued, and the rows it carries
    attached to it. None if that day's digest already exists."""
    async with connection() as cx:
        row = await (await cx.execute(
            "INSERT INTO notifications (user_id, kind, channel, status, dedupe_key, payload) "
            "VALUES (%s, 'digest', %s, 'queued', %s, %s) "
            "ON CONFLICT (user_id, channel, dedupe_key) DO NOTHING RETURNING id",
            (user_id, channel, f"digest:{day}", Jsonb(payload)))).fetchone()
        if row is None:
            return None
        if attach:
            await cx.execute("UPDATE notifications SET digested_in = %s WHERE id = ANY(%s)",
                             (row["id"], attach))
        return row["id"]


# ---------------------------------------------------------------------------
# Telegram inline actions and click tracking
# ---------------------------------------------------------------------------

async def apply_telegram_action(notification_id: int, telegram_user_id: int,
                                action: str) -> dict[str, Any] | None:
    """⭐ Me interesa / ✖ Descartar from a Telegram alert. Only the owner of
    the notification can act on it. Sets the listing's status (never
    downgrading contacted / visit_scheduled / purchased), marks the alert
    opened and records the events. Returns the notification, or None."""
    status = {"interested": "interested", "discarded": "discarded"}[action]
    async with connection() as cx:
        n = await (await cx.execute(
            "SELECT n.id, n.user_id, n.listing_id, n.kind::text AS kind, n.channel::text AS channel "
            "  FROM notifications n JOIN profiles p ON p.id = n.user_id "
            " WHERE n.id = %s AND p.telegram_user_id = %s", (notification_id, telegram_user_id))).fetchone()
        if n is None or n["listing_id"] is None:
            return None
        await cx.execute(
            "INSERT INTO user_listing_interactions (user_id, listing_id, status) VALUES (%s, %s, %s) "
            "ON CONFLICT (user_id, listing_id) DO UPDATE SET status = excluded.status "
            " WHERE user_listing_interactions.status IN ('new', 'seen', 'interested', 'discarded')",
            (n["user_id"], n["listing_id"], status))
        await cx.execute("UPDATE notifications SET opened_at = coalesce(opened_at, now()) WHERE id = %s",
                         (notification_id,))
        props = {"listing_id": n["listing_id"], "status": status, "via": "telegram",
                 "notification_id": notification_id}
        await insert_event(cx, n["user_id"], "listing_status_changed", props)
        if status == "discarded":
            await insert_event(cx, n["user_id"], "listing_discarded", {**props, "reason": None})
    return n


async def track_click(notification_id: int, to: str, listing_id: int | None = None) -> dict[str, Any] | None:
    """public.track_notification_click: records the click, returns {listing_id, url}."""
    async with connection() as cx:
        return await (await cx.execute(
            "SELECT * FROM track_notification_click(%s, %s, %s)",
            (notification_id, to, listing_id))).fetchone()


async def peek_click(notification_id: int, listing_id: int | None = None) -> dict[str, Any] | None:
    """Where /r/<id> leads, without recording a click (HEAD, link previews)."""
    async with connection() as cx:
        return await (await cx.execute(
            "SELECT l.id AS listing_id, l.url FROM notifications n "
            "  JOIN listings l ON l.id = coalesce(%s, n.listing_id) "
            " WHERE n.id = %s AND (%s::bigint IS NULL OR %s = n.listing_id OR EXISTS ( "
            "   SELECT 1 FROM jsonb_array_elements(coalesce(n.payload->'items', '[]')) i "
            "    WHERE (i->>'listing_id')::bigint = %s))",
            (listing_id, notification_id, listing_id, listing_id, listing_id))).fetchone()
