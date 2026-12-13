"""Reading a source as EseAutoBot, for the sources that can switch to it
(config.ROSARIOGARAGE_WEB_BOT_AUTH, CARONE_…, MARDELUSADOS_…).

With its switch off a source gets the plain client it always had. On, BotClient
keeps what https://www.eseauto.com.ar/bot promises: own user agent, every
request signed, robots.txt and its Crawl-delay, one request at a time per site,
and no more requests for a while after a 403 or a 429. deRuedas has its own
throttle (deruedas.py) and doesn't use this.
"""
from __future__ import annotations

import asyncio
import threading
import time
from typing import Any

import httpx

import config
from http_clients import async_client

from ._http import bot_identity, robots_allows, robots_crawl_delay
from .base import CollectorBlocked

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

    async def note(self, response: httpx.Response) -> None:
        if response.status_code in (403, 429):
            with self._lock:
                self._blocked_until = _clock() + config.SOURCE_BLOCKED_PAUSE_SECONDS


_gates: dict[str, _Gate] = {}


class BotClient:
    """The part of httpx.AsyncClient the collectors use, as EseAutoBot."""

    def __init__(self, source: str, base: str, *, headers: dict[str, str],
                 follow_redirects: bool = False, **client_args: Any) -> None:
        self.source, self.follow = source, follow_redirects
        self.host = httpx.URL(base).host
        self.gate = _gates.setdefault(self.host, _Gate())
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
        if httpx.URL(url).host != self.host:
            raise ValueError(f"{self.source}: URL outside the source")
        if not await robots_allows(self._client, url, before=self.gate.enter, after=self.gate.leave):
            raise CollectorBlocked(f"{self.source}: robots.txt does not allow EseAutoBot (or could not be read)")
        # A second over what the site asks for, as with deRuedas.
        asked = robots_crawl_delay(url)
        self.gate.delay = asked + 1 if asked else 0.0
        await self.gate.enter()
        try:
            return await self._client.request(method, url, **kwargs)
        finally:
            self.gate.leave()


def source_client(bot: bool, source: str, base: str, **client_args: Any) -> httpx.AsyncClient | BotClient:
    """The client to read `source` with: signed as EseAutoBot when its switch
    (`bot`) is on, else the plain one, unchanged."""
    return BotClient(source, base, **client_args) if bot else async_client(**client_args)
