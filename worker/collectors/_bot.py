"""Reading a source as EseAutoBot, for the sources that can switch to it
(config.ROSARIOGARAGE_WEB_BOT_AUTH, CARONE_…, MARDELUSADOS_…).

With its switch off a source gets the plain client it always had. On, BotClient
keeps what https://www.eseauto.com.ar/bot promises: own user agent, every
request signed, robots.txt and its Crawl-delay, one request at a time per site,
and no more requests for a while after a 403 or a 429. The photos hosted on the
site itself go the same way (pipeline/photo_hash.py). deRuedas reads its pages
with its own client and throttle (deruedas.py); only its photos go through here,
in that same throttle (OWN_GATES).
"""
from __future__ import annotations

import asyncio
import threading
import time
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

import httpx

import config
from http_clients import async_client

from ._http import bot_identity, robots_allows, robots_crawl_delay
from .base import CollectorBlocked

# The switch in config.py of each site's own host.
SITES = {"www.rosariogarage.com": "ROSARIOGARAGE_WEB_BOT_AUTH", "carone.com.ar": "CARONE_WEB_BOT_AUTH",
         "mardelusados.com": "MARDELUSADOS_WEB_BOT_AUTH", "www.deruedas.com.ar": "DERUEDAS_WEB_BOT_AUTH"}
MAX_HOPS = 6
_POLL_SECONDS = .05
_clock = time.monotonic


class _Gate:
    """One request at a time to a site, `delay` seconds after the last one ended.

    Crawl and enrichment read the same site at once, and on Windows from
    different loops: hence a thread lock and polling, not an asyncio.Lock."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._busy = False
        self._ended = float("-inf")
        self._blocked_until = float("-inf")
        self.delay = 0.0

    def pace(self, asked: float) -> None:
        """The site's Crawl-delay: a second over it, as with deRuedas."""
        self.delay = asked + 1 if asked else 0.0

    async def enter(self) -> None:
        while True:
            with self._lock:
                now = _clock()
                if now < self._blocked_until:
                    raise CollectorBlocked("the site answered 403 or 429 a while ago: not asked again yet")
                wait = self._ended + self.delay - now
                if not self._busy and wait <= 0:
                    self._busy = True
                    return
            await asyncio.sleep(max(wait, _POLL_SECONDS))

    def leave(self) -> None:
        with self._lock:
            self._busy = False
            self._ended = _clock()

    def blocked(self) -> bool:
        with self._lock:
            return _clock() < self._blocked_until

    def block(self) -> None:
        with self._lock:
            self._blocked_until = _clock() + config.SOURCE_BLOCKED_PAUSE_SECONDS

    async def note(self, response: httpx.Response) -> None:
        if response.status_code in (403, 429):
            self.block()


_gates: dict[str, _Gate] = {}
# Hosts whose collector brings its own turn (deruedas.py registers it on import).
OWN_GATES: dict[str, _Gate] = {}


def _gate(url: str) -> _Gate | None:
    host = httpx.URL(url).host
    return OWN_GATES.get(host) or _gates.get(host)


class BotClient:
    """The part of httpx.AsyncClient the collectors use, as EseAutoBot."""

    def __init__(self, source: str, base: str, *, headers: dict[str, str],
                 follow_redirects: bool = False, **client_args: Any) -> None:
        self.source, self.follow = source, follow_redirects
        self.host = httpx.URL(base).host
        self.gate = _gate(base) or _gates.setdefault(self.host, _Gate())
        # Redirects are followed here, never by httpx: it would send the same
        # signature again, also to another host.
        self._client = async_client(**bot_identity(headers), follow_redirects=False,
                                    event_hooks={"response": [self.gate.note]}, **client_args)

    async def __aenter__(self) -> "BotClient":
        await self._client.__aenter__()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self._client.__aexit__(*exc)

    async def get(self, url: str) -> httpx.Response:
        history: list[httpx.Response] = []
        while len(history) < MAX_HOPS:
            response = await self._send("GET", url)
            if not (self.follow and response.has_redirect_location):
                response.history = history
                return response
            history.append(response)
            url = str(response.url.join(response.headers["location"]))
            if httpx.URL(url).host != self.host:
                raise CollectorBlocked(f"{self.source}: unexpected redirect")
        raise CollectorBlocked(f"{self.source}: too many redirects")

    async def post(self, url: str, *, json: Any) -> httpx.Response:
        return await self._send("POST", url, json=json)

    async def _send(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        async with self.stream(method, url, **kwargs) as response:
            await response.aread()
        return response

    @asynccontextmanager
    async def stream(self, method: str, url: str, **kwargs: Any) -> AsyncIterator[httpx.Response]:
        """One request, its turn held until the body is read. Redirects are not followed."""
        if httpx.URL(url).host != self.host:
            raise ValueError(f"{self.source}: URL outside the source")
        if not await robots_allows(self._client, url, before=self.gate.enter, after=self.gate.leave):
            raise CollectorBlocked(f"{self.source}: robots.txt does not allow EseAutoBot (or could not be read)")
        self.gate.pace(robots_crawl_delay(url))
        await self.gate.enter()
        try:
            async with self._client.stream(method, url, **kwargs) as response:
                yield response
        finally:
            self.gate.leave()


def reads_as_bot(url: str) -> bool:
    """Whether `url` is on a site read as EseAutoBot (its switch is on)."""
    switch = SITES.get(httpx.URL(url).host)
    return switch is not None and getattr(config, switch)


def blocked(url: str) -> bool:
    """Whether `url`'s site is being left alone after a 403 or a 429."""
    gate = _gate(url)
    return reads_as_bot(url) and gate is not None and gate.blocked()


def slow(url: str) -> bool:
    """Whether `url`'s site is read as EseAutoBot with a Crawl-delay: seconds per request."""
    gate = _gate(url)
    return reads_as_bot(url) and gate is not None and gate.delay > 0


@asynccontextmanager
async def photo_stream(client: httpx.AsyncClient, url: str, *, timeout: float) -> AsyncIterator[httpx.Response]:
    """GET a photo with `client`, or signed as EseAutoBot if it is on a site read that way."""
    if not reads_as_bot(url):
        async with client.stream("GET", url, timeout=timeout, follow_redirects=False) as response:
            yield response
        return
    async with BotClient("photos", url, headers={}, timeout=timeout) as bot:
        async with bot.stream("GET", url) as response:
            yield response


def source_client(bot: bool, source: str, base: str, **client_args: Any) -> httpx.AsyncClient | BotClient:
    """The client to read `source` with: signed as EseAutoBot when its switch
    (`bot`) is on, else the plain one, unchanged."""
    return BotClient(source, base, **client_args) if bot else async_client(**client_args)
