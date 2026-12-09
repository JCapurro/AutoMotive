"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import Script from "next/script";
import { useEffect, useRef, useSyncExternalStore } from "react";

import { Button } from "@/components/ui/button";
import { googleAnalyticsId } from "@/lib/google-analytics";
import { clarityProjectId } from "@/lib/microsoft-clarity";
import {
  BANNER_WAITS_MEDIA,
  bannerShown,
  CONSENT_COOKIE,
  metaPixelId,
  pageScrolls,
  pixel,
  PIXEL_QUEUE_COOKIE,
  trackingAllowed,
  untrackedPath,
  type QueuedPixel,
} from "@/lib/meta-pixel";
import { TWCLID_COOKIE, xPixelId } from "@/lib/x-pixel";

/** "Ver publicación": the web button and the alert redirect both leave the site through these. */
const OUTBOUND = /^\/(app\/listings\/\d+\/out|r\/\d+)(\?|$)/;
const CONSENT_EVENT = "ads-consent";

type Choice = "granted" | "denied";

/** "Cambiar preferencias de cookies" was clicked: the banner is back, the current choice stays until a new one. */
let reopened = false;

function readAllowed(): boolean {
  return trackingAllowed(document.cookie);
}

/** On a phone: the visitor scrolled, or the page can't scroll. Lasts the visit, client navigations included. */
let revealed = false;

/** Until the visitor picks, the banner stays up (and tracking runs, see trackingAllowed); on a phone from the first scroll. */
function readBanner(): boolean {
  const shown = bannerShown(document.cookie, { reopened, waits: window.matchMedia(BANNER_WAITS_MEDIA).matches, revealed });
  // Once drawn it stays until the visitor picks, even if the window changes size.
  if (shown) revealed = true;
  return shown;
}

function reveal() {
  revealed = true;
  window.dispatchEvent(new Event(CONSENT_EVENT));
}

function subscribe(onChange: () => void) {
  window.addEventListener(CONSENT_EVENT, onChange);
  return () => window.removeEventListener(CONSENT_EVENT, onChange);
}

function setConsent(value: Choice) {
  reopened = false;
  document.cookie = `${CONSENT_COOKIE}=${value}; path=/; max-age=${365 * 86_400}; samesite=lax`;
  if (value === "denied") {
    document.cookie = `${PIXEL_QUEUE_COOKIE}=; path=/; max-age=0`;
    document.cookie = `${TWCLID_COOKIE}=; path=/; max-age=0`;
  }
  // Already loaded on this page: the snippet doesn't run twice, so switch it directly.
  (window as unknown as { fbq?: (...a: unknown[]) => void }).fbq?.("consent", value === "granted" ? "grant" : "revoke");
  window.dispatchEvent(new Event(CONSENT_EVENT));
}

/** "Cambiar preferencias de cookies" in /privacidad: shows the banner again. */
export function ConsentSettings() {
  if (!metaPixelId && !googleAnalyticsId && !clarityProjectId && !xPixelId) return null;
  return (
    <Button
      variant="outline"
      size="sm"
      onClick={() => {
        reopened = true;
        window.dispatchEvent(new Event(CONSENT_EVENT));
      }}
    >
      Cambiar preferencias de cookies
    </Button>
  );
}

/** Fires (and clears) the events queued by the server in the px_q cookie. */
function flushQueue() {
  const raw = document.cookie.split("; ").find((c) => c.startsWith(`${PIXEL_QUEUE_COOKIE}=`));
  // Before the snippet runs there's no fbq to queue on: keep the cookie for the next tick.
  if (!raw || !("fbq" in window)) return;
  document.cookie = `${PIXEL_QUEUE_COOKIE}=; path=/; max-age=0`;
  try {
    const queue: QueuedPixel[] = JSON.parse(decodeURIComponent(raw.slice(PIXEL_QUEUE_COOKIE.length + 1)));
    queue.forEach((q) => pixel(q.event, q.params, q.id));
  } catch {}
}

/**
 * Meta Pixel base code, on every page. Consent is granted by default; once the
 * visitor rejects the banner it runs with consent revoked (fbq('consent',
 * 'revoke')): installed, but sending nothing. The snippet's PageView covers the
 * load; client navigations fire their own, since the App Router never reloads the page.
 */
