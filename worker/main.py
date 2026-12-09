from __future__ import annotations
import asyncio
import logging
import signal
import socket

from telegram import Bot
from telegram.ext import Application

from config import (ADS_DRAIN_SECRET, ADS_OUTBOX_TICK_SECONDS, CRAWL_LOOP_RESTART_SECONDS, CRAWL_LOOP_RESTART_STAMP,
                    CRAWL_LOOP_RESTART_WINDOW_SECONDS, CRAWL_LOOP_STALE_SECONDS, DB_REPLY_DEADLINE_SECONDS,
                    DEALER_TICK_SECONDS, EMAIL_FROM, ENRICH_TICK_SECONDS, HEARTBEAT_SECONDS, LOG_FILE, LOG_KEEP_DAYS,
                    GUIDE_PRICES_REFRESH_TICK_SECONDS, LOW_RESULTS_TICK_SECONDS, NEAR_ZONE_TICK_SECONDS, UNMET_DEMAND_TICK_SECONDS,
                    NOTIFY_TICK_SECONDS, RESEND_API_KEY, TELEGRAM_ADMIN_CHAT_ID, TELEGRAM_ENABLED, TELEGRAM_TOKEN,
                    TRIAL_REMINDER_TICK_SECONDS, WATCHLIST_TICK_SECONDS, MATCHED_TICK_SECONDS, WEB_BASE_URL, ALERT_LINK_SECRET,
                    startup_warnings)
import db
from bot.handlers import register
from llm import build_provider
from notifications.channels.email import ResendEmailChannel
from notifications.channels.telegram import TelegramChannel
from notifications.digest import digest_loop
from notifications import decision_log
from notifications.links import Links
from notifications.ops import SourceAlerts
from notifications.service import Notifier
from notifications.lifecycle import run_lifecycle_emails
from notifications.product_feedback import run_product_feedback
from db.repos import targets as targets_repo
from db.repos.runs import dead_workers, fail_orphan_runs, fail_stranded_runs
from pipeline import heartbeat
from pipeline.ads_outbox import run_ads_outbox
from pipeline.dealers import run_dealers
from pipeline.enrich import enrich_pass
from pipeline.guide_prices import run_guide_prices
from pipeline.llm_jobs import llm_jobs_loop
from pipeline.low_results import run_low_results
from pipeline.near_zone import run_near_zone
from pipeline.price_lookup import price_lookup_loop, recheck as recheck_on_demand
from pipeline.unmet_demand import run_unmet_demand
from pipeline.fair_value import fair_value_loop
from pipeline.market_stats import market_stats_loop
from pipeline.rescore import nightly_loop
from pipeline.crawl_guard import CrawlGuard
from pipeline.scheduler import loop_age, loop_stale, run_loop
from pipeline.watchlist import refresh_matched, refresh_watchlist
from collectors._browser import shutdown as browser_shutdown
from collectors._loop import run_collector
from aio import run


def setup_logging() -> None:
    """stdout, plus LOG_FILE (UTF-8, rotated at midnight, LOG_KEEP_DAYS kept)."""
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if LOG_FILE:
        from logging.handlers import TimedRotatingFileHandler
        from pathlib import Path

        Path(LOG_FILE).parent.mkdir(parents=True, exist_ok=True)
        handlers.append(TimedRotatingFileHandler(LOG_FILE, when="midnight", backupCount=LOG_KEEP_DAYS,
                                                 encoding="utf-8"))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=handlers)


setup_logging()
# At INFO httpx logs every request URL, and Telegram's include the bot token.
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("main")


