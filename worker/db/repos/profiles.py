"""Search profiles as the pipeline reads them ("alerts").

The scheduler keeps working with the dicts the Telegram bot always used
("alerts"); this module maps them onto profiles/search_profiles. Alert ids are
search_profile ids. A legacy alert with several marcas/modelos becomes one
profile per (marca, modelo), as sección 4.3 asks. Since F4 searches are
created in the web; create_alert / update_alert remain for the SQLite
migration and the tests, and link_telegram() serves the bot's /start <code>.

Since F1 profiles no longer have a scrape cadence of their own: they are
grouped into crawl_targets (pipeline/crawl.py) and a new or edited profile is
bootstrapped against the listings already stored (pipeline/rematch.py).
"""
from __future__ import annotations

import time
from typing import Any

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

import config
from db.legacy_filters import split_vehicles, to_legacy, to_profile
from db.pool import connection
from db.repos.catalog import resolve_make_model


# PRO-01: whether the strict seller filter (filters.seller_types) applies,
# plan_feature('seller_filter'). It is asked only of the searches that have the
# key: plan_feature calls plan_limits_for, which counts the user's searches,
# and one call per row is the pattern of the 2026-10-30 outage (see
# LIVE_SEARCHES). Without the flag matching reads the stored type as a soft
# preference (intelligence/matching.py); a downgrade or a write by API is
# covered here, on every read.
SELLER_FILTER = ("CASE WHEN sp.filters ? 'seller_types' "
                 "THEN public.plan_feature(sp.user_id, 'seller_filter') ELSE false END AS seller_filter")

_SELECT = """
SELECT sp.id, sp.name, sp.filters, sp.preferences, sp.origin_lat, sp.origin_lon,
       sp.radius_km, sp.enabled, sp.created_at, sp.bootstrapped_at, sp.rematch_requested_at,
       sp.notify_min_level, p.telegram_user_id, p.telegram_chat_id,
       """ + SELLER_FILTER + """
  FROM search_profiles sp
  JOIN profiles p ON p.id = sp.user_id
"""

# A search without a model, only by body type (docs/CARROCERIA.md). One
# without a body type either matches nothing (intelligence/matching.py).
# The searches whose matches and targets count, computed once per query
# (`live`): search_access_active() (plan limits, access, profile count) per
# match or per target took the worker's queues and crawl_targets reads to tens
# of seconds on production, until Postgres stopped taking connections
# (2026-10-30).
LIVE_SEARCHES = ("WITH live AS MATERIALIZED ("
                 "  SELECT id FROM search_profiles WHERE public.search_access_active(id)) ")

_MODEL_LESS = ("(public.search_is_model_less({0}.filters) "
               " AND public.search_body_types({0}.filters) IS NOT NULL)")


def _epoch(ts) -> int | None:
    return int(ts.timestamp()) if ts else None


def _to_alert(r: dict) -> dict[str, Any]:
    return {
        "id": r["id"],
        "user_id": r["telegram_user_id"],
        "chat_id": r["telegram_chat_id"],
        "name": r["name"],
        "filters": to_legacy(r["filters"], r["preferences"], r["origin_lat"],
                             r["origin_lon"], r["radius_km"]),
        "active": 1 if r["enabled"] else 0,
        "created_at": _epoch(r["created_at"]),
        "bootstrapped": 1 if r["bootstrapped_at"] else 0,
        "rematch_requested": bool(r["rematch_requested_at"]),
        # The request as read: mark_bootstrapped clears only this one, not one
        # written while the rematch ran (a plan flip, a filter edit).
        "rematch_requested_at": r["rematch_requested_at"],
        "make": r["filters"].get("make"),
        "model": r["filters"].get("model"),
        # The search_profiles row as intelligence/ reads it (sección 4.3).
        "profile": {
            "id": r["id"],
            "filters": r["filters"],
            "preferences": r["preferences"],
            "origin_lat": r["origin_lat"],
            "origin_lon": r["origin_lon"],
            "radius_km": r["radius_km"],
            "notify_min_level": r["notify_min_level"],
            "seller_filter": bool(r.get("seller_filter")),
        },
    }


