import { AlertTriangle, ArrowLeft, Ban, CircleCheck, CircleHelp, CircleMinus } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { CostEstimate } from "@/components/app/cost-estimate";
import { DealerBadge } from "@/components/app/dealer-badge";
import { DealerContact } from "@/components/app/dealer-contact";
import { InMomentCard } from "@/components/app/in-moment-card";
import { MarginEstimate, MarginTeaser } from "@/components/app/margin-estimate";
import { ListingActions } from "@/components/app/listing-actions";
import { ListingGallery } from "@/components/app/listing-gallery";
import { ListingTracking } from "@/components/app/listing-tracking";
import { DescriptionPriceContext, SellerDescription } from "@/components/app/description-insights";
import { PriceWhyBlock } from "@/components/app/price-why";
import { dollarDrift, priceWhy } from "@/lib/price-why";
import { priceWhyEffects } from "@/lib/price-why-server";
import { type PricePoint, PriceChange, PriceHistory } from "@/components/app/price-history";
import { PriceHistoryDetails } from "@/components/app/price-history-details";
import { RedFlagList } from "@/components/app/red-flag-list";
import { RiskChecklist } from "@/components/app/risk-checklist";
import { SellerQuestions } from "@/components/app/seller-questions";
import { SellIntentLine } from "@/components/app/sell-intent-line";
import { ViewTracker } from "@/components/app/view-tracker";
import { PhoneAsk } from "@/components/app/phone-ask";
import { requireUser } from "@/lib/auth";
import { type WebConfig, webConfig } from "@/lib/config";
import { costEstimateFor } from "@/lib/cost-estimate-data";
import { confirmedAgoText } from "@/lib/dealer-contact";
import { hiddenReasonText } from "@/lib/dealer-insights";
import { dealerCard } from "@/lib/dealer-server";
import { formatArPhone } from "@/lib/phone";
import { parseInMomentOffer } from "@/lib/in-moment-offer";
import { createAdminClient } from "@/lib/supabase/admin";
import { fetchMatchMargins, marginAccess, marginTeasersFor } from "@/lib/margin-data";
import {
  BASE_SELLER_QUESTIONS,
  BODY_TYPE,
  COMPONENT,
  COMPONENTS,
  FUEL,
  type InteractionStatus,
  isBodyType,
  LEVEL,
  type Level,
  lintContactTemplate,
  PRICE_TRACK,
  TRANSMISSION,
} from "@/lib/copy";
import { ageLine, daysSince, imageUrls, km, money, number, pct, vehicle } from "@/lib/format";
import { fetchPriceTracks, summaryLine, trackingNote } from "@/lib/price-track";
import { financingOffered, financingTerms, isCashPrice, publishedIsPartial, publishedKind } from "@/lib/price";
import { priceGap, priceGapLine } from "@/lib/price-gap";
import { colorLine, colorMethodOf, wantsColor } from "@/lib/listing-color";
import { parseListOrigin } from "@/lib/list-position";
import { linkedListingIds, sortFlags } from "@/lib/red-flags";
import { emphasize, RISK_HINT, RISK_TITLE } from "@/lib/risk-checklist";
import { sellerFact, strictSellerFilterOn } from "@/lib/seller";
import { showFichaQuestion } from "@/lib/sell-intent";
import { hasAnswered } from "@/lib/sell-intent-server";
import { contactSubject, renderContactMessage } from "@/lib/contact-message";
import { GUIDE_COPY, guideForListing, guideName, guidePath } from "@/lib/guides";
import { type GuideIndexEntry, publishedGuideIndex } from "@/lib/guides-data";
import { createClient } from "@/lib/supabase/server";
import type { Component, Listing, PriceRef, Reason, RedFlag } from "@/lib/types";
import { cn } from "@/lib/utils";
import { orderReasons, reasonText } from "@/lib/why";

export const metadata: Metadata = { title: "Publicación" };

type Supabase = Awaited<ReturnType<typeof createClient>>;
type Similar = { id: number; name: string; mileage: string | null; source: string; usd: number };

function escapeLike(value: string): string {
  return value.replace(/[\\%_]/g, (c) => `\\${c}`);
}

/** PRO-01: vehicle_catalog's spelling of the listing's model (rows_for_scoring's join), or null. */
async function catalogModelOf(supabase: Awaited<ReturnType<typeof createClient>>, listing: Pick<Listing, "make" | "model">): Promise<string | null> {
  if (!listing.make || !listing.model) return null;
  const { data } = await supabase.from("vehicle_catalog").select("model")
    .ilike("make", escapeLike(listing.make)).ilike("model", escapeLike(listing.model)).is("trim", null).limit(1).maybeSingle();
  return data?.model ?? null;
}

/** PAR-04: the published models (one anon read); a failed read only drops the guide link. */
async function guideIndexOrEmpty(): Promise<GuideIndexEntry[]> {
  try {
    return await publishedGuideIndex();
  } catch (error) {
    console.error("listing page: published guides", error);
    return [];
  }
}

