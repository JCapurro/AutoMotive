"""The daily refresh of the guides' price tables, without a database (pipeline/guide_prices.py)."""
from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from pipeline import guide_prices as job

TODAY = date(2026, 12, 4)
GUIDE = {"slug_make": "toyota", "slug_model": "corolla", "make": "Toyota", "model": "Corolla",
         "year_from": 2015, "year_to": 2020}
PATH = "/guias/toyota/corolla"


def page(day: str | None) -> str:
    top = '<time dateTime="2026-12-04">4 de diciembre</time>'          # the guide's own date, not the block's
    if day is None:
        return top
    return f'{top}<h2 id="guide-prices" class="x">¿Cuánto piden?</h2><p>9 avisos<time dateTime="{day}">hoy</time></p>'


def served(*pages):
    """A fetch that answers these, in order; an exception is raised."""
    left = list(pages)

    async def fetch(url):
        answer = left.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    fetch.left = left
    return fetch


class BlockDateTests(unittest.TestCase):
    def test_reads_the_date_of_the_block_only(self):
        self.assertEqual(job.block_date(page("2026-12-03")), date(2026, 12, 3))
        self.assertIsNone(job.block_date(page(None)))


class DueTests(unittest.TestCase):
    def at(self, hh, mm=0, day=4):
        return datetime(2026, 12, day, hh, mm, tzinfo=job.AR)

    def test_once_a_day_after_the_hour(self):
        self.assertFalse(job.due("07:00", None, self.at(6, 59)))
        self.assertTrue(job.due("07:00", None, self.at(7)))
        self.assertTrue(job.due("07:00", self.at(7, 2, day=3), self.at(7)))
        self.assertFalse(job.due("07:00", self.at(7, 2), self.at(23)))
        self.assertTrue(job.due("07:00", self.at(1), self.at(8)))      # a hand run before the hour doesn't count
        self.assertFalse(job.due("nunca", None, self.at(8)))


class RefreshTests(unittest.IsolatedAsyncioTestCase):
    async def go(self, fetch, has_table=False):
        with mock.patch.object(job.repo, "has_table", mock.AsyncMock(return_value=has_table)) as asked:
            result = await job.refresh([GUIDE], "https://example.test", fetch, TODAY, pause=0, wait=0)
        return result, asked

    async def test_a_stale_copy_is_current_on_the_second_ask(self):
        fetch = served(page("2026-12-03"), page("2026-12-04"))
        result, asked = await self.go(fetch)
        self.assertEqual((result["with_block"], result["problems"], fetch.left), (1, [], []))
        asked.assert_not_awaited()

    async def test_a_date_that_does_not_move_is_a_problem(self):
        result, _ = await self.go(served(*[page("2026-12-01")] * 3))
        self.assertEqual(result["problems"], [{"page": PATH, "problem": "los precios siguen con fecha 2026-12-01"}])

    async def test_no_block_is_fine_only_without_data(self):
        result, _ = await self.go(served(*[page(None)] * 3))
        self.assertEqual((result["without_data"], result["problems"]), (1, []))
        result, _ = await self.go(served(*[page(None)] * 3), has_table=True)
        self.assertEqual(result["without_data"], 0)
        self.assertIn("hay datos", result["problems"][0]["problem"])

    async def test_a_page_that_does_not_open_is_retried_then_reported(self):
        result, _ = await self.go(served(OSError("down"), page("2026-12-04")))
        self.assertEqual(result["problems"], [])
        result, asked = await self.go(served(*[OSError("down")] * 3))
        self.assertIn("no se pudo abrir (OSError: down)", result["problems"][0]["problem"])
        asked.assert_not_awaited()


class AlertTests(unittest.TestCase):
    def test_names_the_pages_and_cuts_the_list(self):
        problems = [{"page": f"/guias/a/{i}", "problem": "x <y>"} for i in range(12)]
        text = job.alert_text(problems, 30)
        self.assertIn("12 de 30", text)
        self.assertIn("/guias/a/0: x &lt;y&gt;", text)
        self.assertIn("y 2 más.", text)
        self.assertIn("RuntimeError: boom", job.alert_text([], 0, "Traceback\nRuntimeError: boom\n"))


class SwitchTests(unittest.IsolatedAsyncioTestCase):
    async def test_off_or_without_https_reads_and_asks_nothing(self):
        with mock.patch.object(job, "get_config", mock.AsyncMock(return_value={"enabled": False})) as cfg, \
                mock.patch.object(job.repo, "published_models", mock.AsyncMock()) as guides:
            self.assertIsNone(await job.run_guide_prices(base="http://localhost:3000", force=True))
            cfg.assert_not_awaited()
            self.assertIsNone(await job.run_guide_prices(base="https://example.test", force=True))
            guides.assert_not_awaited()

    async def test_a_broken_run_that_cannot_be_recorded_tells_the_admin_once_a_day(self):
        bot = mock.AsyncMock()
        boom = mock.AsyncMock(side_effect=RuntimeError("boom"))
        with mock.patch.object(job, "get_config", mock.AsyncMock(return_value={"enabled": True})), \
                mock.patch.object(job.config, "TELEGRAM_ADMIN_CHAT_ID", "1"), \
                mock.patch.object(job.repo, "published_models", boom), \
                mock.patch.object(job.repo, "save_run", boom), \
                mock.patch.object(job, "log_error", mock.AsyncMock()):
            job._unrecorded = None
            for _ in range(2):
                await job.run_guide_prices(bot, base="https://example.test", force=True)
        self.assertEqual(bot.send_message.await_count, 1)


if __name__ == "__main__":
    unittest.main()