async def ensure_telegram_profile(cx: AsyncConnection, telegram_user_id: int, chat_id: int) -> str:
    row = await (await cx.execute(
        "SELECT ensure_telegram_profile(%s, %s) AS id", (telegram_user_id, chat_id),
    )).fetchone()
    return row["id"]


async def link_telegram(code: str, telegram_user_id: int, chat_id: int) -> str | None:
    """/start <code>: link this Telegram user to the web account with that
    telegram_link_code (public.link_telegram, which also folds a Telegram-only
    account from the old wizard into it). None for an unknown or used code."""
    async with connection() as cx:
        row = await (await cx.execute(
            "SELECT link_telegram(%s, %s, %s) AS id", (code, telegram_user_id, chat_id),
        )).fetchone()
    return str(row["id"]) if row and row["id"] else None


async def _canonical(cx: AsyncConnection, make: str | None,
                     model: str | None) -> tuple[str | None, str | None] | None:
    return await resolve_make_model(cx, make, model) if (make or model) else None


def _profile_name(name: str, vehicles: list[tuple], make: str | None, model: str | None) -> str:
    if len(vehicles) == 1:
        return name
    return f"{make or ''} {model or ''}".strip() or name


# preferences keys written from the wizard dict; any other key (e.g. the
# migration's sqlite_alert_id) survives an edit.
_WIZARD_PREFERENCES = {"seller_type", "legacy_opportunity", "legacy_extra"}


async def insert_profiles(cx: AsyncConnection, user_uuid: str, name: str, filters: dict, *,
                          catalog_only: bool = False, enabled: bool = True,
                          bootstrapped: bool = False,
                          extra_preferences: dict | None = None,
                          vehicles: list[tuple] | None = None) -> tuple[list[int], list[tuple]]:
    """Insert one search profile per (marca, modelo) of a wizard filter.

    Names are canonicalized through vehicle_catalog when they resolve. With
    `catalog_only`, combinations missing from the catalog are skipped and
    returned instead (the SQLite migration does this, sección 4.5).
    `vehicles` restricts which combinations are inserted (default: all).
    """
    all_vehicles = split_vehicles(filters)
    ids: list[int] = []
    skipped: list[tuple] = []
    for make, model in (all_vehicles if vehicles is None else vehicles):
        resolved = await _canonical(cx, make, model)
        if resolved:
            make, model = resolved
        elif catalog_only:
            skipped.append((make, model))
            continue
        values = to_profile(filters, make, model)
        values["preferences"].update(extra_preferences or {})
        profile_name = _profile_name(name, all_vehicles, make, model)
        row = await (await cx.execute(
            "INSERT INTO search_profiles (user_id, name, filters, preferences, origin_lat, "
            "  origin_lon, radius_km, enabled, bootstrapped_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, CASE WHEN %s THEN now() END) "
            "ON CONFLICT DO NOTHING RETURNING id",
            (user_uuid, profile_name, Jsonb(values["filters"]), Jsonb(values["preferences"]),
             values["origin_lat"], values["origin_lon"], values["radius_km"], enabled,
             bootstrapped),
        )).fetchone()
        if row is None:
            # An identical active search already exists (search_profiles_active_unique_idx): reuse it.
            row = await (await cx.execute(
                "SELECT id FROM search_profiles WHERE user_id = %s AND enabled "
                "  AND md5(filters::text) = md5(%s::jsonb::text) "
                "  AND origin_lat IS NOT DISTINCT FROM %s AND origin_lon IS NOT DISTINCT FROM %s "
                "  AND radius_km IS NOT DISTINCT FROM %s::real",
                (user_uuid, Jsonb(values["filters"]), values["origin_lat"], values["origin_lon"],
                 values["radius_km"]),
            )).fetchone()
        ids.append(row["id"])
    return ids, skipped


