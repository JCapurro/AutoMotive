import { type NextRequest, NextResponse } from "next/server";

import { rememberAdIdentity } from "@/lib/ad-identity";
import { webConfig } from "@/lib/config";
import { interstitialCar, interstitialHtml } from "@/lib/in-moment-interstitial";
import { IN_MOMENT_EVENTS, type InMomentPiece, parseInMomentOffer } from "@/lib/in-moment-offer";
import { createAdminClient } from "@/lib/supabase/admin";
import { createClient } from "@/lib/supabase/server";
import { type ClickTarget, destination, isPreview, parseClick } from "@/lib/tracking";
import { requestOrigin } from "@/lib/origin";

// Clicks must hit the database every time.
export const dynamic = "force-dynamic";

type Row = { listing_id: number; url: string };

/** Records the click (service role: the link may be opened before signing in). */
async function track(notificationId: number, to: ClickTarget, listingId: number | null): Promise<Row | null> {
  const { data, error } = await createAdminClient().rpc("track_notification_click", {
    p_notification_id: notificationId,
    p_to: to,
    p_listing_id: listingId ?? undefined,
  });
  if (error) throw new Error(`track_notification_click: ${error.message}`);
  return data?.[0] ?? null;
}

/** Where the link leads, without recording anything (HEAD, link previews). */
async function peek(notificationId: number, listingId: number | null): Promise<Row | null> {
  const admin = createAdminClient();
  const { data: n } = await admin
    .from("notifications")
    .select("listing_id, payload")
    .eq("id", notificationId)
    .maybeSingle();
  if (!n) return null;
  const wanted = listingId ?? n.listing_id;
  const items = ((n.payload as { items?: { listing_id?: number }[] } | null)?.items ?? []).map((i) =>
    Number(i.listing_id),
  );
  if (wanted == null || (listingId != null && listingId !== n.listing_id && !items.includes(listingId))) return null;
  const { data: listing } = await admin.from("listings").select("id, url").eq("id", wanted).maybeSingle();
  return listing ? { listing_id: listing.id, url: listing.url } : null;
}

/**
 * An email-only account (free search) has no password: without a session on
 * this browser the detail page would end at the login. Its alert opens the
 * listing at the source instead; the email already shows the comparison.
 * A forwarded alert must never grant access to its recipient's account.
 */
async function signedOutEmailOnly(notificationId: number): Promise<boolean> {
  return (await signedOutEmailOnlyOwner(notificationId)) !== null;
}

/** The alert's owner when it is an email-only account and this browser has no session; else null. */
async function signedOutEmailOnlyOwner(notificationId: number): Promise<string | null> {
  const { data: claims } = await (await createClient()).auth.getClaims();
  if (claims?.claims?.sub) return null;
  const admin = createAdminClient();
  const { data: n } = await admin.from("notifications").select("user_id").eq("id", notificationId).maybeSingle();
  if (!n) return null;
  const { data: profile } = await admin.from("profiles").select("email_only").eq("id", n.user_id).maybeSingle();
  return profile?.email_only === true ? n.user_id : null;
}

/** Oferta en el momento: a piece seen or clicked, for the alert's owner. Never throws. */
async function offerEvent(userId: string, action: "viewed" | "clicked", piece: InMomentPiece, notificationId: number) {
  const { error } = await createAdminClient().from("events").insert({
    user_id: userId, name: IN_MOMENT_EVENTS[action], props: { piece, notification_id: notificationId },
  });
  if (error) console.error(`${IN_MOMENT_EVENTS[action]} not recorded:`, error.message);
}

async function ownerOf(notificationId: number): Promise<string | null> {
  const { data } = await createAdminClient().from("notifications").select("user_id").eq("id", notificationId).maybeSingle();
  return data?.user_id ?? null;
}

/**
 * Whose ad identity this click is (lib/ad-identity.ts): the alert's owner,
 * unless this browser is signed in as somebody else (a forwarded alert).
 */
async function clickerIsOwner(notificationId: number): Promise<string | null> {
  const owner = await ownerOf(notificationId);
  if (!owner) return null;
  const { data } = await (await createClient()).auth.getClaims();
  const session = data?.claims?.sub;
  return !session || session === owner ? owner : null;
}

/**
 * Oferta en el momento, pieza B (app_config.in_moment_offer.interstitial):
 * instead of the source, a public page with the car and two buttons, both
 * back through /r/<id>: «Ver en <fuente>» (to=listing, the click out) and the
 * pass (to=pass). Null when the piece doesn't apply (switch off, a paid plan,
 * a failed read): the click then goes to the source, as before. Only for a
 * counted GET: HEAD and link previews keep going to the source, unrecorded.
 */
