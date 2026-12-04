"""Web Bot Auth: Ed25519 and RFC 9421 against published vectors, and deRuedas' switch."""
from __future__ import annotations

import base64
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

import config
import web_bot_auth as wba
from collectors import _http, deruedas
from collectors.base import CollectorBlocked
from collectors.deruedas import DeRuedasScraper as D
from http_clients import async_client

ROOT = Path(__file__).resolve().parents[2]
# RFC 9421 B.1.4 "test-key-ed25519" (also Cloudflare's example key).
RFC9421_D = "n4Ni-HpISpVObnQMW0wOhCKROaIKqKtW_2ZYb2p9KcU"
RFC9421_X = "JrQLj5P_89iXES9-vFgrIy29clF9CC_oPPsw3c5D0bs"
DETAIL = "https://www.deruedas.com.ar/vendo/Toyota/Corolla/Usados/Mendoza?cod=830433"
ALLOW_ALL = "User-agent: *\nAllow: /\nCrawl-delay: 5\n"  # deRuedas' today


def verify(headers, authority: str, x: str) -> dict:
    """What a verifier like Cloudflare does with the three headers; returns the params."""
    m = re.fullmatch(r"sig1=(\((.*?)\)(.*))", headers["signature-input"])
    assert m, headers["signature-input"]
    params, inner, rest = m.groups()
    components = re.findall(r'"([^"]+)"', inner)
    values = {"@authority": authority, "signature-agent": headers["signature-agent"]}
    base = wba.signature_base([(c, values[c]) for c in components], params)
    sig = re.fullmatch(r"sig1=:(.*):", headers["signature"]).group(1)
    assert wba.ed25519_verify(wba.b64url_decode(x), base, base64.b64decode(sig)), "bad signature"
    found = dict(re.findall(r';(\w+)=("[^"]*"|\d+)', rest))
    return {"components": components, **{k: v.strip('"') for k, v in found.items()}}


