import { createHash, createPrivateKey, createPublicKey, type KeyObject, randomBytes, sign } from "node:crypto";

/**
 * EseAutoBot's key directory for Web Bot Auth (Cloudflare Verified Bots):
 * the worker signs its deRuedas requests (worker/web_bot_auth.py) and
 * Cloudflare fetches the public keys from
 * https://www.eseauto.com.ar/.well-known/http-message-signatures-directory.
 *
 * The response is a JWKS signed with each private key we hold (Cloudflare
 * asks for one signature per key), covering `"@authority";req` and tagged
 * http-message-signatures-directory.
 *
 * Env: WEB_BOT_AUTH_PUBLIC_JWK (public: one JWK, an array or a JWKS) and
 * WEB_BOT_AUTH_PRIVATE_KEY (secret: the base64url `d`, the same value as on
 * the VPS; ops/web_bot_auth_keygen.py prints both).
 */

export const DIRECTORY_PATH = "/.well-known/http-message-signatures-directory";
export const DIRECTORY_CONTENT_TYPE = "application/http-message-signatures-directory+json";
export const DIRECTORY_TAG = "http-message-signatures-directory";
/** How long a directory signature is valid, and how long it may be cached for less. */
export const DIRECTORY_TTL_SECONDS = 3600;
export const DIRECTORY_MAX_AGE_SECONDS = 300;

export type PublicJwk = { kty: "OKP"; crv: "Ed25519"; x: string };

const PKCS8_ED25519_PREFIX = Buffer.from("302e020100300506032b657004220420", "hex");

function b64url(data: Buffer): string {
  return data.toString("base64url");
}

function isPublicJwk(value: unknown): value is PublicJwk {
  if (!value || typeof value !== "object") return false;
  const jwk = value as Record<string, unknown>;
  return jwk.kty === "OKP" && jwk.crv === "Ed25519" && typeof jwk.x === "string"
    && Buffer.from(jwk.x, "base64url").length === 32;
}

/** The public keys, without anything but kty, crv and x (never a `d`). */
export function parsePublicKeys(raw: string | undefined): PublicJwk[] {
  if (!raw?.trim()) return [];
  const parsed: unknown = JSON.parse(raw);
  const list = Array.isArray(parsed) ? parsed
    : parsed && typeof parsed === "object" && Array.isArray((parsed as { keys?: unknown }).keys)
      ? (parsed as { keys: unknown[] }).keys
      : [parsed];
  return list.map((jwk) => {
    if (!isPublicJwk(jwk)) throw new Error("WEB_BOT_AUTH_PUBLIC_JWK: not an Ed25519 public JWK");
    return { kty: "OKP", crv: "Ed25519", x: jwk.x };
  });
}

/** RFC 7638 thumbprint of an Ed25519 JWK (RFC 8037 A.3): the keyid. */
export function jwkThumbprint(x: string): string {
  return b64url(createHash("sha256").update(JSON.stringify({ crv: "Ed25519", kty: "OKP", x })).digest());
}

export type SigningKey = { key: KeyObject; x: string; keyid: string };

/** WEB_BOT_AUTH_PRIVATE_KEY: the 32-byte private key `d`, base64url (or a private JWK with `d`). */
export function parsePrivateKey(raw: string | undefined): SigningKey | null {
  let value = raw?.trim();
  if (!value) return null;
  if (value.startsWith("{")) value = String((JSON.parse(value) as { d?: unknown }).d ?? "");
  const seed = Buffer.from(value, "base64url");
  if (seed.length !== 32) throw new Error("WEB_BOT_AUTH_PRIVATE_KEY: an Ed25519 private key is 32 bytes");
  const key = createPrivateKey({ key: Buffer.concat([PKCS8_ED25519_PREFIX, seed]), format: "der", type: "pkcs8" });
  const x = String(createPublicKey(key).export({ format: "jwk" }).x);
  return { key, x, keyid: jwkThumbprint(x) };
}

/** @authority (RFC 9421 2.2.3): lowercase host, without the default port. */
export function authorityOf(url: URL): string {
  const defaultPort = url.protocol === "https:" ? "443" : url.protocol === "http:" ? "80" : "";
  const host = url.hostname.toLowerCase();
  return url.port && url.port !== defaultPort ? `${host}:${url.port}` : host;
}

export function directorySignatureBase(authority: string, params: string): string {
  return `"@authority";req: ${authority}\n"@signature-params": ${params}`;
}

export type DirectoryResponse = { body: string; headers: Record<string, string> };

/**
 * The directory for a request to `authority`. Signed only with private keys
 * whose public half is listed: a stray key must not vouch for the directory.
 */
export function directoryResponse(
  keys: PublicJwk[],
  signers: SigningKey[],
  authority: string,
  now = Math.floor(Date.now() / 1000),
  nonce = () => randomBytes(32).toString("base64"),
): DirectoryResponse {
  const headers: Record<string, string> = {
    "Content-Type": DIRECTORY_CONTENT_TYPE,
    "Cache-Control": `public, max-age=${DIRECTORY_MAX_AGE_SECONDS}`,
  };
  const inputs: string[] = [];
  const signatures: string[] = [];
  signers
    .filter((signer) => keys.some((k) => k.x === signer.x))
    .forEach((signer, i) => {
      const label = `sig${i + 1}`;
      const params = `("@authority";req);created=${now};expires=${now + DIRECTORY_TTL_SECONDS}`
        + `;keyid="${signer.keyid}";alg="ed25519";nonce="${nonce()}";tag="${DIRECTORY_TAG}"`;
      const signature = sign(null, Buffer.from(directorySignatureBase(authority, params)), signer.key);
      inputs.push(`${label}=${params}`);
      signatures.push(`${label}=:${signature.toString("base64")}:`);
    });
  if (inputs.length) {
    headers["Signature-Input"] = inputs.join(", ");
    headers.Signature = signatures.join(", ");
  }
  return { body: JSON.stringify({ keys }), headers };
}