async def _every(name: str, seconds: int, job, stop: asyncio.Event) -> None:
    """Run `job(stop)` now and then every `seconds` until stopped; errors are logged."""
    while not stop.is_set():
        try:
            await job(stop)
        except Exception:
            log.exception("%s failed", name)
        try:
            await asyncio.wait_for(stop.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass


async def beat_while_crawling(started_at) -> None:
    """Beat only while the crawl loop comes round: a stuck loop then looks
    like a dead worker to the watchdog, which alerts (incident 2026-10-21:
    the crawl stood still for an hour while the heartbeat kept beating)."""
    if loop_stale(CRAWL_LOOP_STALE_SECONDS):
        log.error("crawl loop hasn't come round in %d s: heartbeat withheld", CRAWL_LOOP_STALE_SECONDS)
        return
    await heartbeat.beat(started_at)


# How often the crawl runs this worker left open while alive are closed
# (runs.fail_stranded_runs: a connection cut mid-run, db/pool.py).
STRANDED_RUNS_SECONDS = 600


async def close_stranded_runs() -> None:
    if n := await fail_stranded_runs():
        log.warning("%d crawl runs left open by a lost database connection marked failed", n)


# Checked apart from the heartbeat, which writes to the database and could
# hang on the same silent connection as the tick.
CRAWL_GUARD_SECONDS = 60


def build_crawl_guard() -> CrawlGuard:
    return CrawlGuard(CRAWL_LOOP_RESTART_SECONDS, CRAWL_LOOP_RESTART_WINDOW_SECONDS, CRAWL_LOOP_RESTART_STAMP,
                      loop_age)


async def guard_crawl(guard: CrawlGuard) -> None:
    guard.check()


def build_notifier(bot, links: Links) -> Notifier:
    """The channels this worker can deliver on (sección 7.2)."""
    channels = {}
    if bot is not None:
        channels["telegram"] = TelegramChannel(bot, links)
    if RESEND_API_KEY and EMAIL_FROM:
        channels["email"] = ResendEmailChannel(RESEND_API_KEY, EMAIL_FROM, links)
    return Notifier(channels)


def notifying(job, notifier: Notifier):
    """A refresh pass whose price_drop / listing_gone events go to the engine."""
    async def run(stop: asyncio.Event) -> None:
        result = await job(stop)
        await notifier.on_listing_events(result.events)
        await notifier.deliver()
    return run


async def _send_only_bot() -> Bot | None:
    """The admin's operational alerts (notifications/ops.py) when the user bot
    is off (TELEGRAM_ENABLED=false, users get email): the same token, sending
    only, never polling. 2026-11-07: with the bot off, the "Facebook session
    expired" alert never went out and Facebook was down 6 h unnoticed."""
    if not (TELEGRAM_TOKEN and TELEGRAM_ADMIN_CHAT_ID):
        return None
    bot = Bot(TELEGRAM_TOKEN)
    try:
        await bot.initialize()
    except Exception:
        log.exception("admin alerts: could not reach Telegram; they stay off until the next restart")
        return None
    log.info("admin alerts by Telegram (send only)")
    return bot


async def amain() -> None:
    if TELEGRAM_ENABLED and not TELEGRAM_TOKEN:
        raise SystemExit("TELEGRAM_TOKEN no está seteado en .env")

    await db.open_pool(reply_deadline=DB_REPLY_DEADLINE_SECONDS)
    log.info("database reply deadline: %s", f"{DB_REPLY_DEADLINE_SECONDS:g} s" if DB_REPLY_DEADLINE_SECONDS else "off")

    links = Links(WEB_BASE_URL, ALERT_LINK_SECRET)
    app = Application.builder().token(TELEGRAM_TOKEN).build() if TELEGRAM_ENABLED else None
    if app is not None:
        register(app, links)
    notifier = build_notifier(app.bot if app else None, links)
    for warning in startup_warnings():
        log.warning(warning)

    ops_bot = None
    if app is not None:
        await app.initialize()
        await app.start()
        await app.updater.start_polling(drop_pending_updates=True)
        ops_bot = app.bot
        log.info("bot iniciado")
    else:
        log.info("worker iniciado: alertas por email")
        ops_bot = await _send_only_bot()
    source_alerts = SourceAlerts(ops_bot, TELEGRAM_ADMIN_CHAT_ID, WEB_BASE_URL) if ops_bot else None

    stop = asyncio.Event()

    def _stop(*_):
        log.info("apagando…")
        stop.set()

    try:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, _stop)
            except NotImplementedError:
                # Windows: signals don't bind to event loop, fallback below
                signal.signal(sig, lambda *_: _stop())
    except Exception:
        pass

    started_at = heartbeat.started_now()
    try:
        orphans = await fail_orphan_runs(started_at)
        host = socket.gethostname()
        freed = await targets_repo.release_claims(dead_workers(await targets_repo.claim_holders(host), host))
        if orphans or freed:
            log.warning("previous worker on this host: %d runs left running marked failed, %d targets freed",
                        orphans, freed)
    except Exception:
        log.exception("could not clean up after the previous worker")
    provider = build_provider()
    crawl_guard = build_crawl_guard()
    tasks = [
        asyncio.create_task(_every("crawl_guard", CRAWL_GUARD_SECONDS,
                                   lambda _stop: guard_crawl(crawl_guard), stop)),
        asyncio.create_task(_every("heartbeat", HEARTBEAT_SECONDS,
                                   lambda _stop: beat_while_crawling(started_at), stop)),
        asyncio.create_task(run_loop(notifier, stop, source_alerts.on_health if source_alerts else None)),
        asyncio.create_task(_every("stranded_runs", STRANDED_RUNS_SECONDS,
                                   lambda _stop: close_stranded_runs(), stop)),
        asyncio.create_task(_every("enrichment", ENRICH_TICK_SECONDS,
                                   notifying(enrich_pass, notifier), stop)),
        asyncio.create_task(_every("watchlist", WATCHLIST_TICK_SECONDS,
                                   notifying(refresh_watchlist, notifier), stop)),
        asyncio.create_task(_every("watchlist_matched", MATCHED_TICK_SECONDS,
                                   notifying(refresh_matched, notifier), stop)),
        # «¿Está bien de precio?» fase 2: pasted links (a no-op while app_config.price_lookup is off)
        # and the hourly re-read of the ads read that way.
        asyncio.create_task(price_lookup_loop(notifier, stop)),
        asyncio.create_task(_every("on_demand_recheck", WATCHLIST_TICK_SECONDS,
                                   notifying(recheck_on_demand, notifier), stop)),
        asyncio.create_task(_every("notifications", NOTIFY_TICK_SECONDS,
                                   lambda _stop: notifier.deliver(), stop)),
        # f3 shadow (spec §4.4): the 'sweeper' rows of the decision log; nothing with score_model_f3 off.
        asyncio.create_task(_every("decision_sweeper", decision_log.SWEEP_TICK_SECONDS,
                                   lambda _stop: decision_log.sweep(), stop)),
        asyncio.create_task(_every("product_feedback", NOTIFY_TICK_SECONDS,
                                   lambda _stop: run_product_feedback(notifier.channels.get("email"),links),stop)),
        asyncio.create_task(digest_loop(notifier, stop)),
        asyncio.create_task(_every("plan_emails", TRIAL_REMINDER_TICK_SECONDS,
                                   lambda _stop: run_lifecycle_emails(notifier.channels.get("email"), links),
                                   stop)),
        asyncio.create_task(nightly_loop(stop)),
        asyncio.create_task(market_stats_loop(stop)),
        asyncio.create_task(fair_value_loop(stop)),
        asyncio.create_task(llm_jobs_loop(provider, stop)),
        asyncio.create_task(_every("low_results", LOW_RESULTS_TICK_SECONDS,
                                   lambda _stop: run_low_results(provider, notifier.channels, links), stop)),
        asyncio.create_task(_every("near_zone", NEAR_ZONE_TICK_SECONDS,
                                   lambda _stop: run_near_zone(notifier.channels.get("email"), links), stop)),
        asyncio.create_task(_every("unmet_demand", UNMET_DEMAND_TICK_SECONDS,
                                   lambda _stop: run_unmet_demand(), stop)),
        asyncio.create_task(_every("guide_prices", GUIDE_PRICES_REFRESH_TICK_SECONDS,
                                   lambda _stop: run_guide_prices(ops_bot), stop)),
        # Server events to Meta/X/GA4: asks the web to send them, only while rows are due.
        asyncio.create_task(_every("ads_outbox", ADS_OUTBOX_TICK_SECONDS,
                                   lambda _stop: run_ads_outbox(WEB_BASE_URL, ADS_DRAIN_SECRET), stop)),
        # Agencias: only the sweep (a no-op without dealer rows) while dealer_program.enabled is false.
        asyncio.create_task(_every("dealers", DEALER_TICK_SECONDS,
                                   lambda _stop: run_dealers(notifier, links), stop)),
    ]

    try:
        await stop.wait()
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass
        if app is not None:
            await app.updater.stop()
            await app.stop()
            await app.shutdown()
        elif ops_bot is not None:
            await ops_bot.shutdown()
        await run_collector(browser_shutdown())
        await db.close_pool()
        log.info("bye")


if __name__ == "__main__":
    run(amain())
