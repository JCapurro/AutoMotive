"""
Run the daily refresh of the guides' price tables now (pipeline/guide_prices.py).

    python -m tools.guide_prices

Ignores the hour; app_config.guide_prices and WEB_BASE_URL still apply. It
records its run like the scheduled one, so today's scheduled run won't repeat if
this one finishes after the hour. No Telegram message: the output is the report.
Run from worker/.
"""
from __future__ import annotations

import logging
import sys

import db
from aio import run
from pipeline.guide_prices import run_guide_prices


async def main() -> int:
    await db.open_pool()
    try:
        result = await run_guide_prices(force=True)
    finally:
        await db.close_pool()
    if result is None:
        print("no corrió: app_config.guide_prices apagado, sin WEB_BASE_URL https o GUIDE_PRICES_REFRESH_HOUR vacío")
        return 1
    print(result)
    return 0 if result["status"] == "ok" else 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    sys.exit(run(main()))
