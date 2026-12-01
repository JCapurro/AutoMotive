"""New Ed25519 key for EseAutoBot's Web Bot Auth (worker/web_bot_auth.py).

    python ops/web_bot_auth_keygen.py

Prints, and never writes to disk:
  - WEB_BOT_AUTH_PRIVATE_KEY, the private key: goes in the VPS .env
    (/opt/automotive/.env) and, as a Sensitive variable, in Vercel Production
    (it signs the key directory's response);
  - WEB_BOT_AUTH_PUBLIC_JWK, the public key: goes in Vercel Production;
  - the keyid that Cloudflare will see in Signature-Input.

Run it on a trusted machine, paste the values and close the terminal: never
commit them or paste the private key in a chat or a PR.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "worker"))

from web_bot_auth import SigningKey  # noqa: E402


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # the Spanish labels, on a Windows console too
    key = SigningKey.generate()
    print("# VPS (/opt/automotive/.env) y Vercel Production (Sensitive). SECRETA:")
    print(f"WEB_BOT_AUTH_PRIVATE_KEY={key.d}")
    print()
    print("# Vercel Production (pública):")
    print(f"WEB_BOT_AUTH_PUBLIC_JWK={json.dumps(key.public_jwk(), separators=(',', ':'))}")
    print()
    print(f"# keyid (huella JWK, RFC 7638): {key.keyid}")


if __name__ == "__main__":
    main()
