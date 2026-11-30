import { Car, MapPin, Star } from "lucide-react";
import Link from "next/link";

import { BODY_TYPE, MARGIN_TEASER, SELLER_UNKNOWN, isBodyType } from "@/lib/copy";
import { ageLine, firstImage, km, money, vehicle } from "@/lib/format";
import { colorLine } from "@/lib/listing-color";
import { type ListOrigin, listingHref } from "@/lib/list-position";
import { OTHER_VERSION } from "@/lib/other-version";
import { cardTrackLine, type PriceTrack } from "@/lib/price-track";
import type { MatchCard } from "@/lib/types";
import { cn } from "@/lib/utils";

import { LevelBadge, StatusBadge } from "./badges";
import { DealerBadge } from "./dealer-badge";
import { ProBadge } from "./pro-locked";

/** The ruled list the rows below sit in: one column, two from `lg`. */
export const LISTING_ROWS = "grid grid-cols-1 border-t-2 border-foreground lg:grid-cols-2 lg:gap-x-10";

/**
 * A result row (§29), a dashboard opportunity (§28) or a saved listing (§30):
 * a line of the guide, price first, the score marked on the right.
 */
export function ListingCard({
  card,
  showProfile = false,
  footer,
  track,
  costLine,
  priceWhyLine,
  marginLine,
  marginTeaser = false,
  colorWanted = false,
  dealerName,
  listOrigin,
  otherVersion = false,
}: {
  card: Pick<
    MatchCard,
    | "listing_id"
    | "make"
    | "model"
    | "trim"
    | "year"
    | "title"
    | "price"
    | "currency"
    | "mileage_km"
    | "location_text"
    | "published_at"
    | "first_seen_at"
    | "images"
    | "level"
    | "score"
    | "status"
    | "saved"
    | "profile_name"
    | "listing_status"
    | "probable_repost_of"
  > &
    Partial<Pick<MatchCard, "price_kind" | "financing_offered" | "price_usd" | "body_type" | "price_source" | "seller_unknown" | "color" | "color_method" | "dealer_name">>;
  /** Agencias: the «Agencia» chip's name when the card's row doesn't carry match_cards.dealer_name (/app/saved reads dealer_badges). */
  dealerName?: string | null;
  showProfile?: boolean;
  footer?: React.ReactNode;
  /** PAR-03: the listing's drops since we first saw it (listing_price_tracks); a line only with a net drop of the price shown. */
  track?: PriceTrack | null;
  /** PAR-01: the total cost estimate's header (lib/cost-estimate-data.ts costLinesFor), only with the plan's flag. */
  costLine?: string | null;
  /** «¿Por qué a este precio?»: the gap and what the ad says (lib/price-why-server.ts priceWhyLinesFor), with app_config.price_why.card. */
  priceWhyLine?: string | null;
  /** PRO-02: the estimated dealer margin's short card line (lib/margin-data.ts marginLinesFor), only for Pro. */
  marginLine?: string | null;
  /** Juan, 02/11: without Pro, Pro would show a margin here (marginTeasersFor): the line, unreadable. */
  marginTeaser?: boolean;
  /** The card's search filters by color (filters.colors): a listing without one says «Color sin confirmar». */
  colorWanted?: boolean;
  /** Valor justo §6.3: the search, order, tab and place, only from a search's results list (src, ord, flt, pos on the link). */
  listOrigin?: ListOrigin | null;
  /** Trim blando: the car is another version than the one the search names (matches.score_breakdown.trim_cap): a short tag. */
  otherVersion?: boolean;
}) {
  const image = firstImage(card.images);
  const name = vehicle(card);
  const gone = card.listing_status === "gone";
  const mileage = km(card.mileage_km);
  const drops = cardTrackLine(track, card);
  const color = colorLine(card.color, card.color_method, colorWanted);
  const dealer = dealerName ?? card.dealer_name ?? null;

  return (
    <article
      data-testid="listing-card"
      className="group relative grid grid-cols-[88px_minmax(0,1fr)] gap-x-4 gap-y-1 border-b py-3.5 hover:bg-[linear-gradient(90deg,transparent,var(--muted)_6%,var(--muted)_94%,transparent)] sm:grid-cols-[96px_minmax(0,1fr)_auto]"
    >
      <div className="relative row-span-3 h-16 w-full overflow-hidden rounded bg-muted sm:h-[66px]">
        {image ? (
          // eslint-disable-next-line @next/next/no-img-element -- listing photos live on each source's CDN
          <img src={image} alt="" loading="lazy" referrerPolicy="no-referrer" className="size-full object-cover" />
        ) : (
          <Car className="absolute inset-0 m-auto size-7 text-faint" aria-hidden />
        )}
      </div>

      <h3 className="min-w-0 text-base leading-snug font-bold">
        <Link href={listingHref(card.listing_id, listOrigin)} className="after:absolute after:inset-0 group-hover:underline">
          {name}
        </Link>
        {otherVersion ? (
          <span data-testid="card-other-version" className="relative -top-0.5 ml-2 rounded bg-muted px-1.5 py-0.5 text-[11px] font-semibold whitespace-nowrap [font-stretch:100%] text-muted-foreground">
            {OTHER_VERSION}
          </span>
        ) : null}
      </h3>

      {/* Flex so the price, its USD equivalent and the badge wrap on a phone instead of overflowing. */}
      <p className="type-figure flex min-w-0 flex-wrap items-baseline gap-x-1.5 text-lg leading-tight">
        <span>{money(card.price, card.currency)}</span>
        {card.price_kind === "cash" && card.price != null ? (
          <span className="text-[13px] font-normal [font-stretch:100%] text-muted-foreground">de contado</span>
        ) : null}
        {card.currency === "ARS" && card.price_usd ? (
          <span className="text-[13px] font-normal whitespace-nowrap [font-stretch:100%] text-muted-foreground">
            ≈ {money(card.price_usd, "USD")}
          </span>
        ) : null}
        {dealer ? <DealerBadge name={dealer} className="relative -top-0.5 [font-stretch:100%]" /> : null}
        {card.financing_offered ? (
          <span className="relative -top-0.5 rounded bg-muted px-1.5 py-0.5 text-[11px] font-semibold whitespace-nowrap [font-stretch:100%] text-muted-foreground">
            Financiable
          </span>
        ) : null}
      </p>

      {costLine ? (
        <p data-testid="cost-estimate-line" className="col-start-2 min-w-0 text-[13px] break-words text-muted-foreground">
          {costLine}
        </p>
      ) : null}

      {priceWhyLine ? (
        <p data-testid="price-why-line" className="col-start-2 min-w-0 text-[13px] break-words text-muted-foreground">
          {priceWhyLine}
        </p>
      ) : null}

      {marginLine ? (
        <p data-testid="margin-line" className="col-start-2 min-w-0 text-[13px] break-words text-muted-foreground">
          {marginLine}
        </p>
      ) : marginTeaser ? (
        <p data-testid="margin-teaser-line" className="col-start-2 flex min-w-0 flex-wrap items-center gap-x-1.5 text-[13px] text-muted-foreground">
          <span>
            {MARGIN_TEASER.label}:<span className="sr-only"> {MARGIN_TEASER.hidden}</span>
          </span>
          {/* One piece, so a narrow card wraps it whole instead of leaving the badge alone. */}
          <span aria-hidden className="inline-flex items-center gap-1.5">
            <span className="blur-[4px] select-none">{MARGIN_TEASER.cardFigure}</span>
            <ProBadge />
          </span>
        </p>
      ) : null}

      {/* col-start-2: with a cost line this is the grid's fourth row, past the photo's row-span-3. */}
      <p data-testid="card-meta" className="col-start-2 flex min-w-0 flex-wrap gap-x-3.5 text-[13px] text-muted-foreground">
        {mileage ? <span>{mileage}</span> : null}
        {isBodyType(card.body_type) ? <span>{BODY_TYPE[card.body_type]}</span> : null}
        {color ? <span data-testid="card-color">{color}</span> : null}
        {/* PRO-01, option C: the strict seller filter let it through without a known seller. */}
        {card.seller_unknown ? <span data-testid="card-seller-unknown">{SELLER_UNKNOWN}</span> : null}
        {card.location_text ? (
          <span className="inline-flex min-w-0 items-center gap-1">
            <MapPin className="size-3 shrink-0" aria-hidden />
            <span className="truncate">{card.location_text}</span>
          </span>
        ) : null}
      </p>

      <div className="col-start-2 flex flex-wrap items-center gap-x-2.5 gap-y-1.5 pt-1 sm:col-start-3 sm:row-span-3 sm:row-start-1 sm:flex-col sm:items-end sm:pt-0 sm:text-right">
        {!gone ? <LevelBadge level={card.level} score={card.score} long className="max-sm:flex-row max-sm:items-baseline max-sm:gap-2" /> : null}
        <div className="flex flex-wrap items-center gap-1.5 sm:justify-end">
          {card.saved ? (
            <span className="inline-flex items-center gap-1 text-xs font-semibold">
              <Star className="size-3.5 fill-current" aria-hidden /> Guardado
            </span>
          ) : null}
          {!gone ? <StatusBadge status={card.status} /> : null}
        </div>
        <p className="flex flex-wrap gap-x-2 text-xs text-muted-foreground sm:flex-col sm:items-end">
          {gone ? <span className="font-medium text-destructive">Ya no está disponible</span> : null}
          {card.probable_repost_of ? <span>Re-publicado</span> : null}
          <span>{ageLine(card)}</span>
          {showProfile && card.profile_name ? <span>«{card.profile_name}»</span> : null}
        </p>
      </div>

      {drops ? (
        <p data-testid="card-price-track" className="col-span-full min-w-0 text-[13px] break-words text-muted-foreground sm:col-start-2">
          {drops}
        </p>
      ) : null}

      {footer ? <div className={cn("col-span-full sm:col-start-2")}>{footer}</div> : null}
    </article>
  );
}