/** app_config.in_moment_offer.detail_card for this account (public.in_moment_offer); null on any failure. */
async function inMomentCardOffer(userId: string) {
  const { data, error } = await createAdminClient().rpc("in_moment_offer", { p_user: userId, p_piece: "detail_card" });
  return error ? null : parseInMomentOffer(data);
}

export default async function ListingPage({ params, searchParams }: PageProps<"/app/listings/[id]">) {
  const user = await requireUser();
  const { id } = await params;
  if (!/^\d+$/.test(id)) notFound();
  const listingId = Number(id);
  const query = await searchParams;
  const n = typeof query.n === "string" && /^\d+$/.test(query.n) ? Number(query.n) : null;
  // Valor justo §6.3: src, ord, flt and pos from a results list's card; markSeen checks them again.
  const listOrigin = parseListOrigin(query);

  const supabase = await createClient();
  const [
    { data: listing },
    { data: matches },
    { data: interaction },
    { data: snapshots },
    { data: notification },
    cfg,
    tracks,
  ] = await Promise.all([
    supabase.from("listings").select("*, sources(name)").eq("id", listingId).maybeSingle(),
    supabase
      .from("matches")
      .select(
        "id, search_profile_id, score, level, score_breakdown, match_reasons, price_ref, red_flags, seller_questions, contact_questions, search_profiles(id, name, filters)",
      )
      .eq("listing_id", listingId)
      .order("score", { ascending: false }),
    supabase.from("user_listing_interactions").select("status, saved, rejection_reason").eq("listing_id", listingId).maybeSingle(),
    supabase
      .from("listing_snapshots")
      .select("observed_at, price, currency, price_usd, change_kind")
      .eq("listing_id", listingId)
      .order("observed_at"),
    n ? supabase.from("notifications").select("id").eq("id", n).maybeSingle() : Promise.resolve({ data: null }),
    webConfig(),
    // PAR-03: the drops as listing_price_tracks counts them (the one definition, shared with the emails).
    fetchPriceTracks((fn, args) => supabase.rpc(fn, args), [listingId]),
  ]);
  if (!listing) notFound();

  // Agencias: only a dealer's car or a 'directo' one reads its card (a common listing makes no new call).
  const isDirecto = listing.source === "directo";
  const dealer = listing.dealer_id != null || isDirecto ? await dealerCard(listingId) : null;
  // A 'directo' car that doesn't reach buyers (unconfirmed, reserved, channel off…) has no page, except for its agency.
  if (isDirecto && !dealer?.viewerIsMember && (!dealer || dealer.hiddenReason !== null || !dealer.badge)) notFound();
  const dealerPhone = dealer?.canRequest
    ? await supabase.from("profiles").select("phone").eq("id", user.id).maybeSingle().then(({ data }) => data?.phone ?? null)
    : null;

  const best = matches?.[0] ?? null;
  const gone = listing.status === "gone";
  const others = (matches ?? []).slice(1);
  const reasons = (best?.match_reasons ?? {}) as Record<string, Reason>;
  const breakdown = (best?.score_breakdown ?? {}) as Record<string, Component | string>;
  const priceRef = (best?.price_ref ?? null) as PriceRef | null;
  const flags = sortFlags((best?.red_flags ?? []) as RedFlag[]);
  const status = (interaction?.status ?? "new") as InteractionStatus;
  const fromAlert = notification?.id ?? null;
  const outboundHref = fromAlert ? `/r/${fromAlert}?to=listing` : `/app/listings/${listingId}/out`;
  const dealerConfirmed = dealer?.badge && dealer.isDirecto ? confirmedAgoText(dealer.confirmedAt) : null;
  const images = imageUrls(listing.images);
  const name = vehicle(listing);
  const sourceName = listing.sources?.name ?? listing.source;
  const history = priceHistory(snapshots ?? []);
  const track = tracks.get(listingId) ?? null;
  const summary = summaryLine(track);
  const trackNote = trackingNote(listing, track?.first_at ?? snapshots?.[0]?.observed_at);
  // A down payment or an installment that moved is no price history (PAR-03).
  const showHistory = history.length >= 2 && !publishedIsPartial(listing);
  const linked = linkedListingIds(flags);
  const [similar, cost, ownProfile, catalogModel, margins, marginTeaser, present, sellAnswered, guideIndex, offer] = await Promise.all([
    gone ? Promise.resolve([]) : similarListings(supabase, listing, priceRef),
    // PAR-01: with the plan's total_cost flag, the jurisdiction of the best match's search.
    gone ? Promise.resolve(null) : costEstimateFor(supabase, user.id, listing, best?.search_profile_id ?? null),
    // PRO-01: the user's template (linted again by renderContactMessage) and the catalog's model, never the title.
    supabase.from("profiles").select("contact_template, seller_filter_access").eq("id", user.id).maybeSingle().then(({ data }) => data),
    catalogModelOf(supabase, listing),
    // PRO-02: the best match's estimated dealer margin, only for Pro (my_match_margins is empty otherwise).
    gone || !best ? Promise.resolve(new Map()) : fetchMatchMargins((fn, args) => supabase.rpc(fn, args), [best.id]),
    // Juan, 02/11: without Pro, only whether Pro would see one here; the block is then a blurred placeholder.
    gone || !best
      ? Promise.resolve(false)
      : marginAccess(supabase)
          .then((access) => marginTeasersFor(user.id, access, [{ listing_id: listingId, match_id: best.id }]))
          .then((ids) => ids.has(listingId)),
    // PAR-02 resto: which listings the duplicate links point to are still in the base (one query).
    linked.length
      ? supabase.from("listings").select("id").in("id", linked).then(({ data }) => new Set((data ?? []).map((r) => r.id)))
      : Promise.resolve(new Set<number>()),
    // PAR-05, Prueba B: the question line only until the account answers (and only with an email, never anonymous).
    showFichaQuestion(cfg.sellIntent, user, false) ? hasAnswered(user.id) : Promise.resolve(true),
    // PAR-04: whether the listing's make and catalog model have a published guide.
    guideIndexOrEmpty(),
    // Oferta en el momento, pieza C: from an alert of this account (RLS read it), once a day, free plan only.
    fromAlert && cfg.inMomentOffer?.detail_card === true ? inMomentCardOffer(user.id) : Promise.resolve(null),
  ]);
  // The worker's match (guides.pick): the catalog's model, else the listing's own.
  const guide = guideForListing(guideIndex, listing.make, catalogModel ?? listing.model);
  const margin = best ? (margins.get(best.id) ?? null) : null;
  const contactTemplate = ownProfile?.contact_template ?? null;
  // PRO-01, option C: «vendedor sin dato» only while the best match's search has the strict filter.
  const strictOn = strictSellerFilterOn(best?.search_profiles?.filters, ownProfile?.seller_filter_access);
  const contact = {
    message: renderContactMessage(contactTemplate, catalogModel, listing.year, best?.contact_questions ?? null),
    subject: contactSubject(catalogModel, listing.year),
    custom: lintContactTemplate(contactTemplate).value != null,
    outboundHref,
  };
  const back = best ? `/app/searches/${best.search_profile_id}` : "/app";

  const cautious = flags.some((f) => f.id === "much_cheaper") || breakdown.guard === "suspicious";
  const gap = gone ? null : priceGap(listing, priceRef, cfg.minComparables);
  const gapLine = gap ? priceGapLine(gap) : null;
  // «¿Por qué a este precio?» (app_config.price_why.detail): in place of «Qué puede influir en el precio».
  const why = cfg.priceWhy?.detail === true && !gone
    ? priceWhy({
        listing,
        gap,
        effects: await priceWhyEffects(),
        questions: best?.contact_questions ?? null,
        dollar: dollarDrift(listing, snapshots ?? []),
        track,
      })
    : null;
  const scored = best != null && !gone;
  // docs/PLAN_FILTRO_COLOR.md: listings.color and how it was decided (attributes._color).
  const color = colorLine(
    listing.color,
    colorMethodOf(listing.attributes),
    wantsColor(best?.search_profiles?.filters) || reasons.color != null,
  );

  return (
    <div className="max-lg:pb-20">
      <ViewTracker listingId={listingId} notificationId={fromAlert} origin={listOrigin} />
      <Link href={back} className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground hover:underline">
        <ArrowLeft className="size-4" aria-hidden /> {best?.search_profiles?.name ?? "Inicio"}
      </Link>

      {offer && fromAlert ? <InMomentCard offer={offer} notificationId={fromAlert} /> : null}

      {dealer?.viewerIsMember ? (
        <p role="status" data-testid="dealer-preview" className="mt-4 rounded-lg bg-muted p-4 text-[15px]">
          <b className="font-semibold">Así lo ven los compradores.</b> {hiddenReasonText(dealer.hiddenReason, cfg.dealerProgram.manualConfirmDays)}
        </p>
      ) : null}

      {gone ? (
        <p role="status" className="mt-4 flex items-start gap-2.5 rounded-lg bg-muted p-4 text-[15px]">
          <Ban className="mt-0.5 size-4 shrink-0 text-destructive" aria-hidden />
          Esta publicación ya no está disponible. Conservamos sus datos y precios como referencia histórica.
        </p>
      ) : null}

      {/* Juan 02/11, option B: the decision panel sticks to the right from lg; on a phone it follows the gallery. */}
      <div className="mt-4 lg:grid lg:grid-cols-[minmax(0,1fr)_21rem] lg:grid-rows-[auto_auto_auto_1fr] lg:gap-x-10 xl:grid-cols-[minmax(0,1fr)_23rem] xl:gap-x-14">
        <header className="min-w-0 lg:col-start-1 lg:row-start-1">
          <h1 className="type-heading text-[1.9rem] leading-[1.05] md:text-[2.6rem]">{name}</h1>
          <p className="mt-2.5 flex flex-wrap gap-x-4.5 gap-y-1 text-sm text-muted-foreground">
            {dealer?.badge ? <DealerBadge name={dealer.dealerName} withName className="self-center" /> : null}
            {isDirecto ? null : (
              <span>
                En <b className="font-semibold text-foreground">{sourceName}</b>
              </span>
            )}
            {dealerConfirmed ? <span data-testid="dealer-confirmed">{dealerConfirmed}</span> : null}
            {isBodyType(listing.body_type) ? <span data-testid="body-type">{BODY_TYPE[listing.body_type]}</span> : null}
            {color ? <span data-testid="listing-color">{color}</span> : null}
            {listing.location_text ? <span>{listing.location_text}</span> : null}
            {ageLine(listing) ? <span>{ageLine(listing)}</span> : null}
            {listing.probable_repost_of ? <span>Re-publicada</span> : null}
          </p>
          {!listing.published_at && !showHistory ? (
            <p data-testid="detected-note" className="mt-1 text-[13px] text-muted-foreground">
              {PRICE_TRACK.detected}
            </p>
          ) : null}
        </header>

        <div className="min-w-0 lg:col-start-1 lg:row-start-2">
          <ListingGallery images={images} name={name} />
        </div>

        <aside
          aria-label="Precio y acciones"
          className="mt-6 min-w-0 rounded-lg border p-4 lg:sticky lg:top-20 lg:col-start-2 lg:row-span-4 lg:row-start-1 lg:mt-0 lg:max-h-[calc(100dvh-9.5rem)] lg:scroll-pb-36 lg:self-start lg:overflow-y-auto lg:p-5 lg:[scrollbar-width:thin]"
        >
          {/* On a phone the score sits right of the price; reversed only when there is one, or the price alone would hug the right. */}
          <div className={cn("flex items-start justify-between gap-4 lg:block", scored && "flex-row-reverse")}>
            {scored ? (
              <div className="flex shrink-0 items-center gap-3 max-lg:flex-col max-lg:items-end max-lg:gap-1 max-lg:text-right">
                <span data-testid="score" className="type-figure text-[30px] leading-none tracking-[-0.03em] lg:text-[44px]">
                  <span className={markFor(best.level)}>{best.score}</span>
                </span>
                <p className="text-[12px] leading-snug text-muted-foreground">
                  <b className="block text-sm font-bold text-foreground lg:text-base">{LEVEL[best.level].label}</b>
                  <span className="max-lg:sr-only">Opportunity Score de 0 a 100</span>
                </p>
              </div>
            ) : null}
            <div className={cn("min-w-0 break-words", scored && "lg:mt-4 lg:border-t lg:pt-4")}>
              <p className="text-[13px] text-muted-foreground">{isCashPrice(listing.description_facts) ? "Precio de contado" : "Precio publicado"}</p>
              <p className="type-figure mt-0.5 text-[26px] leading-tight lg:text-[32px]" data-testid="price">
                {money(listing.price, listing.currency)}
              </p>
              {listing.currency === "ARS" && listing.price_usd ? (
                <p className="text-[13px] text-muted-foreground">≈ {money(listing.price_usd, "USD")} al dólar del día</p>
              ) : null}
              {listing.price_source === "description" && listing.price_published != null ? (
                <p className="text-[13px] text-muted-foreground">
                  Publicado {money(listing.price_published, listing.price_published_currency)}
                  {publishedKind(listing.description_facts) ? ` (${publishedKind(listing.description_facts)})` : ""}: el precio sale
                  de la descripción
                </p>
              ) : null}
              {listing.price_partial ? <p className="text-[13px] text-destructive">Parece un anticipo o una cuota</p> : null}
              {financingOffered(listing.description_facts) ? (
                <p className="mt-1 text-[13px]" data-testid="financing">
                  También se puede financiar
                  {financingTerms(listing.description_facts) ? (
                    <span className="block text-muted-foreground">{financingTerms(listing.description_facts)}</span>
                  ) : null}
                </p>
              ) : null}
            </div>
          </div>

          {gap && gapLine ? (
            <p data-testid="price-gap" className="mt-3 text-[15px] leading-snug">
              {gapLine.gap ? <span className={gap.diff > 0 ? "mark" : "font-semibold"}>{gapLine.gap}</span> : null}
              {gapLine.rest}
            </p>
          ) : null}
          {gap && cautious && gap.diff > 0 ? (
            <p className="mt-1.5 grid grid-cols-[16px_1fr] gap-1.5 text-[13px] font-semibold text-warn">
              <AlertTriangle className="mt-0.5 size-3.5" aria-hidden />
              {LOW_PRICE}
            </p>
          ) : null}

          <CostEstimate listingId={listingId} view={cost} className="mt-3 border-t pt-3" />
          <MarginEstimate margin={margin} className="mt-3 border-t pt-3" />
          {marginTeaser ? <MarginTeaser className="mt-3 border-t pt-3" /> : null}

          {/* In a laptop's short window the panel scrolls: the actions stay pinned to its foot (its height leaves them in view on load too). */}
          <div className="lg:sticky lg:bottom-0 lg:z-10 lg:-mx-5 lg:mt-4 lg:border-t lg:bg-background lg:px-5 lg:pt-4 lg:pb-5">
            <ListingActions listingId={listingId} status={status} saved={interaction?.saved ?? false} outboundHref={isDirecto ? null : outboundHref} />
          </div>

          {dealer?.badge && dealer.dealerName && !gone && (dealer.canRequest || dealer.myLead) ? (
            <div className="mt-3 border-t pt-3">
              <DealerContact
                listingId={listingId}
                dealerId={dealer.dealerId}
                dealerName={dealer.dealerName}
                vehicle={[listing.make, listing.model, listing.year].filter(Boolean).join(" ") || name}
                phone={dealerPhone ? formatArPhone(dealerPhone) : null}
                canRequest={dealer.canRequest}
                existing={dealer.myLead ? { createdAt: dealer.myLead.createdAt } : null}
                whatsapp={dealer.whatsapp}
                notificationId={fromAlert}
              />
            </div>
          ) : null}

          <div className="mt-3 border-t pt-3 lg:mt-0 lg:border-t-0 lg:pt-0">
            <ListingTracking listingId={listingId} status={status} profileId={best?.search_profile_id ?? null} />
          </div>

          {showFichaQuestion(cfg.sellIntent, user, sellAnswered) ? <SellIntentLine listingId={listingId} className="mt-3 border-t pt-3" /> : null}
        </aside>

        <dl className="mt-6 grid grid-cols-2 gap-x-6 border-t-2 border-foreground sm:grid-cols-3 lg:col-start-1 lg:row-start-3 lg:mt-8">
          <Fact label="Kilometraje">{km(listing.mileage_km) ?? "No informado"}</Fact>
          <Fact label="Año">{listing.year ?? "No informado"}</Fact>
          <Fact label="Caja">{listing.transmission ? TRANSMISSION[listing.transmission] : "No informada"}</Fact>
          <Fact label="Combustible">{listing.fuel ? (FUEL[listing.fuel] ?? listing.fuel) : "No informado"}</Fact>
          <Fact label="Vendedor">
            {/* PRO-01, option C: «vendedor sin dato» when the best match's strict filter didn't know it. */}
            <span data-testid="seller-fact">{sellerFact(listing, reasons, strictOn)}</span>
          </Fact>
          <Fact label="Ubicación">
            {reasons.location?.result === "ok" ? reasons.location.detail : (listing.location_text ?? "No informada")}
          </Fact>
        </dl>

        <div className="mt-11 min-w-0 space-y-11 lg:col-start-1 lg:row-start-4">
          <Section title={gone ? "Precio de referencia" : "¿Está bien de precio?"}>
            {gone ? (
              <p className="mt-3 text-[15px] text-muted-foreground">
                El precio corresponde al último aviso que observamos. Es una referencia histórica, no una oferta disponible ni un precio de venta confirmado.
              </p>
            ) : (
              <PriceVerdict
                listing={listing}
                sourceName={sourceName}
                refs={priceRef}
                minN={cfg.minComparables}
                window={cfg.comparables}
                similar={similar}
                cautious={cautious}
              />
            )}
            {why && priceRef ? <PriceWhyBlock listingId={listingId} why={why} comparables={priceRef.n} /> : null}
            {!gone && cfg.priceWhy?.detail !== true ? <DescriptionPriceContext listing={listing} refs={priceRef} minN={cfg.minComparables} /> : null}
          </Section>

          {best && !gone ? (
            <Section
              title={`¿Por qué tiene ${best.score}?`}
              hint="El Opportunity Score va de 0 a 100: mientras más alto, mejor oportunidad para lo que buscás."
            >
              <ScoreInWords breakdown={breakdown} />
            </Section>
          ) : null}

          <SellerDescription listing={listing} />
          {best ? (
            <Section
              title="¿Por qué apareció?"
              hint={`Coincide con tu búsqueda «${best.search_profiles?.name}»${
                others.length ? ` (y con ${others.map((o) => `«${o.search_profiles?.name}»`).join(", ")})` : ""
              }.`}
            >
              <ul className="mt-2" data-testid="match-reasons">
                {orderReasons(reasons).map(([key, r]) => (
                  <ReasonRow key={key} name={key} reason={r} />
                ))}
              </ul>
            </Section>
          ) : null}

          <Section title="Conviene verificar" hint="Información que conviene confirmar. No indica un problema.">
            {flags.length ? (
              <RedFlagList listingId={listingId} flags={flags} present={present} />
            ) : (
              <p className="mt-3 text-sm text-muted-foreground">
                {listing.description || listing.enriched_at
                  ? "No encontramos nada puntual para verificar en esta publicación."
                  : "Todavía no leímos la descripción completa; las señales aparecen cuando la leamos."}
              </p>
            )}
          </Section>

          <Section title="¿Qué le pregunto al vendedor?" hint="Un mensaje con lo que falta saber, listo para copiar.">
            <div className="mt-3">
              <SellerQuestions listingId={listingId} text={best?.seller_questions ?? BASE_SELLER_QUESTIONS} contact={contact} />
            </div>
            {guide ? (
              <p className="mt-3 text-sm">
                <Link
                  href={guidePath(guide.slugMake, guide.slugModel)}
                  data-testid="listing-guide-link"
                  className="font-medium underline underline-offset-4 hover:text-foreground"
                >
                  {GUIDE_COPY.listingLink.replace("{name}", guideName(guide.make, guide.model))}
                </Link>
              </p>
            ) : null}
          </Section>

          {!gone && cfg.risk.checklistEnabled ? (
            <Section title={RISK_TITLE} hint={RISK_HINT}>
              <RiskChecklist listingId={listingId} title={name} config={cfg.risk} emphasized={emphasize(flags)} />
            </Section>
          ) : null}

          {showHistory ? (
            <Section title="Histórico de precios" hint="Cada cambio de precio publicado que detectamos.">
              <div className="mt-3 space-y-2">
                {summary ? (
                  <p data-testid="price-track-summary" className="text-[15px] font-semibold">
                    <span className="mark">{summary}</span>
                  </p>
                ) : (
                  <PriceChange points={history} />
                )}
                {trackNote ? (
                  <p data-testid="price-track-note" className="text-sm text-muted-foreground">
                    {trackNote}
                  </p>
                ) : null}
                <PriceHistoryDetails
                  listingId={listingId}
                  drops={track?.drops ?? 0}
                  days={daysSince(track?.first_at ?? history[0].at)}
                >
                  <PriceHistory points={history} />
                </PriceHistoryDetails>
              </div>
            </Section>
          ) : null}

          {listing.description ? (
            <details className="rounded-lg bg-muted p-4">
              <summary className="cursor-pointer text-sm font-semibold">Descripción de la publicación</summary>
              <p className="mt-3 text-sm whitespace-pre-line text-muted-foreground">{listing.description}</p>
            </details>
          ) : null}
        </div>
      </div>
      <PhoneAsk place="listing" className="mt-10" />
    </div>
  );
}