export function MetaPixel() {
  const granted = useSyncExternalStore(subscribe, readAllowed, () => false);
  const banner = useSyncExternalStore(subscribe, readBanner, () => false);
  const pathname = usePathname();
  const first = useRef(true);

  useEffect(() => {
    if (revealed) return;
    window.addEventListener("scroll", reveal, { passive: true, once: true });
    // A page that can't scroll would never show it. Judged a moment after the page
    // renders, once late content has had time to make it taller.
    const timer = window.setTimeout(() => {
      if (!pageScrolls(document.documentElement.scrollHeight, document.documentElement.clientHeight)) reveal();
    }, 1000);
    return () => {
      window.removeEventListener("scroll", reveal);
      window.clearTimeout(timer);
    };
  }, [pathname]);

  useEffect(() => {
    if (!metaPixelId || untrackedPath(pathname)) return;
    if (first.current) first.current = false;
    else pixel("PageView");
  }, [pathname]);

  useEffect(() => {
    if (!metaPixelId || untrackedPath(pathname)) return;
    const onClick = (e: MouseEvent) => {
      const a = (e.target as Element | null)?.closest?.("a");
      if (!a) return;
      const url = new URL(a.href, window.location.href);
      if (url.origin === window.location.origin && OUTBOUND.test(url.pathname + url.search)) {
        pixel("ListingClick", { content_ids: [url.pathname.split("/")[url.pathname.startsWith("/r/") ? 2 : 3]] });
      }
    };
    document.addEventListener("click", onClick, { capture: true });
    return () => document.removeEventListener("click", onClick, { capture: true });
  }, [pathname]);

  useEffect(() => {
    // The server's queue waits for consent (the cookie lives 10 minutes).
    if (!metaPixelId || !granted || untrackedPath(pathname)) return;
    flushQueue();
    // Server Actions that don't navigate (e.g. saving several searches on one page) still set the cookie.
    const timer = window.setInterval(flushQueue, 2000);
    return () => window.clearInterval(timer);
  }, [granted, pathname]);

  if (untrackedPath(pathname) || (!metaPixelId && !googleAnalyticsId && !clarityProjectId && !xPixelId)) return null;
  return (
    <>
      {metaPixelId ? <Script id="meta-pixel" strategy="afterInteractive">
        {`!function(f,b,e,v,n,t,s){if(f.fbq)return;n=f.fbq=function(){n.callMethod?
n.callMethod.apply(n,arguments):n.queue.push(arguments)};if(!f._fbq)f._fbq=n;n.push=n;n.loaded=!0;n.version='2.0';
n.queue=[];t=b.createElement(e);t.async=!0;t.src=v;s=b.getElementsByTagName(e)[0];
s.parentNode.insertBefore(t,s)}(window,document,'script','https://connect.facebook.net/en_US/fbevents.js');
fbq('consent',/(^|; )${CONSENT_COOKIE}=denied/.test(document.cookie)?'revoke':'grant');
fbq('init','${metaPixelId}');fbq('track','PageView');`}
      </Script> : null}
      {banner ? <ConsentBanner /> : null}
    </>
  );
}

/**
 * Floats over the bottom of the screen, on every page (on a phone, from the
 * first scroll). On phones and short screens (`short:`, BANNER_WAITS_MEDIA) it
 * is one slim bar flush with the bottom edge: 44 px buttons and two lines of
 * text, so it covers as little as it can of the page's main button.
 */
function ConsentBanner() {
  return (
    <section
      aria-label="Uso de cookies"
      className="fixed inset-x-4 bottom-4 z-50 mx-auto flex max-w-2xl flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-xl border bg-background px-4 py-2 text-xs shadow-lg short:inset-x-0 short:bottom-0 short:max-w-none short:flex-nowrap short:gap-x-2 short:rounded-none short:border-x-0 short:border-b-0 short:px-3 short:pt-0.5 short:pb-[max(0.125rem,env(safe-area-inset-bottom))]"
    >
      <p className="min-w-0 text-muted-foreground short:text-meta">
        Usamos cookies de medición.{" "}
        <Link href="/privacidad#cookies" className="text-foreground underline underline-offset-2">
          Más info
        </Link>
      </p>
      <div className="flex shrink-0 gap-2 short:gap-1.5">
        <Button variant="outline" size="xs" className="short:h-11 short:px-2.5 short:text-meta" onClick={() => setConsent("denied")}>
          Rechazar
        </Button>
        <Button size="xs" className="short:h-11 short:px-2.5 short:text-meta" onClick={() => setConsent("granted")}>
          Aceptar
        </Button>
      </div>
    </section>
  );
}
