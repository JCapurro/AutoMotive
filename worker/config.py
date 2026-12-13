import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# Runtime files (.env, Playwright sessions) live at the repo root, as before
# the move to worker/.
ROOT = Path(__file__).resolve().parent.parent

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "").strip()
TELEGRAM_ENABLED = os.getenv("TELEGRAM_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}
# Operational alerts (sección 10): a collector that keeps failing, and its
# recovery. Empty: no alerts (the admin still sees it in /admin/sources).
TELEGRAM_ADMIN_CHAT_ID = os.getenv("TELEGRAM_ADMIN_CHAT_ID", "").strip()
ALLOWED_USER_IDS = {
    int(x) for x in os.getenv("ALLOWED_USER_IDS", "").split(",") if x.strip().isdigit()
}

# How often the crawl loop wakes up to sync targets, bootstrap new searches and
# start the idle sources' lanes on their due targets; it never waits for a
# crawl, so this is how long a new search waits for its first one. Each
# target's own cadence is sources.crawl_interval_seconds (sección 5.1).
TICK_INTERVAL_SECONDS = int(os.getenv("TICK_INTERVAL_SECONDS", "15"))
# The sweep of ended plans (public.expire_commercial_access: pause the searches
# left without access, skip their queued notices) runs at most this often, not
# on every tick: ~0.7 s and most disk reads of the tick on 2026-11-30.
EXPIRY_SWEEP_SECONDS = max(0, int(os.getenv("EXPIRY_SWEEP_SECONDS", "60")))
# The searches 2.5 counts (public.count_after_expiry_searches, ~1.3 s) are
# read once per this many seconds and kept in memory; every batch asked them
# twice (231k calls by 2026-11-30).
COUNT_AFTER_EXPIRY_CACHE_SECONDS = max(0, int(os.getenv("COUNT_AFTER_EXPIRY_CACHE_SECONDS", "60")))
# One collector search may take this long before it is cancelled and the
# target fails (Facebook reading dates one by one has taken 33 minutes).
COLLECTOR_TIMEOUT_SECONDS = max(60, int(os.getenv("COLLECTOR_TIMEOUT_SECONDS", "2400")))
# ... and one detail page (enrichment, watchlist).
DETAIL_TIMEOUT_SECONDS = max(30, int(os.getenv("DETAIL_TIMEOUT_SECONDS", "180")))
# A source that answers with a login wall or an expired session is left alone
# this long before trying again (pipeline/breaker.py).
SOURCE_BLOCKED_PAUSE_SECONDS = max(60, int(os.getenv("SOURCE_BLOCKED_PAUSE_SECONDS", "1800")))
# ... and a source showing empty results it doesn't confirm (FeedUnconfirmed),
# after this many targets in a row with no good run between them.
SOURCE_SUSPECT_STREAK = max(1, int(os.getenv("SOURCE_SUSPECT_STREAK", "3")))
# The heartbeat stops when the crawl loop hasn't finished a tick for this long,
# so the watchdog's stale-heartbeat alert also covers a stuck loop.
CRAWL_LOOP_STALE_SECONDS = max(120, int(os.getenv("CRAWL_LOOP_STALE_SECONDS", "900")))
# Past this the worker exits on its own (non-zero) so systemd starts it again:
# a tick waiting on a database reply that never comes doesn't come back, and
# cancelling it doesn't free it (incident 2026-12-03, 77 min without crawl).
# 0 = off; any other value is at least 300 (pipeline/crawl_guard.py).
_restart = int(os.getenv("CRAWL_LOOP_RESTART_SECONDS", "1200"))
CRAWL_LOOP_RESTART_SECONDS = 0 if _restart <= 0 else max(300, _restart)
# At most one such restart in this window; past it a stuck loop is only logged
# (the heartbeat stays withheld, so the watchdog keeps alerting).
CRAWL_LOOP_RESTART_WINDOW_SECONDS = max(0, int(os.getenv("CRAWL_LOOP_RESTART_WINDOW_SECONDS", "3600")))
# Pause between two targets of the same source (randomized in [x/2, x]).
CRAWL_JITTER_SECONDS = float(os.getenv("CRAWL_JITTER_SECONDS", "8"))
# Caps mark the scan incomplete rather than silently finishing a bootstrap.
RECENT_ML_MAX_PAGES = max(1, int(os.getenv("RECENT_ML_MAX_PAGES", "100")))
RECENT_FB_MAX_SCROLLS = max(1, int(os.getenv("RECENT_FB_MAX_SCROLLS", "200")))
RECENT_ML_DETAIL_SECONDS = max(0, float(os.getenv("RECENT_ML_DETAIL_SECONDS", "8")))
# Mercado Libre ads read for their date in one scan; past it the scan is incomplete and resumes later.
RECENT_ML_MAX_DATE_FETCHES = max(1, int(os.getenv("RECENT_ML_MAX_DATE_FETCHES", "200")))
RECENT_FB_DETAIL_SECONDS = max(0, float(os.getenv("RECENT_FB_DETAIL_SECONDS", "30")))
# Facebook item pages read for their date in one scan (30 s apart, so ~7 min:
# what a restart can throw away and what a due target waits behind at most);
# past it the scan is incomplete and the retry, 180 s later
# (pipeline/crawl.py retry_seconds), resumes from the dates already read.
RECENT_FB_MAX_DATE_FETCHES = max(1, int(os.getenv("RECENT_FB_MAX_DATE_FETCHES", "12")))
# Facebook's date memory also keeps the item pages that loaded without a date
# ("id@epoch#n", collectors/_recency.py): off until unknown_dates is measured.
FB_DATE_MEMORY_UNKNOWN = os.getenv("FB_DATE_MEMORY_UNKNOWN", "0").strip().lower() in {"1", "true", "yes", "on"}
# The years a target reads past its searches' year bounds (crawl_targets.query.year_band),
# so that comparables(), year ± comparables.year_tol, sees both sides of an
# edge year (pipeline/crawl.py). 0 turns it off; 1 at most, for the cost. Not
# read from app_config.comparables.year_tol: a scoring edit must not
# multiply what is crawled.
REFERENCE_YEAR_BAND = min(1, max(0, int(os.getenv("REFERENCE_YEAR_BAND", "1"))))
# A Facebook card is dated from the search page's own data (its listing's
# creation_time) before opening its item page; 0 reads every page as before.
FB_FEED_DATES = os.getenv("FB_FEED_DATES", "1").strip().lower() in {"1", "true", "yes", "on"}
# Each Facebook search writes the cookies Facebook refreshed back to
# FB_STORAGE_STATE (collectors/facebook.py _keep_session); 0 keeps the login's
# snapshot frozen, as before 2026-11-07.
FB_KEEP_SESSION = os.getenv("FB_KEEP_SESSION", "1").strip().lower() in {"1", "true", "yes", "on"}
# A Facebook search the account is refused, with an error or with an empty
# feed that doesn't say «no results» (collectors/facebook.py SearchRestricted),
# is read again logged out; 0 reloads it with the account and fails as before.
FB_NO_SESSION_FALLBACK = os.getenv("FB_NO_SESSION_FALLBACK", "1").strip().lower() in {"1", "true", "yes", "on"}
# Enrichment of matched listings (sección 5.5) and the watchlist refresher
# (sección 5.6) wake up this often; each listing is checked at most daily.
ENRICH_TICK_SECONDS = int(os.getenv("ENRICH_TICK_SECONDS", "300"))
WATCHLIST_TICK_SECONDS = int(os.getenv("WATCHLIST_TICK_SECONDS", "3600"))
# The matched listings the crawl stopped seeing (pipeline/watchlist.refresh_matched,
# docs/PLAN_DELISTADOS.md): their own tick, apart from the saved ones'.
MATCHED_TICK_SECONDS = int(os.getenv("MATCHED_TICK_SECONDS", "900"))
# Recommended listings whose `published_at` is older than this are dropped.
# When the source doesn't expose a date, only the seen set (matches) + bootstrap apply.
RECOMMENDED_MAX_AGE_DAYS = int(os.getenv("RECOMMENDED_MAX_AGE_DAYS", "15"))


def _switch(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() not in {"0", "false", "no", "off", ""}


# Which new listings of a source without publication dates are old stock, not
# news (pipeline/news.py), one switch per rule to roll it back from the .env:
# a read that brings half the stock again, a car back under another ID, an
# empty first run that doesn't finish the bootstrap (pipeline/crawl.py), and
# a car outside the year/km a target read before (crawl_targets.query._read).
NEWS_GUARD_STEP = _switch("NEWS_GUARD_STEP", "1")
NEWS_GUARD_REAPPEARANCE = _switch("NEWS_GUARD_REAPPEARANCE", "1")
NEWS_GUARD_EMPTY_FIRST = _switch("NEWS_GUARD_EMPTY_FIRST", "1")
NEWS_GUARD_ENVELOPE = _switch("NEWS_GUARD_ENVELOPE", "1")
# ... and the years only REFERENCE_YEAR_BAND reads: stock for comparables(), never news.
NEWS_GUARD_BAND = _switch("NEWS_GUARD_BAND", "1")
# A target of such a source back after a day inactive starts its bootstrap
# over (targets.sync_targets): what it finds was listed while nobody read it.
NEWS_GUARD_REACTIVATION = _switch("NEWS_GUARD_REACTIVATION", "1")
# An incomplete run of such a source, past its first, retries after the
# source's interval instead of 15 minutes (crawl.retry_seconds).
NEWS_PARTIAL_RETRY = _switch("NEWS_PARTIAL_RETRY", "1")
# A reappearance also gets probable_repost_of (the copy right before it),
# which takes it out of comparables() while that copy counts: on only once
# comparables count the live copy (E3).
NEWS_LINK_REPOST = _switch("NEWS_LINK_REPOST", "0")

# Comparables fase 2: a Mercado Libre target reads its whole stock this often
# (crawl.full_read), so a sold car stops counting as a comparable
# (crawl_targets.last_full_read_at). One such read per source this far apart
# at most: the first ones after a deploy don't all land together.
FULL_READ = _switch("FULL_READ", "1")
FULL_READ_HOURS = max(1.0, float(os.getenv("FULL_READ_HOURS", "48")))
FULL_READ_SPACING_SECONDS = max(0, int(os.getenv("FULL_READ_SPACING_SECONDS", "1800")))
# Primera lectura completa (docs/PLAN_PRIMERA_LECTURA_COMPLETA.md): a target
# by model also stores the stock it reads whole (crawl.stock_reads), as old
# stock (seen on the web, never notified): on its first run, when a search
# widens it, and on Mercado Libre's FULL_READ_HOURS cycle. STOCK_READ_TARGETS:
# how many targets per source do it, the most searched first; 0 = all of them.
STOCK_READ = _switch("STOCK_READ", "0")
STOCK_READ_TARGETS = max(0, int(os.getenv("STOCK_READ_TARGETS", "10")))

# Web Bot Auth (web_bot_auth.py): deRuedas is read as EseAutoBot, each request
# signed with WEB_BOT_AUTH_PRIVATE_KEY, so Cloudflare can tell the Verified Bot
# from the VPS's hosting IP. Off (the default): the same headers as always.
DERUEDAS_WEB_BOT_AUTH = _switch("DERUEDAS_WEB_BOT_AUTH", "0")
# The same for the other sources behind Cloudflare, ready in case one starts
# blocking us (collectors/_bot.py). The rest always keep their user agent.
ROSARIOGARAGE_WEB_BOT_AUTH = _switch("ROSARIOGARAGE_WEB_BOT_AUTH", "0")
CARONE_WEB_BOT_AUTH = _switch("CARONE_WEB_BOT_AUTH", "0")
MARDELUSADOS_WEB_BOT_AUTH = _switch("MARDELUSADOS_WEB_BOT_AUTH", "0")

# Geocoding is used to turn listing location text into coordinates and then
# enforce a user-origin radius in kilometers.
GEOCODING_ENABLED = os.getenv("GEOCODING_ENABLED", "1").strip().lower() not in {
    "0", "false", "no", "off"
}
GEOCODING_USER_AGENT = os.getenv(
    "GEOCODING_USER_AGENT",
    "AutoMotiveAlerts/1.0 (local bot)",
).strip()

# Supabase Postgres. Direct connection or the session pooler; with the
# transaction pooler (port 6543) prepared statements are disabled.
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
DB_POOL_MAX_SIZE = int(os.getenv("DB_POOL_MAX_SIZE", "5"))
# The worker service's connections give up on a database reply after this
# many seconds without receiving anything (db/pool.py, DeadlineConnection;
# 2026-12-03 a lost reply held the crawl loop 77 minutes). Production's
# statement_timeout is 120 s, so no statement of the worker is silent that
# long; never under 150 s. 0 turns it off. The tools (tools/*) don't use it.
_reply_deadline = float(os.getenv("DB_REPLY_DEADLINE_SECONDS", "300"))
DB_REPLY_DEADLINE_SECONDS = 0.0 if _reply_deadline <= 0 else max(150.0, _reply_deadline)

FB_STORAGE_STATE = str(ROOT / os.getenv("FB_STORAGE_STATE", "fb_state.json"))
_instagram_state = os.getenv("INSTAGRAM_STORAGE_STATE", "").strip()
INSTAGRAM_STORAGE_STATE = str(ROOT / _instagram_state) if _instagram_state else None
INSTAGRAM_MAX_POSTS = max(1, min(60, int(os.getenv("INSTAGRAM_MAX_POSTS", "24"))))

# Sources offered by the Telegram wizard (the enabled ones live in the sources table).
SOURCES = ["mercadolibre", "facebook", "v6", "kavak", "autocosmos",
           "mardelusados", "rosariogarage", "usadossantafe", "onlycarsusados", "sc_clasificados",
           "autocity", "carone", "gruporandazzo", "deruedas"]

# Notifications (sección 7). The email channel is on when both are set.
RESEND_API_KEY = os.getenv("RESEND_API_KEY", "").strip()
EMAIL_FROM = os.getenv("EMAIL_FROM", "").strip()
# The web (web/, Next.js): base of the tracked links /r/<notification_id>
# (sección 7.3), which the web serves, and of the links the bot sends. Empty:
# alert links go straight to the listing, untracked.
WEB_BASE_URL = os.getenv("WEB_BASE_URL", "").strip().rstrip("/")
# Signs scoped email feedback links (/f/<id>), without granting account access.
# The same value as the web's ALERT_LINK_SECRET, at least 32 characters.
ALERT_LINK_SECRET = os.getenv("ALERT_LINK_SECRET", "").strip()
# The queue of immediate notifications is drained after every crawl batch and
# also this often (retries, rows queued by other loops).
NOTIFY_TICK_SECONDS = int(os.getenv("NOTIFY_TICK_SECONDS", "60"))
# The free-trial reminder (docs/RECORDATORIO_PRUEBA.md) looks for trials that
# ended this often; app_config.trial_reminder sets hours, delay and daily cap.
TRIAL_REMINDER_TICK_SECONDS = int(os.getenv("TRIAL_REMINDER_TICK_SECONDS", "900"))
# Bot de pocos resultados (pipeline/low_results.py); app_config.low_results rules the rest.
LOW_RESULTS_TICK_SECONDS = int(os.getenv("LOW_RESULTS_TICK_SECONDS", "3600"))
# Aviso de auto cerca de la zona (pipeline/near_zone.py); app_config.near_zone rules the rest.
NEAR_ZONE_TICK_SECONDS = int(os.getenv("NEAR_ZONE_TICK_SECONDS", "900"))
# Demanda insatisfecha (pipeline/unmet_demand.py): looks every tick, works once a day; app_config.unmet_demand rules the rest.
UNMET_DEMAND_TICK_SECONDS = int(os.getenv("UNMET_DEMAND_TICK_SECONDS", "900"))
# Precios de las guías (pipeline/guide_prices.py): once a day after this hour (Argentina; empty = off).
GUIDE_PRICES_REFRESH_HOUR = os.getenv("GUIDE_PRICES_REFRESH_HOUR", "07:00").strip()
GUIDE_PRICES_REFRESH_TICK_SECONDS = int(os.getenv("GUIDE_PRICES_REFRESH_TICK_SECONDS", "900"))
# Between one guide and the next, and before asking again for the ones not yet current.
GUIDE_PRICES_REFRESH_PAUSE_SECONDS = float(os.getenv("GUIDE_PRICES_REFRESH_PAUSE_SECONDS", "5"))
GUIDE_PRICES_REFRESH_WAIT_SECONDS = float(os.getenv("GUIDE_PRICES_REFRESH_WAIT_SECONDS", "30"))
# The color pass (pipeline/color_vision.py): new matches without a color, within app_config.color_vision.
COLOR_VISION_TICK_SECONDS = int(os.getenv("COLOR_VISION_TICK_SECONDS", "900"))
# The description read pass (pipeline/description_reads.py): the AI's reading of what the searches show, within app_config.description_facts.llm_daily_cap.
DESCRIPTION_READS_TICK_SECONDS = int(os.getenv("DESCRIPTION_READS_TICK_SECONDS", "600"))
# Agencias (pipeline/dealers.py): sweep hidden dealer cars, sync stock items into
# listings, match the visible ones; app_config.dealer_program switches it all.
DEALER_TICK_SECONDS = int(os.getenv("DEALER_TICK_SECONDS", "120"))
# An agency's Mercado Libre profile is read whole this often (0 = never); one profile per tick.
DEALER_PROFILE_HOURS = float(os.getenv("DEALER_PROFILE_HOURS", "6"))

# LLM layer (sección 8): OpenAI Luna for the assisted parser; the Claude
# providers remain available. `local` is an OpenAI-compatible server stub.
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "openai").strip().lower()
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-6-luna").strip()
# Empty: `claude` from PATH. On Windows point it at claude.exe (a .cmd shim
# can't run without a shell).
CLAUDE_CLI_PATH = os.getenv("CLAUDE_CLI_PATH", "").strip()
CLAUDE_CLI_MODEL = os.getenv("CLAUDE_CLI_MODEL", "haiku").strip()
# Budget for one job, retry included (the web gives up a bit after this).
LLM_TIMEOUT_SECONDS = float(os.getenv("LLM_TIMEOUT_SECONDS", "60"))
# LLM_PROVIDER=anthropic (F7, punto 6): the Claude API with an API key.
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-haiku-4-5").strip()
LOCAL_LLM_BASE_URL = os.getenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:11434/v1").strip()
LOCAL_LLM_MODEL = os.getenv("LOCAL_LLM_MODEL", "").strip()
# How often an idle llm_jobs loop looks for queued jobs, and how many jobs run
# at once (API calls, or `claude -p` processes for the CLI provider).
LLM_POLL_SECONDS = float(os.getenv("LLM_POLL_SECONDS", "2"))
LLM_CONCURRENCY = int(os.getenv("LLM_CONCURRENCY", "1"))

# Operation (F7, punto 8). Log file with daily rotation (empty: stdout only),
# how often the worker writes its heartbeat, and when tools/watchdog.py
# considers it dead.
LOG_FILE = os.getenv("LOG_FILE", str(ROOT / "logs" / "worker.log")).strip()
LOG_KEEP_DAYS = int(os.getenv("LOG_KEEP_DAYS", "14"))
# When the worker last restarted itself over a stuck crawl loop (unix time),
# next to the log so it survives the restart.
CRAWL_LOOP_RESTART_STAMP = os.getenv("CRAWL_LOOP_RESTART_STAMP", "").strip() or str(
    (Path(LOG_FILE).parent if LOG_FILE else ROOT / "logs") / "crawl-self-restart.stamp")
HEARTBEAT_SECONDS = int(os.getenv("HEARTBEAT_SECONDS", "60"))
WATCHDOG_STALE_MINUTES = int(os.getenv("WATCHDOG_STALE_MINUTES", "10"))
PLATFORM_HEALTH_EMAIL = os.getenv("PLATFORM_HEALTH_EMAIL", "").strip()
# A run still running past this is "trabada": never before the collector may
# end (COLLECTOR_TIMEOUT_SECONDS, 40 minutes) and ingest what it read, the same
# 15 minutes the lane's lease adds (pipeline/crawl.py LEASE_SECONDS). 55 by
# default; the variable can raise it, never bring it under that.
RUN_STUCK_FLOOR_MINUTES = -(-COLLECTOR_TIMEOUT_SECONDS // 60) + 15
PLATFORM_HEALTH_RUN_TIMEOUT_MINUTES = max(RUN_STUCK_FLOOR_MINUTES,
                                          int(os.getenv("PLATFORM_HEALTH_RUN_TIMEOUT_MINUTES") or 0))
PLATFORM_HEALTH_EMPTY_RUNS = max(0, int(os.getenv("PLATFORM_HEALTH_EMPTY_RUNS", "3")))
# Server events to Meta/X/GA4 (web/lib/ad-conversions.ts): the worker asks the web's
# /api/ads/drain to send them while public.ad_conversions_outbox has rows due. The same
# value as the web's ADS_DRAIN_SECRET (32+ characters); empty = the web never gets asked.
ADS_DRAIN_SECRET = os.getenv("ADS_DRAIN_SECRET", "").strip()
ADS_OUTBOX_TICK_SECONDS = int(os.getenv("ADS_OUTBOX_TICK_SECONDS", "60"))
# Percent of Resend's daily/monthly email quota that triggers the warning; 0 turns it off.
PLATFORM_HEALTH_EMAIL_QUOTA_PCT = min(100, max(0, int(os.getenv("PLATFORM_HEALTH_EMAIL_QUOTA_PCT", "80"))))


def startup_warnings(env: dict | None = None, which=None) -> list[str]:
    """What this configuration leaves off (F7, punto 5): one line per channel,
    metric or feature that won't work. main.py logs them as WARNING."""
    import shutil

    g = globals() if env is None else env
    which = which or shutil.which
    out = []
    base = g["WEB_BASE_URL"]
    if not base:
        out.append("sin WEB_BASE_URL: los links de las alertas van directo a la publicación, "
                   "sin /r/<id>; no se miden aperturas ni clics (§53) y no hay «Ver en Automotive»")
    elif not base.startswith("https://"):
        out.append("WEB_BASE_URL no es https: Telegram no muestra el botón «Ver en Automotive»")
    if base and len(g.get("ALERT_LINK_SECRET", "")) < 32:
        out.append("sin ALERT_LINK_SECRET (32 caracteres o más): los links de feedback de los emails "
                   "no llevan firma de autorización")
    if not (g["RESEND_API_KEY"] and g["EMAIL_FROM"]):
        out.append("email desactivado: faltan RESEND_API_KEY / EMAIL_FROM (canal obligatorio del §21)")
    if not (g.get("TELEGRAM_TOKEN") and g["TELEGRAM_ADMIN_CHAT_ID"]):
        out.append("alertas operativas desactivadas: faltan TELEGRAM_TOKEN / TELEGRAM_ADMIN_CHAT_ID "
                   "(sesión de Facebook caída, fuentes que fallan)")
    if g["LLM_PROVIDER"] == "claude_cli":
        out.append("LLM_PROVIDER=claude_cli usa tu suscripción de Claude Code: para usuarios del piloto, "
                   "LLM_PROVIDER=openai con OPENAI_API_KEY o anthropic con ANTHROPIC_API_KEY")
        if not which(g["CLAUDE_CLI_PATH"] or "claude"):
            out.append("no se encontró el CLI de Claude Code (CLAUDE_CLI_PATH): "
                       "el modo asistido cae siempre al formulario")
    elif g["LLM_PROVIDER"] == "anthropic":
        if not g.get("ANTHROPIC_API_KEY"):
            out.append("LLM_PROVIDER=anthropic sin ANTHROPIC_API_KEY: el modo asistido cae siempre al formulario")
    elif g["LLM_PROVIDER"] == "openai":
        if not g.get("OPENAI_API_KEY"):
            out.append("LLM_PROVIDER=openai sin OPENAI_API_KEY: el modo asistido cae siempre al formulario")
    elif g["LLM_PROVIDER"] == "local":
        out.append("LLM_PROVIDER=local todavía es un stub: el modo asistido cae siempre al formulario")
    if not g["GEOCODING_ENABLED"]:
        out.append("geocodificación desactivada: el radio de las búsquedas queda sin verificar")
    if base and len(g.get("ADS_DRAIN_SECRET", "")) < 32:
        out.append("sin ADS_DRAIN_SECRET (32 caracteres o más): los eventos del servidor no salen "
                   "a Meta, X ni GA4 (quedan en la cola hasta 6 días)")
    return out
