"""Web Bot Auth: EseAutoBot signs its requests (HTTP Message Signatures, RFC 9421).

What Cloudflare's Verified Bots program reads
(developers.cloudflare.com/bots/reference/bot-verification/web-bot-auth/):

    Signature-Agent: "https://www.eseauto.com.ar"
    Signature-Input: sig1=("@authority" "signature-agent");created=…;expires=…;
                     keyid="<JWK thumbprint>";alg="ed25519";nonce="…";tag="web-bot-auth"
    Signature: sig1=:<Ed25519 signature of the signature base>:

Cloudflare fetches the public key from the Signature-Agent's
/.well-known/http-message-signatures-directory (web/app/.well-known/…) and
matches it by keyid. Signature-Agent goes as a bare structured string: the
newer IETF drafts' dictionary form (`sig1="https://…"`) and the `key`
parameter are not accepted by Cloudflare yet.

Ed25519 is RFC 8032's reference algorithm in pure Python, so the VPS needs no
new package: one signature costs a few milliseconds, and deRuedas is read one
request every 6 s. It is checked against RFC 8032's and RFC 9421's vectors
(tests/test_web_bot_auth.py).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import time
from dataclasses import dataclass
from functools import cached_property, lru_cache
from typing import Callable

import httpx

# With www: the apex answers 308, and the directory is signed for the host that serves it.
SIGNATURE_AGENT = "https://www.eseauto.com.ar"
USER_AGENT = "EseAutoBot/1.0 (+https://eseauto.com.ar/bot)"
# What a robots.txt names in `User-agent:` to address us.
ROBOTS_TOKEN = "EseAutoBot"
TAG = "web-bot-auth"
# «A minute is often sufficient» (Cloudflare); two leave room for clock drift.
TTL_SECONDS = 120
LABEL = "sig1"


# --- Ed25519, RFC 8032 section 6 -------------------------------------------

_P = 2**255 - 19
_D = -121665 * pow(121666, _P - 2, _P) % _P
_Q = 2**252 + 27742317777372353535851937790883648493
_SQRT_M1 = pow(2, (_P - 1) // 4, _P)


def _inv(x: int) -> int:
    return pow(x, _P - 2, _P)


def _add(p, q):
    a = (p[1] - p[0]) * (q[1] - q[0]) % _P
    b = (p[1] + p[0]) * (q[1] + q[0]) % _P
    c = 2 * p[3] * q[3] * _D % _P
    d = 2 * p[2] * q[2] % _P
    e, f, g, h = b - a, d - c, d + c, b + a
    return (e * f % _P, g * h % _P, f * g % _P, e * h % _P)


def _mul(s: int, p):
    q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            q = _add(q, p)
        p = _add(p, p)
        s >>= 1
    return q


def _equal(p, q) -> bool:
    return (p[0] * q[2] - q[0] * p[2]) % _P == 0 and (p[1] * q[2] - q[1] * p[2]) % _P == 0


def _recover_x(y: int, sign: int) -> int | None:
    if y >= _P:
        return None
    x2 = (y * y - 1) * _inv(_D * y * y + 1)
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P != 0:
        x = x * _SQRT_M1 % _P
    if (x * x - x2) % _P != 0:
        return None
    if (x & 1) != sign:
        x = _P - x
    return x


_GY = 4 * _inv(5) % _P
_GX = _recover_x(_GY, 0)
_G = (_GX, _GY, 1, _GX * _GY % _P)


def _compress(p) -> bytes:
    zinv = _inv(p[2])
    x, y = p[0] * zinv % _P, p[1] * zinv % _P
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _decompress(s: bytes):
    y = int.from_bytes(s, "little")
    sign, y = y >> 255, y & ((1 << 255) - 1)
    x = _recover_x(y, sign)
    return None if x is None else (x, y, 1, x * y % _P)


def _hash_mod_q(data: bytes) -> int:
    return int.from_bytes(hashlib.sha512(data).digest(), "little") % _Q


def _expand(seed: bytes) -> tuple[int, bytes]:
    if len(seed) != 32:
        raise ValueError("an Ed25519 private key is 32 bytes")
    h = hashlib.sha512(seed).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def ed25519_public(seed: bytes) -> bytes:
    a, _ = _expand(seed)
    return _compress(_mul(a, _G))


def ed25519_sign(seed: bytes, message: bytes) -> bytes:
    a, prefix = _expand(seed)
    public = _compress(_mul(a, _G))
    r = _hash_mod_q(prefix + message)
    big_r = _compress(_mul(r, _G))
    s = (r + _hash_mod_q(big_r + public + message) * a) % _Q
    return big_r + int.to_bytes(s, 32, "little")


def ed25519_verify(public: bytes, message: bytes, signature: bytes) -> bool:
    if len(public) != 32 or len(signature) != 64:
        return False
    a = _decompress(public)
    r = _decompress(signature[:32])
    s = int.from_bytes(signature[32:], "little")
    if a is None or r is None or s >= _Q:
        return False
    h = _hash_mod_q(signature[:32] + public + message)
    return _equal(_mul(s, _G), _add(r, _mul(h, a)))


# --- Keys ------------------------------------------------------------------

def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def jwk_thumbprint(x: str) -> str:
    """RFC 7638 thumbprint of an Ed25519 public JWK (RFC 8037 A.3): the keyid."""
    canonical = json.dumps({"crv": "Ed25519", "kty": "OKP", "x": x}, separators=(",", ":"))
    return b64url(hashlib.sha256(canonical.encode("ascii")).digest())


@dataclass(frozen=True)
class SigningKey:
    seed: bytes

    @classmethod
    def generate(cls) -> "SigningKey":
        return cls(os.urandom(32))

    @classmethod
    def parse(cls, value: str) -> "SigningKey":
        """WEB_BOT_AUTH_PRIVATE_KEY: the base64url private key `d` (32 bytes),
        or a whole private JWK with `d`."""
        value = value.strip()
        if value.startswith("{"):
            jwk = json.loads(value)
            if jwk.get("kty") != "OKP" or jwk.get("crv") != "Ed25519" or not jwk.get("d"):
                raise ValueError("WEB_BOT_AUTH_PRIVATE_KEY: not an Ed25519 private JWK")
            value = jwk["d"]
        seed = b64url_decode(value)
        if len(seed) != 32:
            raise ValueError("WEB_BOT_AUTH_PRIVATE_KEY: an Ed25519 private key is 32 bytes")
        return cls(seed)

    @property
    def d(self) -> str:
        return b64url(self.seed)

    @cached_property
    def x(self) -> str:
        return b64url(ed25519_public(self.seed))

    @cached_property
    def keyid(self) -> str:
        return jwk_thumbprint(self.x)

    def public_jwk(self) -> dict[str, str]:
        return {"kty": "OKP", "crv": "Ed25519", "x": self.x}


# --- RFC 9421 ----------------------------------------------------------------

def sf_string(value: str) -> str:
    """A structured-field string (RFC 8941): quoted, ASCII."""
    if not value.isascii() or any(ord(c) < 0x20 or ord(c) == 0x7F for c in value):
        raise ValueError("structured strings are printable ASCII")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def signature_params(components: tuple[str, ...], *, created: int, expires: int, keyid: str,
                     nonce: str, tag: str = TAG) -> str:
    """The inner list after `sig1=` in Signature-Input, and the value of
    @signature-params in the signature base."""
    inner = " ".join(sf_string(c) for c in components)
    return (f"({inner});created={created};expires={expires};keyid={sf_string(keyid)}"
            f';alg="ed25519";nonce={sf_string(nonce)};tag={sf_string(tag)}')


def signature_base(covered: list[tuple[str, str]], params: str) -> bytes:
    """`covered`: (component name, its value) in the order of the inner list."""
    lines = [f"{sf_string(name)}: {value}" for name, value in covered]
    lines.append(f'"@signature-params": {params}')
    return "\n".join(lines).encode("ascii")


def authority(url: httpx.URL) -> str:
    """@authority (RFC 9421 2.2.3): host, and the port only when not the default."""
    host = url.host.lower()
    default = {"https": 443, "http": 80}.get(url.scheme)
    return host if url.port in (None, default) else f"{host}:{url.port}"


def signature_headers(key: SigningKey, target: str, *, agent: str = SIGNATURE_AGENT,
                      now: int | None = None, nonce: str | None = None,
                      ttl: int = TTL_SECONDS) -> dict[str, str]:
    """Signature-Agent, Signature-Input and Signature for a request to `target`
    (its @authority), covering @authority and signature-agent."""
    created = int(time.time()) if now is None else now
    nonce = nonce if nonce is not None else base64.b64encode(os.urandom(64)).decode("ascii")
    agent_value = sf_string(agent)
    params = signature_params(("@authority", "signature-agent"), created=created,
                              expires=created + ttl, keyid=key.keyid, nonce=nonce)
    base = signature_base([("@authority", target), ("signature-agent", agent_value)], params)
    signature = base64.b64encode(ed25519_sign(key.seed, base)).decode("ascii")
    return {
        "Signature-Agent": agent_value,
        "Signature-Input": f"{LABEL}={params}",
        "Signature": f"{LABEL}=:{signature}:",
    }


class WebBotAuth(httpx.Auth):
    """Signs every request a client sends, each with its own created and nonce
    (a retry is signed again)."""

    def __init__(self, key: SigningKey, *, agent: str = SIGNATURE_AGENT,
                 clock: Callable[[], float] = time.time):
        self.key, self.agent, self.clock = key, agent, clock

    def auth_flow(self, request: httpx.Request):
        request.headers.update(signature_headers(
            self.key, authority(request.url), agent=self.agent, now=int(self.clock())))
        yield request


def key_from_env() -> SigningKey:
    value = os.getenv("WEB_BOT_AUTH_PRIVATE_KEY", "").strip()
    if not value:
        raise RuntimeError("WEB_BOT_AUTH_PRIVATE_KEY is not set (ops/web_bot_auth_keygen.py)")
    return _parsed(value)


@lru_cache(maxsize=2)
def _parsed(value: str) -> SigningKey:
    return SigningKey.parse(value)