async def create_alert(user_id: int, chat_id: int, name: str, filters: dict) -> list[int]:
    """Create the alert for a Telegram user. Returns the new profile ids."""
    async with connection() as cx:
        user_uuid = await ensure_telegram_profile(cx, user_id, chat_id)
        ids, _ = await insert_profiles(cx, user_uuid, name, filters)
    return ids


async def update_alert(alert_id: int, name: str, filters: dict) -> list[int]:
    """Apply an edited wizard filter to an existing alert.

    Keeps its matches (the "already seen" history), bootstrapped_at and
    created_at; requests a rematch so listings the new filters now match are
    added silently as backfill (sección 5.7).
    The alert keeps the first (marca, modelo); extra ones added while editing
    become new alerts, which bootstrap silently. Returns their ids.
    """
    vehicles = split_vehicles(filters)
    async with connection() as cx:
        row = await (await cx.execute(
            "SELECT user_id, preferences FROM search_profiles WHERE id = %s", (alert_id,),
        )).fetchone()
        if not row:
            return []
        make, model = vehicles[0]
        resolved = await _canonical(cx, make, model)
        if resolved:
            make, model = resolved
        values = to_profile(filters, make, model)
        kept = {k: v for k, v in row["preferences"].items() if k not in _WIZARD_PREFERENCES}
        values["preferences"].update(kept)
        await cx.execute(
            "UPDATE search_profiles SET name = %s, filters = %s, preferences = %s, "
            "  origin_lat = %s, origin_lon = %s, radius_km = %s, rematch_requested_at = now() "
            "WHERE id = %s",
            (_profile_name(name, vehicles, make, model), Jsonb(values["filters"]),
             Jsonb(values["preferences"]), values["origin_lat"], values["origin_lon"],
             values["radius_km"], alert_id),
        )
        new_ids, _ = await insert_profiles(cx, row["user_id"], name, filters, vehicles=vehicles[1:])
    return new_ids


async def list_alerts(user_id: int | None = None, only_active: bool = False) -> list[dict]:
    """Alerts of a Telegram user, or of every Telegram-linked user when
    `user_id` is None (the scheduler can only notify through Telegram)."""
    where = ["p.telegram_chat_id IS NOT NULL"]
    params: list[Any] = []
    if user_id is not None:
        where.append("p.telegram_user_id = %s")
        params.append(user_id)
    if only_active:
        where.append("public.search_access_active(sp.id)")
    sql = _SELECT + " WHERE " + " AND ".join(where) + " ORDER BY sp.id DESC"
    async with connection() as cx:
        rows = await (await cx.execute(sql, params)).fetchall()
    return [_to_alert(r) for r in rows]


async def profiles_by_ids(ids: list[int]) -> list[dict]:
    """Profiles (alert dicts with their "profile" row) by id, enabled or not."""
    if not ids:
        return []
    async with connection() as cx:
        rows = await (await cx.execute(_SELECT + " WHERE sp.id = ANY(%s) ORDER BY sp.id",
                                       (list(ids),))).fetchall()
    return [_to_alert(r) for r in rows]


async def get_alert(alert_id: int) -> dict | None:
    async with connection() as cx:
        row = await (await cx.execute(_SELECT + " WHERE sp.id = %s", (alert_id,))).fetchone()
    return _to_alert(row) if row else None


async def set_alert_active(alert_id: int, active: bool) -> None:
    async with connection() as cx:
        await cx.execute("UPDATE search_profiles SET enabled = %s WHERE id = %s", (active, alert_id))


async def delete_alert(alert_id: int) -> None:
    # matches go with it (on delete cascade), like seen_listings did.
    async with connection() as cx:
        await cx.execute("DELETE FROM search_profiles WHERE id = %s", (alert_id,))


_ANY_REQUEST = object()