function markFor(level: Level) {
  return level === "high" ? "mark" : level === "good" ? "mark-under" : level === "low" ? "text-faint" : undefined;
}

function Section({ title, hint, children }: { title: string; hint?: string; children: React.ReactNode }) {
  return (
    <section>
      <h2 className="type-heading text-[21px] leading-tight">{title}</h2>
      {hint ? <p className="mt-1 text-sm text-muted-foreground">{hint}</p> : null}
      {children}
    </section>
  );
}

function Fact({ label, className, children }: { label: string; className?: string; children: React.ReactNode }) {
  return (
    <div className={cn("min-w-0 border-b py-3", className)}>
      <dt className="text-[13px] text-muted-foreground">{label}</dt>
      <dd className="mt-0.5 font-semibold break-words">{children}</dd>
    </div>
  );
}

/** ✅ versión buscada · ❔ caja no informada · ➖ preferencia que no se cumple (§23). */
function ReasonRow({ name, reason }: { name: string; reason: Reason }) {
  const { title, detail } = reasonText(name, reason);
  let Icon = CircleCheck;
  let tone = "text-ok";
  if (reason.result === "unknown") {
    Icon = CircleHelp;
    tone = "text-faint";
  } else if (reason.result === "fail") {
    Icon = CircleMinus;
    tone = "text-warn";
  }
  return (
    <li className="grid grid-cols-[20px_1fr] gap-2.5 border-b py-2.5 last:border-b-0" data-result={reason.result}>
      <Icon
        className={cn("mt-0.5 size-4.5", tone)}
        aria-label={reason.result === "ok" ? "Cumple" : reason.result === "unknown" ? "No informado" : "No cumple"}
      />
      <div className="min-w-0">
        <p className="font-semibold">
          {title}
          {reason.kind === "soft" ? <span className="ml-1 text-xs font-normal text-muted-foreground">(preferencia)</span> : null}
        </p>
        {detail ? <p className="text-sm text-muted-foreground">{detail}</p> : null}
      </div>
    </li>
  );
}

