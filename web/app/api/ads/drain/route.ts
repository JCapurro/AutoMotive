import { drainAdConversions } from "@/lib/ad-conversions";
import { sameSecret } from "@/lib/mercadopago";

/**
 * Sends the queued server events to Meta, X and GA4 (lib/ad-conversions.ts).
 * The worker calls it every minute while rows are due (Vercel Hobby has no
 * per-minute cron); `Authorization: Bearer <ADS_DRAIN_SECRET>`, the same
 * value in Vercel and in the VPS .env. Without the secret it doesn't exist.
 */
export const runtime = "nodejs";
export const dynamic = "force-dynamic";
export const maxDuration = 60;

export async function POST(request: Request) {
  const secret = process.env.ADS_DRAIN_SECRET ?? "";
  if (secret.length < 32) return new Response(null, { status: 404 });
  if (!sameSecret(request.headers.get("authorization") ?? "", `Bearer ${secret}`)) return new Response(null, { status: 401 });
  try {
    return Response.json(await drainAdConversions({ budgetMs: 40_000 }));
  } catch (error) {
    console.error("ads drain failed:", error instanceof Error ? error.message : "unknown");
    return new Response(null, { status: 503 });
  }
}
