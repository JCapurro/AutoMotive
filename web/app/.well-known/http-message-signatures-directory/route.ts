import { authorityOf, directoryResponse, parsePrivateKey, parsePublicKeys } from "@/lib/web-bot-auth";

// Signed per request: each signature carries its own created/expires and nonce.
export const dynamic = "force-dynamic";

/** EseAutoBot's public keys for Web Bot Auth (lib/web-bot-auth.ts). */
export async function GET(request: Request) {
  const keys = parsePublicKeys(process.env.WEB_BOT_AUTH_PUBLIC_JWK);
  if (!keys.length) return new Response("Not found", { status: 404 });
  const signer = parsePrivateKey(process.env.WEB_BOT_AUTH_PRIVATE_KEY);
  if (!signer) console.warn("web-bot-auth: WEB_BOT_AUTH_PRIVATE_KEY is not set, the directory goes unsigned");
  const host = request.headers.get("host");
  const url = new URL(request.url);
  if (host) url.host = host;
  const { body, headers } = directoryResponse(keys, signer ? [signer] : [], authorityOf(url));
  return new Response(body, { status: 200, headers });
}
