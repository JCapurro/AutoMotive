import { supabaseAnonKey, supabaseUrl } from "@/lib/env";
import type { createClient } from "@/lib/supabase/client";
import type { Json } from "@/types/database";

/**
 * The public pages' events and session check without the Supabase browser
 * client in their first download (it is most of a page's JavaScript: auth,
 * realtime, storage).
 *
 * Without a session there is nothing for that client to add: an event is the
 * same POST it would send with the anon key, so it goes out with fetch, at
 * once. With anything of a session in the browser (an sb- cookie, or an auth
 * answer in the URL) the client is loaded on demand and does exactly what it
 * did before (the user's token, a refresh if it expired, the PKCE exchange).
 * Calls made while it loads wait in order for it; a chunk that fails to load
 * loses those events and is tried again on the next call, and the page keeps
 * working.
 */

type BrowserClient = ReturnType<typeof createClient>;

/** The public events, all anon and authenticated, all `returns void`. */
export type EventRpc = "log_landing_event" | "log_guide_event" | "log_model_finder_event" | "log_price_check_event";

const noop = () => undefined;

/**
 * Whether only the Supabase client can tell this browser's session: any sb-
 * cookie (the session, its chunks, a PKCE verifier) or an auth answer in the
 * URL. On doubt (no document) it says yes.
 */
export function mayHaveSession(): boolean {
  try {
    if (/(?:^|;\s*)sb-/.test(document.cookie)) return true;
    const { search, hash } = window.location;
    return /[?&#](?:code|access_token|refresh_token|error|error_description|token_hash)=/.test(`${search}${hash}`);
  } catch {
    return true;
  }
}

let loading: Promise<BrowserClient> | null = null;

/** The browser client (one per tab, lib/supabase/client.ts), loaded on first use. A failed load is retried by the next call. */
export function browserClient(): Promise<BrowserClient> {
  if (!loading) {
    const attempt = import("@/lib/supabase/client").then((m) => m.createClient());
    loading = attempt;
    attempt.catch(() => {
      if (loading === attempt) loading = null;
    });
  }
  return loading;
}

/** With a possible session, start loading the client now (the page will need it), so nothing waits for it later. */
export function warmBrowserClient(): void {
  if (typeof window === "undefined" || !mayHaveSession()) return;
  browserClient().catch(noop);
}

/**
 * The same request supabase-js makes for `.rpc(fn, args)` without a session
 * (lib/supabase/client.ts: @supabase/ssr's browser client, schema public).
 */
function anonRpc(fn: EventRpc, args: Record<string, Json | undefined>): void {
  if (!supabaseUrl || !supabaseAnonKey) return;
  void fetch(`${supabaseUrl.replace(/\/+$/, "")}/rest/v1/rpc/${fn}`, {
    method: "POST",
    headers: {
      "X-Client-Info": "supabase-ssr/0.12.7 createBrowserClient",
      "Content-Profile": "public",
      "Content-Type": "application/json",
      apikey: supabaseAnonKey,
      Authorization: `Bearer ${supabaseAnonKey}`,
    },
    body: JSON.stringify(args),
  }).then(noop, noop);
}

/** Fire and forget: never throws, never rejects, and keeps the order of the calls. */
export function sendEvent(fn: EventRpc, args: Record<string, Json | undefined>): void {
  try {
    if (!mayHaveSession()) {
      anonRpc(fn, args);
      return;
    }
    void browserClient()
      .then((client) => (client.rpc as (f: EventRpc, a: Record<string, Json | undefined>) => PromiseLike<unknown>)(fn, args))
      .then(noop, noop);
  } catch {
    // No Supabase in this browser: the event is lost, the page works.
  }
}

/**
 * Whether this browser is signed in, as the client's getSession says; false
 * without any session state (what getSession answers then). A chunk that
 * fails to load is tried once more; then it rejects, and the caller treats it
 * as a failed read (a visitor), as before.
 */
export async function hasSession(): Promise<boolean> {
  if (!mayHaveSession()) return false;
  const client = await browserClient().catch(() => browserClient());
  const { data } = await client.auth.getSession();
  return Boolean(data.session);
}
