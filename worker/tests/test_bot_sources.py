"""Rosario Garage, Car One and Mar del Usados read as EseAutoBot (collectors/_bot.py), offline."""
from __future__ import annotations

import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx

import config
import test_web_bot_auth as wba_test
from collectors import _bot, _http, deruedas
from collectors.base import CollectorBlocked
from collectors.carone import CarOneScraper
from collectors.deruedas import DeRuedasScraper
from collectors.mardelusados import MardelUsadosScraper
from collectors.rosariogarage import RosarioGarageScraper
from http_clients import async_client
from pipeline import color_vision, photo_hash
from test_carone_gone import SOLD, SOLD_LOOKUP, SOLD_URL
from test_regional_sources import M_URL, fixture
from test_photo_hash import JPEG, PUBLIC, URLS, ok, queue_row, run_pass
from test_rosariogarage import DETAIL_URL, FILTERS, Site

BOT = "EseAutoBot/1.0 (+https://eseauto.com.ar/bot)"
# The three sites' robots.txt on 2026-12-13 (Car One's and Mar del Usados' cut short).
ROBOTS = {
    "www.rosariogarage.com": "User-agent: Mediapartners-Google\nDisallow:\n\nUser-agent: *\n\n"
                             "Disallow: /offline\n\nAllow: /.\nAllow: /\n\nAllow: /ads.txt\n",
    "carone.com.ar": "User-Agent: *\nAllow: /\nDisallow: /mi-car-one\nDisallow: /comprar/reserva\n"
                     "Disallow: /wp-json/\n\nSitemap: https://carone.com.ar/sitemap.xml\n",
    "mardelusados.com": "User-agent: *\nAllow: /\n\nUser-agent: GPTBot\nAllow: /\n",
    # Only its photos are read through _bot.py.
    "www.deruedas.com.ar": "User-agent: *\nDisallow: /special/\nCrawl-delay: 5\n\n"
                           "Sitemap: https://www.deruedas.com.ar/siteMap.asp\n",
}
EMPTY_CATALOG = {"data": {"products": {"total_count": 0, "items": []}}}


def pages(request: httpx.Request) -> httpx.Response:
    """The three sites, as the collectors need them."""
    host, path = request.url.host, request.url.path
    if host == "www.rosariogarage.com":
        return Site()(request)
    if path == "/api/graphql":
        return httpx.Response(200, json=SOLD_LOOKUP if b"CarOneUrlKey" in request.content else EMPTY_CATALOG)
    if host == "carone.com.ar":
        return httpx.Response(200, text=SOLD)
    return httpx.Response(200, text=fixture("mardelusados_search.html" if path == "/" else "mardelusados_detail.html"))


# source: (scraper, switch, host, search filters, detail URL, page requests of both)
SOURCES = {
    "rosariogarage": (RosarioGarageScraper, "ROSARIOGARAGE_WEB_BOT_AUTH", "www.rosariogarage.com", FILTERS,
                      "https://www.rosariogarage.com/Autos", 7),
    "carone": (CarOneScraper, "CARONE_WEB_BOT_AUTH", "carone.com.ar", {}, SOLD_URL, 3),
    "mardelusados": (MardelUsadosScraper, "MARDELUSADOS_WEB_BOT_AUTH", "mardelusados.com", {}, M_URL, 2),
}


class BotCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        for cache in (_http._robots, _bot._gates):
            cache.clear()
            self.addCleanup(cache.clear)

    def on(self, switch: str, key: str = wba_test.RFC9421_D) -> None:
        for patcher in (patch.object(config, switch, True),
                        patch.dict("os.environ", {"WEB_BOT_AUTH_PRIVATE_KEY": key})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def site(self, answer=pages, robots: httpx.Response | str | None = None):
        """(transport, page requests, robots.txt requests)"""
        sent, asked = [], []

        def handle(request):
            if request.url.path == "/robots.txt":
                asked.append(request)
                if isinstance(robots, httpx.Response):
                    return httpx.Response(robots.status_code, text=robots.text)
                return httpx.Response(200, text=ROBOTS[request.url.host] if robots is None else robots)
            sent.append(request)
            return answer(request)
        return httpx.MockTransport(handle), sent, asked


class BotSources(BotCase):
    async def test_off_by_default_and_every_request_as_today(self):
        for name, (scraper, switch, host, filters, detail, count) in SOURCES.items():
            with self.subTest(name):
                self.assertFalse(getattr(config, switch))
                transport, sent, asked = self.site()
                with patch.object(_bot, "BotClient", side_effect=AssertionError("not with the switch off")):
                    await scraper(transport=transport).search(filters)
                    await scraper(transport=transport).fetch_detail_page(detail)
                self.assertEqual((len(sent), asked), (count, []))
                for request in sent:
                    seen = []
                    async with async_client(headers=_http.HEADERS, transport=httpx.MockTransport(
                            lambda r: seen.append(r) or httpx.Response(200))) as client:
                        body = {"json": json.loads(request.content)} if request.method == "POST" else {}
                        await client.request(request.method, request.url, **body)
                    self.assertEqual(request.headers.multi_items(), seen[0].headers.multi_items())
                    self.assertEqual(request.content, seen[0].content)

    async def test_on_signs_every_request_and_reads_the_same(self):
        for name, (scraper, switch, host, filters, detail, count) in SOURCES.items():
            with self.subTest(name):
                plain, _, _ = self.site()
                before = (await scraper(transport=plain).search(filters),
                          await scraper(transport=plain).fetch_detail_page(detail))
                self.on(switch)
                transport, sent, asked = self.site()
                after = (await scraper(transport=transport).search(filters),
                         await scraper(transport=transport).fetch_detail_page(detail))
                self.assertEqual(after, before)
                self.assertEqual((len(sent), len(asked)), (count, 1))     # robots.txt once, also signed
                nonces = set()
                for request in sent + asked:
                    self.assertEqual(request.headers["user-agent"], BOT)
                    nonces.add(wba_test.verify(request.headers, host, wba_test.RFC9421_X)["nonce"])
                self.assertEqual(len(nonces), count + 1)

    async def test_each_switch_turns_on_only_its_source(self):
        self.on("CARONE_WEB_BOT_AUTH")
        transport, sent, _ = self.site()
        await MardelUsadosScraper(transport=transport).search({})
        await RosarioGarageScraper(transport=transport).search(FILTERS)
        self.assertFalse([r for r in sent if "signature" in r.headers or r.headers["user-agent"] == BOT])

    async def test_on_without_a_key_fails_instead_of_reading_unsigned(self):
        for name, (scraper, switch, _, filters, detail, _) in SOURCES.items():
            with self.subTest(name):
                self.on(switch, key="")
                transport, sent, asked = self.site()
                with self.assertRaisesRegex(RuntimeError, "WEB_BOT_AUTH_PRIVATE_KEY"):
                    await scraper(transport=transport).search(filters)
                with self.assertRaisesRegex(RuntimeError, "WEB_BOT_AUTH_PRIVATE_KEY"):
                    await scraper(transport=transport).fetch_detail_page(detail)
                self.assertEqual(sent + asked, [])

    async def test_on_minds_robots_txt(self):
        for name, (scraper, switch, _, filters, detail, _) in SOURCES.items():
            self.on(switch)
            for robots in ("User-agent: EseAutoBot\nDisallow: /\n", "User-agent: *\n\nDisallow: /\n",
                           httpx.Response(503)):
                with self.subTest(name, robots=robots):
                    _http._robots.clear()
                    transport, sent, _ = self.site(robots=robots)
                    for read in (scraper(transport=transport).search(filters),
                                 scraper(transport=transport).fetch_detail_page(detail)):
                        with self.assertRaisesRegex(CollectorBlocked, "robots.txt"):
                            await read
                    self.assertEqual(sent, [])

    async def test_todays_robots_txt_allow_what_we_read_and_the_longest_rule_wins(self):
        def allowed(url):
            parser = _http._robots_parser(ROBOTS[httpx.URL(url).host])
            return parser.can_fetch("EseAutoBot", url)
        for url in ("https://www.rosariogarage.com/Autos", DETAIL_URL, "https://carone.com.ar/api/graphql",
                    SOLD_URL, "https://mardelusados.com/", M_URL, wba_test.DETAIL,
                    "https://www.deruedas.com.ar/bus.asp?segmento=0"):
            self.assertTrue(allowed(url), url)
        self.assertFalse(allowed("https://www.deruedas.com.ar/special/x"))
        self.assertFalse(allowed("https://www.rosariogarage.com/offline"))     # after a blank line
        self.assertFalse(allowed("https://carone.com.ar/comprar/reserva/1"))   # after `Allow: /`

    async def test_redirects_are_signed_again_and_never_leave_the_site(self):
        self.on("ROSARIOGARAGE_WEB_BOT_AUTH")

        def removed(request):
            if request.url.path == "/":
                return httpx.Response(200, text="<html>inicio</html>")
            return httpx.Response(302, headers={"location": "/"})
        transport, sent, _ = self.site(removed)
        page = await RosarioGarageScraper(transport=transport).fetch_detail_page(DETAIL_URL)
        self.assertEqual((page.status, page.url), (302, "https://www.rosariogarage.com/"))    # gone, as today
        self.assertEqual(len({wba_test.verify(r.headers, "www.rosariogarage.com", wba_test.RFC9421_X)["nonce"]
                              for r in sent}), 2)
        for name, (scraper, switch, host, _, detail, _) in SOURCES.items():
            with self.subTest(name):
                self.on(switch)
                transport, sent, _ = self.site(
                    lambda r: httpx.Response(302, headers={"location": "https://other.test/x"}))
                with self.assertRaisesRegex(CollectorBlocked, "unexpected redirect"):
                    await scraper(transport=transport).fetch_detail_page(detail)
                self.assertEqual([r.url.host for r in sent], [host])

    async def test_one_request_at_a_time_per_site(self):
        self.on("MARDELUSADOS_WEB_BOT_AUTH")
        running = most = 0

        async def slow(request):
            nonlocal running, most
            running += 1
            most = max(most, running)
            await asyncio.sleep(.02)
            running -= 1
            return httpx.Response(200, text=ROBOTS["mardelusados.com"])
        scraper = MardelUsadosScraper(transport=httpx.MockTransport(slow))
        await asyncio.gather(*(scraper.fetch_detail_page(M_URL) for _ in range(4)))
        self.assertEqual(most, 1)

    async def test_crawl_delay_is_kept_between_requests(self):
        self.on("MARDELUSADOS_WEB_BOT_AUTH")
        now = [100.0]
        sleep = AsyncMock(side_effect=lambda s: now.__setitem__(0, now[0] + s))
        at = []
        transport, _, _ = self.site(lambda r: at.append(now[0]) or httpx.Response(200, text="x"),
                                    robots="User-agent: *\nCrawl-delay: 4.5\n")
        with patch.object(_bot, "_clock", lambda: now[0]), patch.object(_bot.asyncio, "sleep", sleep):
            for _ in range(3):
                await MardelUsadosScraper(transport=transport).fetch_detail_page(M_URL)
        self.assertEqual(at, [106.0, 112.0, 118.0])      # 4.5 rounded up, plus one; robots.txt at 100

    async def test_after_a_403_or_429_the_site_is_left_alone_for_a_while(self):
        for status in (403, 429):
            for name, (scraper, switch, _, filters, detail, _) in SOURCES.items():
                with self.subTest(name, status=status):
                    self.setUp()
                    self.on(switch)
                    now = [0.0]
                    transport, sent, _ = self.site(lambda r: httpx.Response(status))
                    with patch.object(_bot, "_clock", lambda: now[0]):
                        for read in (scraper(transport=transport).fetch_detail_page(detail),
                                     scraper(transport=transport).search(filters)):
                            with self.assertRaises(CollectorBlocked):
                                await read
                        self.assertEqual(len(sent), 1)
                        now[0] = config.SOURCE_BLOCKED_PAUSE_SECONDS + 1
                        with self.assertRaises(CollectorBlocked):
                            await scraper(transport=transport).fetch_detail_page(detail)
                        self.assertEqual(len(sent), 2)


PHOTOS = [f"https://www.rosariogarage.com/resources_production/big/uploads_files/1-{i}.jpeg" for i in range(3)]


class Photos(BotCase):
    """The photo passes (hash and color share the downloader) on Rosario Garage's own host."""
    PHOTOS, SOURCE, HOST, SWITCH = PHOTOS, "rosariogarage", "www.rosariogarage.com", "ROSARIOGARAGE_WEB_BOT_AUTH"

    def setUp(self):
        super().setUp()
        patcher = patch.dict(PUBLIC, {self.HOST: ["93.184.216.34"]})
        patcher.start()
        self.addCleanup(patcher.stop)

    def busy(self, bot):
        return bot.gate._busy

    def run_photos(self, answer, rows=None):
        """(pass result, repo, requests with the pass's own client, requests as EseAutoBot)"""
        transport, signed, robots = self.site(answer)

        def bot_client(**kwargs):
            return async_client(**{**kwargs, "transport": transport})
        with patch.object(_bot, "async_client", bot_client):
            done, fake, plain, _, _ = run_pass(
                rows or [queue_row(source=self.SOURCE, images=self.PHOTOS)], answer)
        return done, fake, plain, signed + robots

    def test_photos_off_use_the_same_client_as_today(self):
        done, _, plain, signed = self.run_photos(ok)
        self.assertEqual((done["hashed"], plain, signed), (3, self.PHOTOS, []))

    def test_photos_on_are_signed_and_other_hosts_are_not(self):
        self.on(self.SWITCH)
        done, fake, plain, signed = self.run_photos(
            ok, [queue_row(source=self.SOURCE, images=self.PHOTOS), queue_row(id=2)])
        self.assertEqual((done["hashed"], plain), (6, URLS[:3]))
        self.assertEqual([str(r.url) for r in signed], self.PHOTOS + [f"https://{self.HOST}/robots.txt"])
        for request in signed:
            self.assertEqual(request.headers["user-agent"], BOT)
            wba_test.verify(request.headers, self.HOST, wba_test.RFC9421_X)

    def test_a_photo_redirected_off_the_site_goes_unsigned(self):
        self.on(self.SWITCH)

        def moved(request):
            if request.url.host == self.HOST:
                return httpx.Response(302, headers={"location": URLS[0]})
            self.assertNotIn("signature", request.headers)
            return ok(request)
        _, _, plain, signed = self.run_photos(moved)
        self.assertEqual((plain, len(signed)), ([URLS[0]] * 3, 4))

    async def test_photos_wait_out_a_block_without_spending_attempts(self):
        self.on(self.SWITCH)
        rows = [queue_row(id=i, source=self.SOURCE, images=self.PHOTOS) for i in (1, 2)]
        _, fake, _, signed = await asyncio.to_thread(self.run_photos, lambda r: httpx.Response(429), rows)
        self.assertEqual(len(signed), 2)                 # robots.txt and one photo
        self.assertEqual([run[0] for run in fake.runs], [1])
        vision = color_vision.ColorVision(None, color_vision.settings({"enabled": True, "daily_cap": 5}),
                                          {"per_host_interval_seconds": 0})
        self.assertFalse(await vision.read({"id": 1, "source": self.SOURCE, "images": self.PHOTOS}))
        self.assertEqual(vision.stats["listings"], 0)

    async def test_the_turn_is_held_until_the_photo_is_read(self):
        self.on(self.SWITCH)
        transport, _, _ = self.site(ok)
        async with _bot.BotClient("photos", self.PHOTOS[0], headers={}, transport=transport) as bot:
            async with bot.stream("GET", self.PHOTOS[0]) as response:
                self.assertTrue(self.busy(bot))
                self.assertEqual(await response.aread(), JPEG)
            self.assertFalse(self.busy(bot))


DR_PHOTOS = [f"https://www.deruedas.com.ar/images/autos/123/830/830433_{i}_im.jpg" for i in (1, 2, 3)]


class DeRuedasPhotos(Photos):
    """The same on deRuedas' host, whose photos share the throttle of its pages."""
    PHOTOS, SOURCE, HOST, SWITCH = DR_PHOTOS, "deruedas", "www.deruedas.com.ar", "DERUEDAS_WEB_BOT_AUTH"

    def setUp(self):
        super().setUp()
        for patcher in (patch.object(DeRuedasScraper, "CRAWL_DELAY", 0), patch.object(deruedas, "_next_slot", 0.0),
                        patch.object(deruedas.TURN, "_blocked_until", float("-inf"))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def busy(self, bot):
        return deruedas._in_flight

    def read(self, transport):
        return DeRuedasScraper(transport=transport).fetch_detail_page(wba_test.DETAIL)

    async def photo(self, transport):
        async with _bot.BotClient("photos", DR_PHOTOS[0], headers={}, transport=transport) as bot:
            async with bot.stream("GET", DR_PHOTOS[0]) as response:
                return response.status_code

    async def test_photos_and_pages_share_one_turn(self):
        self.on(self.SWITCH)
        spans = []

        async def slow(request):
            span = [deruedas._clock(), None]
            spans.append(span)
            await asyncio.sleep(.1)
            span[1] = deruedas._clock()
            if request.url.path == "/robots.txt":
                return httpx.Response(200, text=ROBOTS[self.HOST])
            return httpx.Response(302, headers={"location": "https://www.deruedas.com.ar/"})
        transport = httpx.MockTransport(slow)
        with patch.object(DeRuedasScraper, "CRAWL_DELAY", .05):
            await self.read(transport)
            await asyncio.gather(self.photo(transport), self.read(transport), self.photo(transport))
        self.assertEqual(len(spans), 5)
        for (_, ended), (started, _) in zip(spans, spans[1:]):
            self.assertGreaterEqual(started - ended, .049)
        self.assertFalse(deruedas._in_flight)

    async def test_a_block_stops_pages_and_photos_until_the_pause_ends(self):
        self.on(self.SWITCH)
        now = [1000.0]
        for status, first, second in ((429, self.photo, self.read), (403, self.read, self.photo)):
            with self.subTest(status), patch.object(_bot, "_clock", lambda: now[0]):
                transport, sent, _ = self.site(lambda r: httpx.Response(status))
                try:
                    await first(transport)
                except CollectorBlocked:
                    pass
                self.assertTrue(_bot.blocked(DR_PHOTOS[0]))
                with self.assertRaises(CollectorBlocked):
                    await second(transport)
                self.assertEqual(len(sent), 1)
                now[0] += config.SOURCE_BLOCKED_PAUSE_SECONDS + 1
                self.assertFalse(_bot.blocked(DR_PHOTOS[0]))
        self.assertFalse(deruedas._in_flight)

    def test_a_pass_hashes_only_a_few_listings_of_a_slow_site(self):
        rows = [queue_row(id=i, source=self.SOURCE, images=DR_PHOTOS[:1]) for i in (1, 2, 3)] + [queue_row(id=4)]
        with patch.object(photo_hash, "SLOW_LISTINGS", 2), patch.object(DeRuedasScraper, "CRAWL_DELAY", .001):
            _, off, _, _ = self.run_photos(ok, rows)
            self.on(self.SWITCH)
            _, fake, _, _ = self.run_photos(ok, rows)
        self.assertEqual(sorted(off.saved), [1, 2, 3, 4])
        self.assertEqual(sorted(fake.saved), [1, 2, 4])


if __name__ == "__main__":
    unittest.main()
