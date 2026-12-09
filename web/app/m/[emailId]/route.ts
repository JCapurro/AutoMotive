import { type NextRequest, NextResponse } from "next/server";

import { rememberAdIdentity } from "@/lib/ad-identity";
import { lifecycleEmailId, lifecycleTarget } from "@/lib/lifecycle-click";
import { requestOrigin } from "@/lib/origin";
import { createAdminClient } from "@/lib/supabase/admin";
import { createClient } from "@/lib/supabase/server";
import { isPreview } from "@/lib/tracking";

// Clicks must hit the database every time.
export const dynamic = "force-dynamic";

/** Records the click (service role: the link may be opened before signing in); returns the target. */
async function track(id: number): Promise<string | null> {
  const { data, error } = await createAdminClient().rpc("track_lifecycle_click", { p_id: id });
  if (error) throw new Error(`track_lifecycle_click: ${error.message}`);
  return data ?? null;
}

/** Where the button leads, without recording anything (HEAD, link previews). */
async function peek(id: number): Promise<string | null> {
  const { data } = await createAdminClient()
    .from("lifecycle_emails")
    .select("target")
    .eq("id", id)
    .eq("status", "sent")
    .maybeSingle();
  return data?.target ?? null;
}

const GONE = "Este link no existe o ya no está disponible.";

function redirect(request: NextRequest, target: string, status: 302 | 303) {
  const response = NextResponse.redirect(new URL(target, requestOrigin(request)), status);
  response.headers.set("Cache-Control", "no-store");
  response.headers.set("Referrer-Policy", "no-referrer");
  return response;
}

/**
 * Email buttons only navigate. Private pages use normal authentication,
 * including for previously sent links that still carry a signature.
 */
async function handle(request: NextRequest, emailId: string, count: boolean) {
  const id = lifecycleEmailId(emailId);
  const target = lifecycleTarget(id == null ? null : count ? await track(id) : await peek(id));
  if (id == null || !target) return new NextResponse(GONE, { status: 404 });
  if (count) rememberAdIdentity(() => clickerIsOwner(id));
  return redirect(request, target, 302);
}

/** Whose ad identity this click is (lib/ad-identity.ts): the email's owner, unless another account is signed in here. */
async function clickerIsOwner(id: number): Promise<string | null> {
  const { data } = await createAdminClient().from("lifecycle_emails").select("user_id").eq("id", id).maybeSingle();
  const owner = data?.user_id ?? null;
  if (!owner) return null;
  const { data: claims } = await (await createClient()).auth.getClaims();
  const session = claims?.claims?.sub;
  return !session || session === owner ? owner : null;
}

export async function GET(request: NextRequest, ctx: RouteContext<"/m/[emailId]">) {
  const { emailId } = await ctx.params;
  return handle(request, emailId, !isPreview(request.headers.get("user-agent")));
}

export async function HEAD(request: NextRequest, ctx: RouteContext<"/m/[emailId]">) {
  const { emailId } = await ctx.params;
  return handle(request, emailId, false);
}

/** Compatibility for already-open legacy pages: navigate without creating a session. */
export async function POST(request: NextRequest, ctx: RouteContext<"/m/[emailId]">) {
  if (request.headers.get("origin") !== requestOrigin(request)) return new NextResponse("Solicitud inválida", { status: 403 });
  const { emailId } = await ctx.params;
  const id = lifecycleEmailId(emailId);
  const target = lifecycleTarget(id == null ? null : await peek(id));
  if (id == null || !target) return new NextResponse(GONE, { status: 404 });
  return redirect(request, target, 303);
}
