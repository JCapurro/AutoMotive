"""Guías: once a day, every published guide's «precios publicados» made current.

The web computes that table when it regenerates the page (ISR, an hour) and
serves a copy older than that to the next visitor while it regenerates: a guide
nobody visits keeps yesterday's (or last week's) prices. So, once a day after
GUIDE_PRICES_REFRESH_HOUR (Argentina):

    every published guide asked for, one at a time with a pause (the request is
    what makes the web regenerate it, one price query each)
      → those whose table isn't dated today asked for again, after a wait
      → those without a table checked against guide_price_table(): no data is
        fine, data the page doesn't show is a problem (the web hides the block
        on any error)
      → one guide_price_refresh_runs row; problems also go to pipeline_errors
        and one Telegram message to the admin

Only reads the public pages: no guide text and no setting is written. Nothing
runs with app_config.guide_prices off or without an https WEB_BASE_URL.
"""
from __future__ import annotations

import asyncio
import logging
import re
import traceback
from datetime import date, datetime, timezone
from html import escape
from typing import Any, Awaitable, Callable

import httpx

import config
from db.repos import guide_prices as repo
from db.repos.config import get_config
from db.repos.runs import log_error
from intelligence.unmet_demand import slot
from notifications.service import AR

log = logging.getLogger("guide_prices")

# The block's own <time>, not the guide's «actualizada el» above it.
_BLOCK_DATE = re.compile(r'id="guide-prices".*?<time dateTime="(\d{4}-\d{2}-\d{2})"', re.DOTALL | re.IGNORECASE)
_USER_AGENT = "eseauto-worker/guide-prices"
_ALERT_LINES = 10

# (url) → the page's HTML; raises on anything but a 200.
Fetch = Callable[[str], Awaitable[str]]


def block_date(html: str) -> date | None:
    """The date the price block of a guide page is of; None without the block."""
    found = _BLOCK_DATE.search(html)
    return date.fromisoformat(found.group(1)) if found else None


def due(hour: str, last: datetime | None, now: datetime) -> bool:
    """Today's slot has passed (Argentine time) and the last run was before it."""
    at_time = slot(hour)
    if at_time is None:
        return False
    local = now.astimezone(AR)
    at = local.replace(hour=at_time.hour, minute=at_time.minute, second=0, microsecond=0)
    return local >= at and (last is None or last < at)


async def refresh(guides: list[dict[str, Any]], base: str, fetch: Fetch, today: date, *,
                  pause: float, wait: float, retries: int = 2) -> dict[str, Any]:
    """Ask for every guide until its table is dated today (or later)."""
    pending = list(guides)
    seen: dict[str, tuple[date | None, str | None]] = {}      # path → (block date, fetch error)
    fresh = 0
    for attempt in range(retries + 1):
        if not pending:
            break
        if attempt:
            await asyncio.sleep(wait)
        stale = []
        for i, guide in enumerate(pending):
            if i:
                await asyncio.sleep(pause)
            path = f"/guias/{guide['slug_make']}/{guide['slug_model']}"
            try:
                found, error = block_date(await fetch(base + path)), None
            except Exception as exc:
                found, error = None, f"{type(exc).__name__}: {exc}"[:200]
            if found is not None and found >= today:
                fresh += 1
                continue
            seen[path] = (found, error)
            stale.append(guide)
        pending = stale

    without_data = 0
    problems: list[dict[str, str]] = []
    for guide in pending:
        path = f"/guias/{guide['slug_make']}/{guide['slug_model']}"
        found, error = seen[path]
        if error:
            problems.append({"page": path, "problem": f"no se pudo abrir ({error})"})
        elif found is not None:
            problems.append({"page": path, "problem": f"los precios siguen con fecha {found.isoformat()}"})
        elif await repo.has_table(guide["make"], guide["model"], guide["year_from"], guide["year_to"]):
            problems.append({"page": path, "problem": "hay datos pero la página no muestra los precios"})
        else:
            without_data += 1
    return {"pages": len(guides), "with_block": fresh, "without_data": without_data, "problems": problems}


