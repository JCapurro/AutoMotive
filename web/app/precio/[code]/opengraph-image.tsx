import { webConfig } from "@/lib/config";
import { money, vehicle } from "@/lib/format";
import { guideOgImage, OG_SIZE } from "@/lib/og-guide";
import { PRICE_CHECK_COPY, priceCheckSummary } from "@/lib/price-check";
import { priceCheckData } from "@/lib/price-check-server";

export const alt = "¿Está bien de precio? Un auto usado contra autos parecidos, en eseauto.com.ar";
export const size = OG_SIZE;
export const contentType = "image/png";
// Like the page: the switch and the price change at any time.
export const dynamic = "force-dynamic";

/** The car, its published price and the gap in PRICE_GAP's words; no photo. An unknown code gets the generic card. */
export default async function Image({ params }: { params: Promise<{ code: string }> }) {
  const { code } = await params;
  const data = await priceCheckData(code).catch(() => null);
  if (!data) return guideOgImage({ eyebrow: PRICE_CHECK_COPY.eyebrow, title: "Autos usados en eseauto.com.ar", line: PRICE_CHECK_COPY.ogLine });
  const { listing } = data;
  const cfg = await webConfig();
  const price = listing.price != null ? money(listing.price, listing.currency) : null;
  return guideOgImage({
    eyebrow: PRICE_CHECK_COPY.eyebrow,
    title: [vehicle(listing), price].filter(Boolean).join(" · "),
    line: priceCheckSummary(listing, data.comparables, cfg.minComparables, cfg.priceCheck.maxGapPct) ?? PRICE_CHECK_COPY.ogLine,
  });
}
