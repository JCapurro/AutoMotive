import { createPublicKey, verify } from "node:crypto";

import { afterEach, describe, expect, it, vi } from "vitest";

import { GET } from "@/app/.well-known/http-message-signatures-directory/route";
import {
  authorityOf,
  DIRECTORY_CONTENT_TYPE,
  directoryResponse,
  directorySignatureBase,
  jwkThumbprint,
  parsePrivateKey,
  parsePublicKeys,
} from "@/lib/web-bot-auth";

// RFC 9421 B.1.4 "test-key-ed25519", also Cloudflare's example key.
const D = "n4Ni-HpISpVObnQMW0wOhCKROaIKqKtW_2ZYb2p9KcU";
const X = "JrQLj5P_89iXES9-vFgrIy29clF9CC_oPPsw3c5D0bs";
const KEYID = "poqkLGiymh_W0uP6PZFw-dvez3QJT5SolqXBCW38r0U";

/** What Cloudflare does with the directory response: check each signature against its key. */
function verifyDirectory(headers: Headers, authority: string, x: string) {
  const input = headers.get("signature-input") ?? "";
  const m = /^sig1=(\("@authority";req\).*)$/.exec(input);
  expect(m, input).not.toBeNull();
  const params = m![1];
  const signature = /^sig1=:(.*):$/.exec(headers.get("signature") ?? "")![1];
  const key = createPublicKey({ key: { kty: "OKP", crv: "Ed25519", x }, format: "jwk" });
  const ok = verify(null, Buffer.from(directorySignatureBase(authority, params)), key, Buffer.from(signature, "base64"));
  return { ok, params };
}

afterEach(() => vi.unstubAllEnvs());

describe("keys", () => {
  it("keyid is the RFC 7638 thumbprint", () => {
    expect(jwkThumbprint("11qYAYKxCrfVS_7TyWQHOg7hcvPapiMlrwIaaPcHURo")).toBe("kPrK_qmxVWaYVA9wwBF6Iuo3vVzz7TxHCTwXBygrS4k");
    expect(jwkThumbprint(X)).toBe(KEYID);
  });

  it("derives the public key from the private one", () => {
    expect(parsePrivateKey(D)).toMatchObject({ x: X, keyid: KEYID });
    expect(parsePrivateKey(JSON.stringify({ kty: "OKP", crv: "Ed25519", d: D, x: X }))?.x).toBe(X);
    expect(parsePrivateKey("")).toBeNull();
    expect(() => parsePrivateKey("abc")).toThrow();
  });

  it("publishes only kty, crv and x, from one JWK, a list or a JWKS", () => {
    const jwk = { kty: "OKP", crv: "Ed25519", x: X };
    expect(parsePublicKeys(JSON.stringify({ ...jwk, d: D, kid: "k" }))).toEqual([jwk]);
    expect(parsePublicKeys(JSON.stringify([jwk, jwk]))).toHaveLength(2);
    expect(parsePublicKeys(JSON.stringify({ keys: [jwk] }))).toEqual([jwk]);
    expect(parsePublicKeys(undefined)).toEqual([]);
    expect(() => parsePublicKeys(JSON.stringify({ kty: "RSA", n: "x" }))).toThrow();
  });

  it("@authority drops only the default port", () => {
    expect(authorityOf(new URL("https://EseAuto.com.ar/x"))).toBe("eseauto.com.ar");
    expect(authorityOf(new URL("http://127.0.0.1:3000/x"))).toBe("127.0.0.1:3000");
  });
});

describe("directory response", () => {
  it("is a JWKS signed per key, tagged for the directory", () => {
    const signer = parsePrivateKey(D)!;
    const { body, headers } = directoryResponse([{ kty: "OKP", crv: "Ed25519", x: X }], [signer], "eseauto.com.ar", 1000, () => "n");
    expect(JSON.parse(body)).toEqual({ keys: [{ kty: "OKP", crv: "Ed25519", x: X }] });
    expect(headers["Content-Type"]).toBe(DIRECTORY_CONTENT_TYPE);
    expect(headers["Signature-Input"]).toBe(
      `sig1=("@authority";req);created=1000;expires=4600;keyid="${KEYID}";alg="ed25519";nonce="n";tag="http-message-signatures-directory"`,
    );
    const { ok } = verifyDirectory(new Headers(headers), "eseauto.com.ar", X);
    expect(ok).toBe(true);
    expect(verifyDirectory(new Headers(headers), "evil.example", X).ok).toBe(false);
  });

  it("never signs with a key the directory does not list", () => {
    const { headers } = directoryResponse([{ kty: "OKP", crv: "Ed25519", x: "11qYAYKxCrfVS_7TyWQHOg7hcvPapiMlrwIaaPcHURo" }], [parsePrivateKey(D)!], "eseauto.com.ar");
    expect(headers.Signature).toBeUndefined();
  });
});

describe("GET /.well-known/http-message-signatures-directory", () => {
  const request = () => new Request("https://eseauto.com.ar/.well-known/http-message-signatures-directory", {
    headers: { host: "eseauto.com.ar" },
  });

  it("serves the signed JWKS from the env", async () => {
    vi.stubEnv("WEB_BOT_AUTH_PUBLIC_JWK", JSON.stringify({ kty: "OKP", crv: "Ed25519", x: X }));
    vi.stubEnv("WEB_BOT_AUTH_PRIVATE_KEY", D);
    const res = await GET(request());
    expect(res.status).toBe(200);
    expect(res.headers.get("content-type")).toBe(DIRECTORY_CONTENT_TYPE);
    const jwks = await res.json();
    expect(jwks).toEqual({ keys: [{ kty: "OKP", crv: "Ed25519", x: X }] });
    expect(JSON.stringify(jwks)).not.toContain(D);
    const { ok, params } = verifyDirectory(res.headers, "eseauto.com.ar", X);
    expect(ok).toBe(true);
    const created = Number(/created=(\d+)/.exec(params)![1]);
    expect(Math.abs(created - Date.now() / 1000)).toBeLessThan(60);
  });

  it("is a 404 until the public key is set", async () => {
    vi.stubEnv("WEB_BOT_AUTH_PUBLIC_JWK", "");
    expect((await GET(request())).status).toBe(404);
  });
});