/** The warning of a much cheaper price (much_cheaper or the guard), in the decision panel and in «¿Está bien de precio?». */
const LOW_PRICE = "Un precio tan bajo puede tener una explicación.";

const SAME: Record<string, string> = {
  trim_transmission: " de la misma versión y caja",
  transmission: " con la misma caja",
  model: "",
};

/**
 * §19 in plain words: is the published price good? One sentence, the two
 * prices side by side and a few of the cars it was compared with — the
 * prudent terms ("mercado observado", "publicaciones comparables") stay.
 */
function PriceVerdict({
  listing,
  sourceName,
  refs,
  minN,
  window,
  similar,
  cautious,
}: {
  listing: Listing;
  sourceName: string;
  refs: PriceRef | null;
  minN: number;
  window: WebConfig["comparables"];
  similar: Similar[];
  cautious: boolean;
}) {
  const g = priceGap(listing, refs, minN);
  if (!g || !refs) {
    const usd = listing.price_usd;
    return (
      <div data-testid="price-analysis">
        <p className="mt-3 rounded-lg bg-muted p-4 text-[15px]">
          {listing.price_partial
            ? "El precio publicado parece un anticipo o una cuota, así que no lo comparamos con otros autos."
            : !usd
              ? "Todavía no pudimos pasar el precio publicado a dólares para compararlo."
              : !refs?.n
                ? "Todavía no encontramos autos parecidos para comparar el precio."
                : `Todavía no podemos decirlo: hay ${number(refs.n)} autos parecidos y necesitamos al menos ${minN} para comparar el precio publicado.`}
        </p>
      </div>
    );
  }

  const { usd, median, diff, gap, inLine } = g;
  const years = listing.year ? `, de ${listing.year - window.yearTol} a ${listing.year + window.yearTol}` : "";
  const mileage = listing.mileage_km ? " y con kilometraje parecido" : "";
  const model = [listing.make, listing.model].filter(Boolean).join(" ");

  return (
    <div data-testid="price-analysis">
      <p className="mt-2.5 max-w-[34ch] text-xl leading-snug">
        {inLine ? (
          <>Está en línea con lo que suelen pedir por autos parecidos.</>
        ) : diff > 0 ? (
          <>
            <span className="mark">Sí, está unos {money(gap, "USD")} más barato</span> que lo que suelen pedir por autos parecidos.
          </>
        ) : (
          <>Está unos {money(gap, "USD")} más caro que lo que suelen pedir por autos parecidos.</>
        )}
      </p>
      <p className="mt-1 text-sm text-muted-foreground">
        {inLine
          ? "En línea con el mercado observado."
          : `${pct(Math.abs(diff))} ${diff > 0 ? "debajo" : "arriba"} del mercado observado.`}
      </p>

      <dl className="mt-4.5 grid gap-2.5 sm:grid-cols-2">
        <div className={cn("rounded-lg px-4 pt-3.5 pb-4", diff > 0 && !inLine ? "bg-mark-soft ring-2 ring-mark ring-inset" : "bg-muted")}>
          <dt className="text-sm">Pide este auto</dt>
          <dd>
            <b className="type-figure mt-1 block text-[28px] leading-none md:text-[32px]">{money(usd, "USD")}</b>
            {listing.currency !== "USD" ? (
              <span className="mt-1.5 block text-[13px]">Publicado en {money(listing.price, listing.currency)}</span>
            ) : null}
          </dd>
        </div>
        <div className="rounded-lg bg-muted px-4 pt-3.5 pb-4">
          <dt className="text-sm text-muted-foreground">Suelen pedir por autos parecidos</dt>
          <dd>
            <b className="type-figure mt-1 block text-[28px] leading-none md:text-[32px]">{money(median, "USD")}</b>
            {refs.p25 != null && refs.p75 != null ? (
              <span className="mt-1.5 block text-[13px] text-muted-foreground">
                La mitad pide entre {money(refs.p25, "USD")} y {money(refs.p75, "USD")}
              </span>
            ) : null}
          </dd>
        </div>
      </dl>

      <p className="mt-3 max-w-[62ch] text-sm text-muted-foreground">
        Lo comparamos con {number(refs.n)} {model}
        {SAME[refs.level_used] ?? ""}
        {years}
        {mileage}, publicados en los últimos {window.maxAgeDays} días.
      </p>

      {cautious && diff > 0 ? (
        <p className="mt-4 grid grid-cols-[20px_1fr] gap-2.5 rounded-lg bg-warn-soft px-3.5 py-3 text-[15px]">
          <AlertTriangle className="mt-0.5 size-4 text-warn" aria-hidden />
          <span>
            <b className="font-bold">{LOW_PRICE}</b> Antes de ir a verlo, preguntale al vendedor
            por qué lo vende a ese precio.
          </span>
        </p>
      ) : null}

      {similar.length ? (
        <>
          <h3 className="mt-6 text-[15px] font-bold">Algunos autos parecidos</h3>
          <ol className="mt-1">
            <li className="mark-row -mx-2.5 grid grid-cols-[minmax(0,1fr)_auto] items-center gap-4 px-2.5 py-2.5">
              <span className="min-w-0 leading-tight font-semibold">
                Este auto
                <span className="mt-0.5 block text-[13px] font-normal">
                  {[vehicle(listing), km(listing.mileage_km), sourceName].filter(Boolean).join(", ")}
                </span>
              </span>
              <span className="type-figure text-right text-[17px]">{money(usd, "USD")}</span>
            </li>
            {similar.map((s) => (
              <li key={s.id} className="-mx-2.5 border-t px-2.5">
                <Link href={`/app/listings/${s.id}`} className="group grid grid-cols-[minmax(0,1fr)_auto] items-center gap-4 py-2.5">
                  <span className="min-w-0 leading-tight font-semibold group-hover:underline">
                    {s.name}
                    <span className="mt-0.5 block text-[13px] font-normal text-muted-foreground">
                      {[s.mileage, s.source].filter(Boolean).join(", ")}
                    </span>
                  </span>
                  <span className="type-figure text-right text-[17px]">{money(s.usd, "USD")}</span>
                </Link>
              </li>
            ))}
          </ol>
        </>
      ) : null}
    </div>
  );
}