async def mark_bootstrapped(alert_id: int, requested_at: Any = _ANY_REQUEST) -> None:
    """The profile's backfill is done: later listings may notify.

    `requested_at`: the rematch_requested_at the backfill was read with
    (pending_rematch). The request is cleared only if it hasn't moved since:
    one written while the rematch ran (a plan flip by the payment webhook or
    an admin plan_limits edit, sync_seller_filter_access; a filter edit) was
    evaluated with what the rematch read before it, so it stays pending for
    the next run_pending(). Without it, any request is cleared."""
    async with connection() as cx:
        if requested_at is _ANY_REQUEST:
            await cx.execute(
                "UPDATE search_profiles SET bootstrapped_at = coalesce(bootstrapped_at, now()), "
                "  rematch_requested_at = NULL WHERE id = %s", (alert_id,))
            return
        await cx.execute(
            "UPDATE search_profiles SET bootstrapped_at = coalesce(bootstrapped_at, now()), "
            "  rematch_requested_at = CASE WHEN rematch_requested_at IS NOT DISTINCT FROM %s::timestamptz "
            "                              THEN NULL ELSE rematch_requested_at END "
            " WHERE id = %s", (requested_at, alert_id))


async def enabled_profiles(*, sweep: bool = True) -> list[dict[str, Any]]:
    """Every enabled profile, web or Telegram: what crawl targets are derived from.
    With `sweep` it first runs the sweep of ended plans (expire_commercial_access),
    which pauses the searches an end leaves without access; the scheduler asks
    for it at most every EXPIRY_SWEEP_SECONDS (pipeline/scheduler.py)."""
    async with connection() as cx:
        if sweep:
            await cx.execute("SELECT public.expire_commercial_access()")
        return await (await cx.execute(
            "SELECT id, filters, origin_lat, origin_lon FROM search_profiles "
            " WHERE public.search_access_active(id) ORDER BY id")).fetchall()


# The searches 2.5 counts as (search_profile_id, ended_at), read at most every
# COUNT_AFTER_EXPIRY_CACHE_SECONDS: count_after_expiry_searches() takes ~1.3 s
# and every batch asked it twice (2026-11-30). A plan ending or a payment shows
# up a minute late at most; the rows read with it (filters, profile) are always fresh.
_counted: tuple[float, list[tuple[int, Any]]] | None = None


def forget_counted() -> None:
    global _counted
    _counted = None


async def _counted_searches() -> list[tuple[int, Any]]:
    global _counted
    ttl = config.COUNT_AFTER_EXPIRY_CACHE_SECONDS
    if ttl > 0 and _counted is not None and time.monotonic() - _counted[0] < ttl:
        return _counted[1]
    async with connection() as cx:
        rows = await (await cx.execute(
            "SELECT search_profile_id, ended_at FROM public.count_after_expiry_searches()")).fetchall()
    result = [(r["search_profile_id"], r["ended_at"]) for r in rows]
    _counted = (time.monotonic(), result)
    return result


def _counted_params(counted: list[tuple[int, Any]]) -> tuple[list[int], list[Any]]:
    return [c[0] for c in counted], [c[1] for c in counted]


_COUNTED = "unnest(%s::bigint[], %s::timestamptz[]) AS c(search_profile_id, ended_at)"


async def counting_profiles() -> list[dict[str, Any]]:
    """The searches 2.5 counts after their access ended (public.count_after_expiry_searches,
    docs/MAILS_DE_PLAN.md): count-only crawl targets are derived from them.
    Call after enabled_profiles(), which pauses the searches an end leaves without access."""
    counted = await _counted_searches()
    if not counted:
        return []
    async with connection() as cx:
        return await (await cx.execute(
            "SELECT sp.id, sp.filters, sp.origin_lat, sp.origin_lon "
            "  FROM " + _COUNTED +
            "  JOIN search_profiles sp ON sp.id = c.search_profile_id ORDER BY sp.id",
            _counted_params(counted))).fetchall()