class Vectors(unittest.TestCase):
    def test_rfc8032_test_1(self):
        seed = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
        self.assertEqual(wba.ed25519_public(seed).hex(),
                         "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
        sig = wba.ed25519_sign(seed, b"")
        self.assertEqual(sig.hex(), "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555f"
                                    "b8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b")
        self.assertTrue(wba.ed25519_verify(wba.ed25519_public(seed), b"", sig))
        self.assertFalse(wba.ed25519_verify(wba.ed25519_public(seed), b"x", sig))

    def test_rfc9421_b26_ed25519_signature(self):
        key = wba.SigningKey.parse(RFC9421_D)
        self.assertEqual(key.x, RFC9421_X)
        base = "\n".join([
            '"date": Tue, 20 Apr 2021 02:07:55 GMT',
            '"@method": POST',
            '"@path": /foo',
            '"@authority": example.com',
            '"content-type": application/json',
            '"content-length": 18',
            '"@signature-params": ("date" "@method" "@path" "@authority" "content-type" '
            '"content-length");created=1618884473;keyid="test-key-ed25519"',
        ]).encode()
        self.assertEqual(base64.b64encode(wba.ed25519_sign(key.seed, base)).decode(),
                         "wqcAqbmYJ2ji2glfAMaRy4gruYYnx2nEFN2HN6jrnDnQCK1u02Gb04v9EDgwUPiu4A0w6vuQv5lIp5WPpBKRCw==")

    def test_keyid_is_the_rfc7638_thumbprint(self):
        self.assertEqual(wba.jwk_thumbprint("11qYAYKxCrfVS_7TyWQHOg7hcvPapiMlrwIaaPcHURo"),  # RFC 8037 A.3
                         "kPrK_qmxVWaYVA9wwBF6Iuo3vVzz7TxHCTwXBygrS4k")
        # Cloudflare's docs show this keyid for the RFC 9421 key.
        self.assertEqual(wba.SigningKey.parse(RFC9421_D).keyid, "poqkLGiymh_W0uP6PZFw-dvez3QJT5SolqXBCW38r0U")

    def test_cloudflare_docs_example_verifies_with_our_signature_base(self):
        params = ('("@authority" "signature-agent");created=1735689600;'
                  'keyid="poqkLGiymh_W0uP6PZFw-dvez3QJT5SolqXBCW38r0U";alg="ed25519";expires=1735693200;'
                  'nonce="e8N7S2MFd/qrd6T2R3tdfAuuANngKI7LFtKYI/vowzk4lAZYadIX6wW25MwG7DCT9RUKAJ0qVkU0mEeLElW1qg==";'
                  'tag="web-bot-auth"')
        headers = {"signature-input": "sig1=" + params, "signature-agent": '"https://signature-agent.test"',
                   "signature": "sig1=:jdq0SqOwHdyHr9+r5jw3iYZH6aNGKijYp/EstF4RQTQdi5N5YYKrD+mCT1HA1nZDsi6nJKuHxUi/5Syp3rLWBA==:"}
        self.assertEqual(verify(headers, "example.com", RFC9421_X)["tag"], "web-bot-auth")

    def test_private_key_parses_from_d_or_jwk_and_rejects_garbage(self):
        jwk = json.dumps({"kty": "OKP", "crv": "Ed25519", "d": RFC9421_D, "x": RFC9421_X})
        self.assertEqual(wba.SigningKey.parse(jwk).x, RFC9421_X)
        for bad in ("abc", json.dumps({"kty": "RSA", "d": RFC9421_D})):
            with self.assertRaises(ValueError):
                wba.SigningKey.parse(bad)


class Headers(unittest.TestCase):
    def test_request_signature_covers_authority_and_agent(self):
        key = wba.SigningKey.parse(RFC9421_D)
        headers = {k.lower(): v for k, v in wba.signature_headers(key, "www.deruedas.com.ar", now=1000).items()}
        self.assertEqual(headers["signature-agent"], '"https://www.eseauto.com.ar"')
        params = verify(headers, "www.deruedas.com.ar", RFC9421_X)
        self.assertEqual(params["components"], ["@authority", "signature-agent"])
        self.assertEqual((params["created"], params["expires"]), ("1000", "1120"))
        self.assertEqual((params["keyid"], params["alg"], params["tag"]), (key.keyid, "ed25519", "web-bot-auth"))
        self.assertTrue(params["nonce"])
        with self.assertRaises(AssertionError):  # another host
            verify(headers, "deruedas.com.ar", RFC9421_X)

    def test_each_request_gets_its_own_nonce(self):
        key = wba.SigningKey.parse(RFC9421_D)
        a, b = (wba.signature_headers(key, "x.test", now=1) for _ in range(2))
        self.assertNotEqual(a["Signature-Input"], b["Signature-Input"])

    def test_authority_drops_only_the_default_port(self):
        self.assertEqual(wba.authority(httpx.URL("https://WWW.DeRuedas.com.ar/bus.asp")), "www.deruedas.com.ar")
        self.assertEqual(wba.authority(httpx.URL("https://www.deruedas.com.ar:443/")), "www.deruedas.com.ar")
        self.assertEqual(wba.authority(httpx.URL("https://localhost:8443/")), "localhost:8443")


class DeRuedasSwitch(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        for target, name, value in ((D, "CRAWL_DELAY", 0), (D, "RETRY_PAUSE", 0), (deruedas, "_next_slot", 0.0)):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(_http._robots.clear)
        _http._robots.clear()

    async def _sent(self, robots=(200, ALLOW_ALL), pages=1):
        """The page requests deRuedas gets (robots.txt apart, in self.robots)."""
        sent, self.robots = [], []

        def site(request):
            if request.url.path == "/robots.txt":
                self.robots.append(request)
                return httpx.Response(robots[0], text=robots[1])
            sent.append(request)
            return httpx.Response(302, headers={"location": "https://www.deruedas.com.ar/"})
        scraper = D(transport=httpx.MockTransport(site))
        for _ in range(pages):
            await scraper.fetch_detail_page(DETAIL)
        return sent[0]

    async def test_switch_off_sends_exactly_todays_headers(self):
        self.assertFalse(config.DERUEDAS_WEB_BOT_AUTH)  # off by default
        sent = await self._sent()
        seen = []
        async with async_client(headers=_http.HEADERS, transport=httpx.MockTransport(
                lambda r: seen.append(r) or httpx.Response(200))) as client:
            await client.get(DETAIL)
        self.assertEqual(sent.headers.multi_items(), seen[0].headers.multi_items())
        self.assertTrue(sent.headers["user-agent"].startswith("Mozilla/5.0"))
        self.assertNotIn("signature", sent.headers)
        self.assertEqual(self.robots, [])  # nor reads robots.txt

    async def test_switch_on_signs_as_eseautobot(self):
        with patch.object(config, "DERUEDAS_WEB_BOT_AUTH", True), \
                patch.dict("os.environ", {"WEB_BOT_AUTH_PRIVATE_KEY": RFC9421_D}):
            sent = await self._sent()
        self.assertEqual(sent.headers["user-agent"], "EseAutoBot/1.0 (+https://eseauto.com.ar/bot)")
        self.assertEqual(sent.headers["accept-language"], _http.HEADERS["Accept-Language"])
        verify(sent.headers, "www.deruedas.com.ar", RFC9421_X)
        # robots.txt too is read as EseAutoBot, signed.
        self.assertEqual(self.robots[0].headers["user-agent"], sent.headers["user-agent"])
        verify(self.robots[0].headers, "www.deruedas.com.ar", RFC9421_X)

    async def test_switch_on_minds_robots_txt_read_once_an_hour(self):
        on = (patch.object(config, "DERUEDAS_WEB_BOT_AUTH", True),
              patch.dict("os.environ", {"WEB_BOT_AUTH_PRIVATE_KEY": RFC9421_D}))
        with on[0], on[1]:
            await self._sent(pages=3)
            self.assertEqual(len(self.robots), 1)
            _http._robots.clear()
            await self._sent(robots=(404, ""))  # no robots.txt: everything allowed
            for robots in ((200, "User-agent: EseAutoBot\nDisallow: /vendo/\n"),
                           (200, "User-agent: *\nDisallow: /\n"), (503, "")):
                _http._robots.clear()
                with self.assertRaisesRegex(CollectorBlocked, "robots.txt"):
                    await self._sent(robots=robots)

    async def test_switch_on_without_a_key_fails_instead_of_reading_unsigned(self):
        with patch.object(config, "DERUEDAS_WEB_BOT_AUTH", True), \
                patch.dict("os.environ", {"WEB_BOT_AUTH_PRIVATE_KEY": ""}):
            with self.assertRaisesRegex(RuntimeError, "WEB_BOT_AUTH_PRIVATE_KEY"):
                await self._sent()

    def test_other_sources_keep_their_user_agent(self):
        self.assertTrue(_http.HEADERS["User-Agent"].startswith("Mozilla/5.0"))
        self.assertNotIn("EseAutoBot", json.dumps(_http.HEADERS))


class Keygen(unittest.TestCase):
    def test_prints_a_private_key_and_its_public_jwk(self):
        out = subprocess.run([sys.executable, str(ROOT / "ops" / "web_bot_auth_keygen.py")],
                             capture_output=True, text=True, check=True, encoding="utf-8").stdout
        d = re.search(r"^WEB_BOT_AUTH_PRIVATE_KEY=(\S+)$", out, re.M).group(1)
        jwk = json.loads(re.search(r"^WEB_BOT_AUTH_PUBLIC_JWK=(\S+)$", out, re.M).group(1))
        key = wba.SigningKey.parse(d)
        self.assertEqual(jwk, {"kty": "OKP", "crv": "Ed25519", "x": key.x})
        self.assertIn(key.keyid, out)


if __name__ == "__main__":
    unittest.main()