def alert_text(problems: list[dict[str, str]], pages: int, error: str | None = None) -> str:
    if error:
        return ("⚠️ <b>Precios de las guías</b>: la actualización diaria falló.\n"
                f"<code>{escape(error.strip().splitlines()[-1][:300])}</code>")
    lines = [f"⚠️ <b>Precios de las guías</b>: {len(problems)} de {pages} sin actualizar."]
    lines += [f"{escape(p['page'])}: {escape(p['problem'])}" for p in problems[:_ALERT_LINES]]
    if len(problems) > _ALERT_LINES:
        lines.append(f"y {len(problems) - _ALERT_LINES} más.")
    return "\n".join(lines)


async def _tell(bot: Any, text: str) -> None:
    if bot is None or not config.TELEGRAM_ADMIN_CHAT_ID:
        return
    try:
        await bot.send_message(chat_id=config.TELEGRAM_ADMIN_CHAT_ID, text=text, parse_mode="HTML",
                               disable_web_page_preview=True)
    except Exception:
        log.exception("could not alert the admin about the guide prices")


# The slot already told about when not even the run could be recorded: one message, not one per tick.
_unrecorded: date | None = None


async def run_guide_prices(bot: Any = None, *, now: datetime | None = None, force: bool = False,
                           fetch: Fetch | None = None, base: str | None = None,
                           pause: float | None = None, wait: float | None = None) -> dict[str, Any] | None:
    """One tick. None when off or not due. `force` (tools, tests) ignores the hour."""
    global _unrecorded
    base = (config.WEB_BASE_URL if base is None else base).rstrip("/")
    if not base.startswith("https://") or not config.GUIDE_PRICES_REFRESH_HOUR:
        return None
    switch = await get_config("guide_prices", {})
    if not (isinstance(switch, dict) and switch.get("enabled") is True):
        return None
    now = now or datetime.now(timezone.utc)
    if not force and not due(config.GUIDE_PRICES_REFRESH_HOUR, await repo.last_finished_at(), now):
        return None
    started, today = datetime.now(timezone.utc), now.astimezone(AR).date()
    try:
        guides = await repo.published_models()
        async with httpx.AsyncClient(timeout=60, follow_redirects=True,
                                     headers={"User-Agent": _USER_AGENT}) as client:
            async def get(url: str) -> str:
                response = await client.get(url)
                response.raise_for_status()
                return response.text

            result = await refresh(
                guides, base, fetch or get, today,
                pause=config.GUIDE_PRICES_REFRESH_PAUSE_SECONDS if pause is None else pause,
                wait=config.GUIDE_PRICES_REFRESH_WAIT_SECONDS if wait is None else wait)
        status = "failed" if result["problems"] else "ok"
        await repo.save_run(started_at=started, status=status, **result)
    except Exception:
        error = traceback.format_exc()
        log.exception("guide prices refresh failed")
        await log_error("guide_prices", today.isoformat(), error)
        try:
            await repo.save_run(started_at=started, status="failed", error=error[-4000:])
        except Exception:
            log.exception("could not record the failed guide prices run")
            if _unrecorded == today:
                return None
            _unrecorded = today
        await _tell(bot, alert_text([], 0, error))
        return {"status": "failed", "error": error}
    if result["problems"]:
        await log_error("guide_prices", today.isoformat(),
                        "\n".join(f"{p['page']}: {p['problem']}" for p in result["problems"]))
        await _tell(bot, alert_text(result["problems"], result["pages"]))
    log.info("guide_prices: %s, %d guías, %d con precios de hoy, %d sin datos, %d con problemas", status,
             result["pages"], result["with_block"], result["without_data"], len(result["problems"]))
    return {"status": status, **result}