async def pending_rematch() -> list[dict]:
    """Enabled profiles never bootstrapped, or edited since (sección 5.7)."""
    async with connection() as cx:
        rows = await (await cx.execute(
            _SELECT + " WHERE public.search_access_active(sp.id) AND (sp.bootstrapped_at IS NULL "
                      "   OR sp.rematch_requested_at IS NOT NULL) ORDER BY sp.id")).fetchall()
    return [_to_alert(r) for r in rows]


async def alerts_for_target(source: str, make: str | None, model: str | None, *,
                            telegram_only: bool = True, inventory: bool = False,
                            body_type: str | None = None) -> list[dict]:
    """Enabled profiles a crawl target's batch is for: same make/model, and the
    source among the profile's sources (all of them when it has none). An
    inventory target reaches every model, still checking access and source.
    Every batch also reaches the searches without a model (docs/CARROCERIA.md):
    an SUV a model target, Facebook or deRuedas brought is still "any SUV"; a
    target by body type (`body_type`) reaches only those. By default only the
    Telegram-linked ones; matching (F2) takes every profile."""
    telegram = " AND p.telegram_chat_id IS NOT NULL" if telegram_only else ""
    async with connection() as cx:
        rows = await (await cx.execute(
            _SELECT + " WHERE public.search_access_active(sp.id)" + telegram +
                      "   AND (" + _MODEL_LESS.format("sp") + " OR (%(body_type)s::text IS NULL AND ("
                      "     %(inventory)s OR (lower(sp.filters->>'make') IS NOT DISTINCT FROM lower(%(make)s) "
                      "     AND lower(sp.filters->>'model') IS NOT DISTINCT FROM lower(%(model)s))))) "
                      "   AND (NOT sp.filters ? 'sources' OR sp.filters->'sources' ? %(source)s) "
                      " ORDER BY sp.id",
            {"inventory": inventory and make is None and model is None and body_type is None,
             "make": make, "model": model, "body_type": body_type, "source": source})).fetchall()
    return [_to_alert(r) for r in rows]


async def model_less_alerts() -> list[dict]:
    """Enabled searches without a model, only by body type, with access
    (docs/CARROCERIA.md): a listing whose body type a detail page filled in
    is matched against them (pipeline/rematch.py)."""
    async with connection() as cx:
        rows = await (await cx.execute(
            _SELECT + " WHERE public.search_access_active(sp.id) AND " + _MODEL_LESS.format("sp") +
                      " ORDER BY sp.id")).fetchall()
    return [_to_alert(r) for r in rows]


async def counting_alerts_for_target(source: str, make: str | None, model: str | None, *,
                                     inventory: bool = False, body_type: str | None = None) -> list[dict]:
    """Like alerts_for_target, for the searches 2.5 counts: each alert also
    carries `ended_at`, the access end it counts from. 2.5 counts models: a
    search without a model is never counted (count_after_expiry_searches
    leaves it out too) and a target by body type has nothing to count."""
    if body_type is not None:
        return []
    counted = await _counted_searches()
    if not counted:
        return []
    async with connection() as cx:
        rows = await (await cx.execute(
            "SELECT q.*, c.ended_at FROM (" + _SELECT + ") q "
            "  JOIN " + _COUNTED + " ON c.search_profile_id = q.id "
            " WHERE (%s OR (lower(q.filters->>'make') IS NOT DISTINCT FROM lower(%s) "
            "   AND lower(q.filters->>'model') IS NOT DISTINCT FROM lower(%s))) "
            "   AND (NOT q.filters ? 'sources' OR q.filters->'sources' ? %s) "
            "   AND NOT public.search_is_model_less(q.filters) "
            " ORDER BY q.id",
            (*_counted_params(counted), inventory and make is None and model is None,
             make, model, source))).fetchall()
    return [{**_to_alert(r), "ended_at": r["ended_at"]} for r in rows]