/** "Suma mucho / algo / poco" from each part's share of its maximum (§6.3 in words). */
function ScoreInWords({ breakdown }: { breakdown: Record<string, Component | string> }) {
  const parts = COMPONENTS.filter((c) => typeof breakdown[c] === "object").map((c) => ({ key: c, ...(breakdown[c] as Component) }));
  return (
    <>
      <ul className="mt-3">
        {parts.map((p) => {
          const adds = p.c === 0 ? "nada" : p.c >= 0.9 ? "mucho" : p.c >= 0.5 ? "algo" : "poco";
          return (
            <li key={p.key} className="grid grid-cols-[104px_minmax(0,1fr)] items-baseline gap-3.5 border-b py-3 last:border-b-0">
              <span className={cn("justify-self-start text-[13px] font-bold whitespace-nowrap", (adds === "poco" || adds === "nada") && "text-faint")}>
                <span className={adds === "mucho" ? "mark" : adds === "algo" ? "mark-under" : undefined}>Suma {adds}</span>
              </span>
              <p>
                <b className="block font-semibold">{SCORE_PART[p.key] ?? COMPONENT[p.key]}</b>
                <span className="block text-sm text-muted-foreground">{plain(p.explanation)}</span>
              </p>
            </li>
          );
        })}
      </ul>
      {breakdown.guard === "suspicious" ? (
        <p className="mt-2 text-sm text-muted-foreground">
          El nivel quedó limitado a {LEVEL.good.label.toLowerCase()}: la diferencia con el mercado observado es tan grande que conviene
          verificarla.
        </p>
      ) : null}

    </>
  );
}

