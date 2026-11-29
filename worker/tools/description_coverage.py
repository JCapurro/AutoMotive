"""
Coverage and cost of the AI's reading of descriptions (read-only), docs/DESCRIPTION_INTELLIGENCE.md.

Prints, in Spanish markdown:

  * coverage: of the active listings with a description that a live search shows (a match in a search with
    access in force, public.search_access_active), how many have a current reading (description_facts of
    source 'llm' and the current VERSION), and the same for an agency's cars (dealer_id);
  * the readings of the last 24 hours and 7 days (description_llm_runs): attempts, failures, and the tokens the
    provider reported (columns of migration 20270117120200; the runs before it have none);
  * the cost at US$ 0,10 per million input tokens and US$ 0,50 per million output tokens (gpt-6-luna, the
    prices pipeline/color_vision.py uses), the cost of each thousand readings, and what reading the rest costs.

Usage (from worker/):
    python -m tools.description_coverage [--out ARCHIVO.md]

It only reads: one READ ONLY transaction on DATABASE_URL, safe against production.
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import db
from aio import run
from db.repos.profiles import LIVE_SEARCHES
from normalization.description_facts import VERSION

# US$ per million tokens (gpt-6-luna): the same prices as pipeline/color_vision.py.
PRICE_IN, PRICE_OUT = 0.10, 0.50
WINDOWS = (("24 horas", "1 day"), ("7 días", "7 days"))


@dataclass
class Window:
    label: str
    runs: int = 0
    failed: int = 0
    with_tokens: int = 0          # runs that reported their tokens
    tokens_in: int = 0
    tokens_out: int = 0


@dataclass
class Data:
    version: int = VERSION
    available: bool = True        # the ledger exists
    tokens_available: bool = True # its token columns exist (migration 20270117120200)
    cap: int | None = None
    llm_on: bool | None = None
    live_listings: int = 0        # active, in a live search, with or without description
    live_described: int = 0
    live_read: int = 0
    dealer_described: int = 0
    dealer_read: int = 0
    windows: list[Window] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

_COVERAGE = LIVE_SEARCHES + """
SELECT count(*) FILTER (WHERE live) AS live_listings,
       count(*) FILTER (WHERE live AND described) AS live_described,
       count(*) FILTER (WHERE live AND described AND read) AS live_read,
       count(*) FILTER (WHERE dealer AND described) AS dealer_described,
       count(*) FILTER (WHERE dealer AND described AND read) AS dealer_read
  FROM (SELECT btrim(coalesce(l.description, '')) <> '' AS described,
               coalesce(l.description_facts->>'source', '') = 'llm'
                 AND coalesce(l.description_facts->>'v', '') = %(version)s AS read,
               l.dealer_id IS NOT NULL AS dealer,
               EXISTS (SELECT 1 FROM matches m JOIN live ON live.id = m.search_profile_id
                        WHERE m.listing_id = l.id) AS live
          FROM listings l WHERE l.status = 'active') t