async function interstitial(userId: string, notificationId: number, row: Row, listingId: number | null) {
  if ((await webConfig()).inMomentOffer?.interstitial !== true) return null;
  const admin = createAdminClient();
  const [{ data: raw, error }, { data: n }, { data: listing }] = await Promise.all([
    admin.rpc("in_moment_offer", { p_user: userId, p_piece: "interstitial" }),
    admin.from("notifications").select("kind, payload").eq("id", notificationId).maybeSingle(),
    admin.from("listings").select("source, sources(name)").eq("id", row.listing_id).maybeSingle(),
  ]);
  const offer = error ? null : parseInMomentOffer(raw);
  const car = offer && n ? interstitialCar(n.kind, n.payload, row.listing_id) : null;
  if (!offer || !car) return null;
  await offerEvent(userId, "viewed", "interstitial", notificationId);
  const item = listingId != null ? `&l=${listingId}` : "";
  const source = listing?.source === "directo" ? null : (listing?.sources?.name ?? listing?.source ?? null);
  const html = interstitialHtml({
    car, source, offer,
    exitHref: `/r/${notificationId}?to=listing${item}`,
    passHref: `/r/${notificationId}?to=pass&p=interstitial${item}`,
  });
  return new NextResponse(html, {
    status: 200,
    headers: {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "no-store",
      "Referrer-Policy": "no-referrer",
      "X-Robots-Tag": "noindex, nofollow",
      "Content-Security-Policy": "default-src 'none'; img-src https:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    },
  });
}

const GONE = "Esta alerta no existe o ya no está disponible.";

function redirect(request: NextRequest, to: ClickTarget, row: Row, notificationId: number, status: 302 | 303) {
  const response = NextResponse.redirect(new URL(destination(to, row, notificationId), requestOrigin(request)), status);
  response.headers.set("Cache-Control", "no-store");
  response.headers.set("Referrer-Policy", "no-referrer");
  return response;
}

async function handle(request: NextRequest, notificationId: string, count: boolean) {
  const click = parseClick(notificationId, request.nextUrl.searchParams);
  if (!click) return new NextResponse("Link inválido", { status: 404 });
  const row = count
    ? await track(click.notificationId, click.to, click.listingId)
    : await peek(click.notificationId, click.listingId);
  if (!row) return new NextResponse(GONE, { status: 404 });
  if (count) rememberAdIdentity(() => clickerIsOwner(click.notificationId));
  if (click.to === "pass") {
    // Oferta en el momento: the email's or the interstitial's pass button.
    const owner = count && "piece" in click ? await ownerOf(click.notificationId) : null;
    if (owner && "piece" in click) await offerEvent(owner, "clicked", click.piece, click.notificationId);
    return redirect(request, "pass", row, click.notificationId, 302);
  }
  if (click.to === "detail") {
    const owner = await signedOutEmailOnlyOwner(click.notificationId);
    if (owner) {
      const page = count ? await interstitial(owner, click.notificationId, row, click.listingId) : null;
      return page ?? redirect(request, "listing", row, click.notificationId, 302);
    }
  }
  return redirect(request, click.to, row, click.notificationId, 302);
}

export async function GET(request: NextRequest, ctx: RouteContext<"/r/[notificationId]">) {
  const { notificationId } = await ctx.params;
  return handle(request, notificationId, !isPreview(request.headers.get("user-agent")));
}

export async function HEAD(request: NextRequest, ctx: RouteContext<"/r/[notificationId]">) {
  const { notificationId } = await ctx.params;
  return handle(request, notificationId, false);
}

/** Compatibility for already-open legacy pages: navigate without creating a session. */
export async function POST(request: NextRequest, ctx: RouteContext<"/r/[notificationId]">) {
  if (request.headers.get("origin") !== requestOrigin(request)) return new NextResponse("Solicitud inválida", { status: 403 });
  const { notificationId } = await ctx.params;
  const click = parseClick(notificationId, request.nextUrl.searchParams);
  if (!click || click.to !== "detail") return new NextResponse("Link inválido", { status: 404 });
  const row = await peek(click.notificationId, click.listingId);
  if (!row) return new NextResponse(GONE, { status: 404 });
  const to = await signedOutEmailOnly(click.notificationId) ? "listing" : "detail";
  return redirect(request, to, row, click.notificationId, 303);
}
