import "server-only";

import { createHmac, timingSafeEqual } from "node:crypto";

/**
 * Scoped email signatures retained for feedback and previously sent links.
 * A signature is never proof of identity and must never create a session.
 * /r and /m only navigate; /f validates the "m" signature for that email.
 */
const MIN_SECRET_LENGTH = 32;
const SIGNATURE = /^[A-Za-z0-9_-]{22}$/;

/** Legacy signature scopes; retained for compatibility, never authentication. */
export type AlertLinkScope = "r" | "m";
export type AlertLink = { scope: AlertLinkScope; id: number; signature: string | null };

/** ALERT_LINK_SECRET, plus ALERT_LINK_SECRET_PREVIOUS while rotating. Shorter than 32 characters: ignored. */
export function alertLinkSecrets(env: Record<string, string | undefined> = process.env): string[] {
  return [env.ALERT_LINK_SECRET, env.ALERT_LINK_SECRET_PREVIOUS]
    .map((secret) => (secret ?? "").trim())
    .filter((secret) => secret.length >= MIN_SECRET_LENGTH);
}

/** HMAC-SHA256 of v1:<scope>:<id>:<user_id>, 128 bits, base64url: the same as worker/notifications/links.py. */
export function alertLinkSignature(secret: string, scope: AlertLinkScope, id: number, userId: string): string {
  return createHmac("sha256", secret).update(`v1:${scope}:${id}:${userId}`).digest().subarray(0, 16).toString("base64url");
}

export function validAlertLinkSignature(link: AlertLink, userId: string, secrets: string[] = alertLinkSecrets()): boolean {
  if (!link.signature || !SIGNATURE.test(link.signature)) return false;
  const given = Buffer.from(link.signature);
  return secrets.some((secret) => timingSafeEqual(given, Buffer.from(alertLinkSignature(secret, link.scope, link.id, userId))));
}

/**
 * «¿Está bien de precio?» (docs/PLAN_ESTA_BIEN_DE_PRECIO.md): the public page
 * of a listing is /precio/<id>-<signature>, so its ids can't be walked one by
 * one. Scope "p", no user: HMAC-SHA256 of v1:p:<id>, 72 bits, base64url (12
 * characters). Only the web signs and reads it in fase 1.
 */
const PRICE_CHECK_CODE = /^([1-9]\d{0,14})-([A-Za-z0-9_-]{12})$/;

export function priceCheckSignature(secret: string, id: number): string {
  return createHmac("sha256", secret).update(`v1:p:${id}`).digest().subarray(0, 9).toString("base64url");
}

/** The code of a listing's page, signed with the current secret; null without one. */
export function priceCheckCode(id: number, secrets: string[] = alertLinkSecrets()): string | null {
  if (!Number.isSafeInteger(id) || id <= 0 || !secrets.length) return null;
  return `${id}-${priceCheckSignature(secrets[0], id)}`;
}

/** The listing id of a valid code (current or previous secret), else null. */
export function parsePriceCheckCode(code: string, secrets: string[] = alertLinkSecrets()): number | null {
  const m = PRICE_CHECK_CODE.exec(code);
  if (!m) return null;
  const id = Number(m[1]);
  if (!Number.isSafeInteger(id)) return null;
  const given = Buffer.from(m[2]);
  return secrets.some((secret) => timingSafeEqual(given, Buffer.from(priceCheckSignature(secret, id)))) ? id : null;
}