"""


async def read_only(cx) -> None:
    await cx.execute("SET TRANSACTION READ ONLY")
    await cx.execute("SET LOCAL statement_timeout = '120s'")


async def load(cx) -> Data:
    data = Data()
    cfg = await (await cx.execute("SELECT value FROM app_config WHERE key = 'description_facts'")).fetchone()
    if cfg and isinstance(cfg["value"], dict):
        data.llm_on = bool(cfg["value"].get("llm", False))
        cap = cfg["value"].get("llm_daily_cap")
        data.cap = int(cap) if isinstance(cap, (int, float)) and not isinstance(cap, bool) else None
    row = await (await cx.execute(_COVERAGE, {"version": str(VERSION)})).fetchone()
    for name in ("live_listings", "live_described", "live_read", "dealer_described", "dealer_read"):
        setattr(data, name, int(row[name]))
    if (await (await cx.execute("SELECT to_regclass('public.description_llm_runs') IS NOT NULL AS ok")).fetchone())["ok"] is False:
        data.available = False
        return data
    data.tokens_available = bool((await (await cx.execute(
        "SELECT count(*) = 2 AS ok FROM information_schema.columns WHERE table_schema = 'public' "
        "  AND table_name = 'description_llm_runs' AND column_name IN ('input_tokens', 'output_tokens')")
    ).fetchone())["ok"])
    tokens = ("count(input_tokens) AS with_tokens, coalesce(sum(input_tokens), 0) AS tokens_in, "
              "coalesce(sum(output_tokens), 0) AS tokens_out"
              if data.tokens_available else "0 AS with_tokens, 0 AS tokens_in, 0 AS tokens_out")
    for label, interval in WINDOWS:
        r = await (await cx.execute(
            f"SELECT count(*) AS runs, count(*) FILTER (WHERE error IS NOT NULL) AS failed, {tokens} "
            f"  FROM description_llm_runs WHERE started_at > now() - interval '{interval}'")).fetchone()
        data.windows.append(Window(label, int(r["runs"]), int(r["failed"]), int(r["with_tokens"]),
                                   int(r["tokens_in"]), int(r["tokens_out"])))
    return data


async def read() -> Data:
    async with db.connection() as cx:
        await read_only(cx)
        return await load(cx)


# ---------------------------------------------------------------------------
# Numbers (pure)
# ---------------------------------------------------------------------------

def cost(tokens_in: int, tokens_out: int) -> float:
    """US$ of these tokens at PRICE_IN and PRICE_OUT per million."""
    return tokens_in / 1e6 * PRICE_IN + tokens_out / 1e6 * PRICE_OUT


def per_thousand(window: Window) -> float | None:
    """US$ per thousand attempts, over the attempts that reported their tokens; None without any."""
    if not window.with_tokens:
        return None
    return cost(window.tokens_in, window.tokens_out) / window.with_tokens * 1000


def pct(part: int, whole: int) -> str:
    return f"{part / whole * 100:.1f}".replace(".", ",") + " %" if whole else "—"


def usd(value: float) -> str:
    return "US$ " + (f"{value:.4f}" if value < 1 else f"{value:.2f}").replace(".", ",")


def number(n: int) -> str:
    return f"{n:,}".replace(",", ".")


# ---------------------------------------------------------------------------
# Report (pure)
# ---------------------------------------------------------------------------

def render(data: Data) -> str:
    out = ["# Descripciones leídas por la IA", ""]
    state = {True: "prendida", False: "apagada", None: "sin configurar"}[data.llm_on]
    out += [f"Lectura con IA {state}; tope diario: {number(data.cap) if data.cap is not None else 'sin dato'}. "
            f"Lectura vigente = fuente `llm`, versión {data.version}.", ""]
    out += ["## Cobertura", "",
            "| Qué | Con descripción | Leídos | Cobertura |", "|---|---:|---:|---:|",
            f"| Avisos en búsquedas vivas ({number(data.live_listings)} en total) | {number(data.live_described)} "
            f"| {number(data.live_read)} | {pct(data.live_read, data.live_described)} |",
            f"| Autos de agencias (`dealer_id`) | {number(data.dealer_described)} | {number(data.dealer_read)} "
            f"| {pct(data.dealer_read, data.dealer_described)} |", ""]
    unread = data.live_described - data.live_read
    out += [f"Faltan {number(unread)} avisos de búsquedas vivas por leer.", ""]
    if not data.available:
        out += ["## Lecturas y costo", "", "No existe `description_llm_runs`: no hay registro de lecturas.", ""]
        return "\n".join(out)
    out += ["## Lecturas y costo", "",
            "| Ventana | Intentos | Fallidos | Con tokens | Tokens de entrada | Tokens de salida | Costo estimado "
            "| Por cada mil |", "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for w in data.windows:
        per = per_thousand(w)
        out.append(f"| {w.label} | {number(w.runs)} | {number(w.failed)} | {number(w.with_tokens)} "
                   f"| {number(w.tokens_in)} | {number(w.tokens_out)} "
                   f"| {usd(cost(w.tokens_in, w.tokens_out)) if w.with_tokens else '—'} "
                   f"| {usd(per) if per is not None else '—'} |")
    out += ["", f"Precios: US$ {str(PRICE_IN).replace('.', ',')} por millón de tokens de entrada y "
                f"US$ {str(PRICE_OUT).replace('.', ',')} por millón de salida. "
                "El costo cuenta solo los intentos que informaron tokens.", ""]
    if not data.tokens_available:
        out += ["Las columnas de tokens todavía no existen (migración `20270117120200`): el registro cuenta "
                "intentos, no tokens.", ""]
    else:
        week = data.windows[-1] if data.windows else None
        per = per_thousand(week) if week else None
        if per is not None and unread > 0:
            out += [f"Con el costo medido en 7 días, leer los {number(unread)} que faltan cuesta unos "
                    f"{usd(per * unread / 1000)}, una vez.", ""]
        elif week is not None and not week.with_tokens:
            out += ["Todavía no hay intentos con tokens guardados: el costo se mide desde que el worker "
                    "nuevo corre con la migración aplicada.", ""]
    return "\n".join(out)


async def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", help="escribir el markdown en este archivo")
    args = p.parse_args(argv)
    await db.open_pool()
    try:
        data = await read()
    finally:
        await db.close_pool()
    text = render(data)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(run(main()))