const SCORE_PART: Record<string, string> = {
  price: "El precio",
  match: "Lo que pediste",
  km: "El kilometraje",
  trim: "La versión",
  recency: "Qué tan nuevo es el aviso",
  completeness: "Los datos del aviso",
};

/** The scorer's explanation without the technical tail: "7/10 datos" → "7 de 10 datos". */
function plain(text: string): string {
  const t = text
    .split(" · ")[0]
    .replace(/\s*\(n=\d+\)/, "")
    .replace(/(\d+)\/(\d+)/, "$1 de $2")
    .trim();
  return t.charAt(0).toUpperCase() + t.slice(1);
}

/**
 * A few of the listings behind the price comparison: public.comparable_pool,
 * the same pool public.comparables() counts (same make and model, year ± tol,
 * km ± tol%, seen in the window, no partial prices, and not one a later
 * complete read of its source no longer saw), at the level the score used,
 * spread from cheapest to dearest. The stored price_ref may predate a listing
 * or two.
 */
async function similarListings(supabase: Supabase, listing: Listing, refs: PriceRef | null): Promise<Similar[]> {
  if (!refs || !listing.make || !listing.model) return [];
  const literal = (value: string) => value.replace(/[\\%_]/g, (c) => `\\${c}`);
  let query = supabase
    .rpc("comparable_pool", { p_listing_id: listing.id })
    .select("id, make, model, trim, year, title, mileage_km, price_usd, source, sources(name)");
  if (refs.level_used !== "model") {
    if (!listing.transmission) return [];
    query = query.eq("transmission", listing.transmission);
  }
  if (refs.level_used === "trim_transmission") {
    if (!listing.trim) return [];
    query = query.ilike("trim", literal(listing.trim));
  }
  const { data } = await query.order("price_usd").limit(80);
  const rows = (data ?? []).filter((r) => r.price_usd != null);
  const picks = rows.length <= 4 ? rows : [0, 1, 2, 3].map((i) => rows[Math.round((i * (rows.length - 1)) / 3)]);
  return picks.map((r) => ({
    id: r.id,
    name: vehicle(r),
    mileage: km(r.mileage_km),
    source: r.sources?.name ?? r.source,
    usd: r.price_usd as number,
  }));
}

/** One point per price the listing had (§31); consecutive repeats collapse. */
function priceHistory(
  snapshots: { observed_at: string; price: number | null; currency: string | null; price_usd: number | null }[],
): PricePoint[] {
  const points: PricePoint[] = [];
  for (const s of snapshots) {
    if (s.price == null) continue;
    const last = points[points.length - 1];
    const currency = s.currency ?? "USD";
    if (last && last.price === s.price && last.currency === currency) continue;
    points.push({ at: s.observed_at, price: s.price, currency });
  }
  // Mixed currencies can't be compared line by line: fall back to USD.
  if (new Set(points.map((p) => p.currency)).size > 1) {
    return snapshots
      .filter((s) => s.price_usd != null)
      .map((s) => ({ at: s.observed_at, price: s.price_usd as number, currency: "USD" }))
      .filter((p, i, all) => i === 0 || all[i - 1].price !== p.price);
  }
  return points;
}
