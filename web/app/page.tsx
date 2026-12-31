import { ArrowRight, ChevronDown } from "lucide-react";
import { cookies } from "next/headers";
import Link from "next/link";

import { HomePrices } from "@/components/home-prices";
import { LandingAlert } from "@/components/landing-alert";
import { LandingFeedList } from "@/components/landing-feed";
import { LandingSearch } from "@/components/landing-search";
import { PublicPlans } from "@/components/public-plans";
import { SiteFooter } from "@/components/site-footer";
import { SiteHeader } from "@/components/site-header";
import { Button } from "@/components/ui/button";
import { activeSourceNames } from "@/lib/active-sources";
import { listingsLastDay } from "@/lib/home-coverage";
import { sourcesCopy } from "@/lib/home-sources";
import { MODEL_FINDER_COPY, MODEL_FINDER_PATH } from "@/lib/model-finder";
import { currentUser } from "@/lib/auth";
import { money } from "@/lib/format";
import { publicFounderOffer, webConfig } from "@/lib/config";
import { siteUrl } from "@/lib/env";
import { jsonLdScript } from "@/lib/guides";
import { landingFeed } from "@/lib/landing-feed";
import { type FeedAlert, HERO_COOKIE, heroBucket, heroModels, heroVariant } from "@/lib/landing-hero";
import { priceLookupOn } from "@/lib/price-lookup-server";
import { homeFaq, homeJsonLd } from "@/lib/site-jsonld";

// §50: hero, an example of what we flag, how it works (with a real alert) and
// the "Crear mi búsqueda" CTA. No chart to decode: a price list read with a
// highlighter, the way anyone reads a price guide.
const EXAMPLE = [
  { name: "Ford Focus 2.0 Trend 2014", km: "105.420 km", usd: 6949 },
  { name: "Ford Focus S 2014", km: "86.000 km", usd: 9523 },
  { name: "Ford Focus S 2015", km: "81.049 km", usd: 9723 },
  { name: "Ford Focus SE Plus 2016", km: "113.759 km", usd: 9994 },
  { name: "Ford Focus S 2016", km: "84.007 km", usd: 10258 },
];

function steps(sources: string[], alert: FeedAlert | null | undefined) {
  return [
    {
      title: "Decinos qué auto buscás.",
      text: "Marca, modelo, años, presupuesto y zona.",
      example: <Chips items={["Ford Focus", "2014 a 2017", "hasta 120.000 km", "AMBA"]} label="Ejemplo de búsqueda" />,
    },
    {
      title: "Revisamos las publicaciones por vos.",
      text: "Seguimos las fuentes disponibles y comparamos cada auto con otros parecidos. La frecuencia depende de cada portal.",
      // The sources being read, never a fixed list (lib/home-sources.ts).
      example: sources.length ? <Chips items={sources} label="Fuentes" /> : null,
    },
    {
      title: "Te avisamos cuando aparece uno que vale la pena mirar.",
      text: "Por email, con el precio comparado y las preguntas para hacerle al vendedor.",
      // One car flagged in the last 24 h as its alert arrives; the example, labelled, when there is none.
      example: <LandingAlert alert={alert} />,
    },
  ];
}

/** /elegir, while app_config.model_finder is on: for who doesn't know the model yet. */
function FinderEntry() {
  return (
    <Link href={MODEL_FINDER_PATH} className="group mt-3 flex min-h-14 sm:mt-5 items-center justify-between gap-3 rounded-[10px] bg-muted px-4 py-2.5 outline-none sm:py-3 transition-colors hover:bg-(--panel-2) focus-visible:ring-3 focus-visible:ring-ring/50 active:bg-border" data-testid="model-finder-entry">
      <span className="min-w-0">
        <span className="block text-base leading-snug font-bold">{MODEL_FINDER_COPY.entryTitle}</span>
        <span className="hidden text-ui leading-snug text-muted-foreground min-[400px]:block">{MODEL_FINDER_COPY.entryHint}</span>
      </span>
      <span aria-hidden className="grid size-8 shrink-0 place-items-center rounded-full bg-foreground text-background transition-transform group-hover:translate-x-0.5 motion-reduce:transition-none">
        <ArrowRight className="size-4" strokeWidth={2.4} />
      </span>
    </Link>
  );
}

/** Under 400 px, in place of the hero's sentence: one line, the two differences. */
const HERO_SHORT_LINE = "Varios portales juntos, precios comparados.";

const WRAP = "mx-auto w-full max-w-6xl px-4 sm:px-6 lg:px-10";

export default async function Landing({ searchParams }: PageProps<"/">) {
  const [user, params, cfg, store, founder] = await Promise.all([currentUser(), searchParams, webConfig(), cookies(), publicFounderOffer()]);
  // The hero test (lib/landing-hero.ts): b is the hero built by tapping, a the one of today.
  const bucket = store.get(HERO_COOKIE)?.value;
  // In development, /?hero=b shows the new hero without touching the switch.
  const preview = process.env.NODE_ENV !== "production" && params.hero === "b";
  const variant = preview ? "b" : heroVariant(cfg.landingHero, bucket, Boolean(user));
  // Counted only while the test runs, and only visitors who were given a bucket.
  const counted = cfg.landingHero?.enabled && !user && heroBucket(bucket) !== null ? variant : undefined;
  // Both heroes show a real alert in «Cómo funciona»; only b lists the rows.
  const [feed, sourceNames, lastDay, priceTools] = await Promise.all([landingFeed(), activeSourceNames(), listingsLastDay(), priceLookupOn()]);
  const sources = sourcesCopy(sourceNames);
  const faq = homeFaq(sourceNames);
  const number = new Intl.NumberFormat("es-AR");

  return (
    <div className="flex min-h-dvh flex-col">
      <SiteHeader signedIn={Boolean(user)} page="home" />

      <main className="flex-1">
        <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: jsonLdScript(homeJsonLd(siteUrl, faq)) }} />
        {params.cuenta === "borrada" ? (
          <p role="status" className={`${WRAP} text-ui text-muted-foreground`}>
            Borramos tu cuenta y todos tus datos.
          </p>
        ) : null}

        {variant === "b" ? (
          <section className={`${WRAP} pt-3 pb-14 sm:pt-8 md:pt-14`}>
            {feed && feed.flagged24h >= 10 ? (
              <a href={feed.rows.length >= 3 ? "#hoy" : "#crear-busqueda"} className="mb-2 inline-flex min-h-8 sm:mb-3 items-center gap-2 rounded-full bg-muted py-1 pr-3 pl-2.5 text-meta font-semibold">
                <span aria-hidden className="size-2 rounded-full bg-ok motion-safe:animate-pulse" />
                {number.format(feed.flagged24h)} oportunidades en las últimas 24 h
              </a>
            ) : null}
            <h1 className="type-display max-w-[27ch] text-[1.9rem] leading-[1.02] text-balance min-[400px]:text-[2.15rem] sm:text-[2.4rem] md:text-[4.2rem] lg:text-[4.6rem]">
              Decinos cuál. Te avisamos cuando aparezca.
            </h1>
            <div className="mt-2 grid items-start gap-9 sm:mt-3 md:mt-10 md:grid-cols-2 md:gap-12">
              {/* min-w-0: the chip rows scroll inside the column instead of widening it. */}
              <div id="crear-busqueda" className="min-w-0 scroll-mt-24">
                {/* Under 400 px one short line instead of the sentence, so the form stays high.
                    94 % wide (Archivo's width axis, as the chips): at 15 px it must still fit 320 px on one line. */}
                <p className="text-ui leading-snug text-muted-foreground [font-stretch:94%] min-[400px]:hidden" data-testid="hero-subline-short">
                  {HERO_SHORT_LINE}
                </p>
                <p className="hidden max-w-[42ch] text-base leading-snug text-pretty text-muted-foreground min-[400px]:block md:text-lg">
                  Revisamos las publicaciones por vos y te escribimos cuando aparece uno a buen precio.
                </p>
                <LandingSearch signedIn={Boolean(user)} hero={counted} quick={{ models: heroModels(feed) }} />
                {cfg.modelFinder?.enabled === true ? <FinderEntry /> : null}
              </div>
              {feed && feed.rows.length >= 3 ? <LandingFeedList feed={feed} /> : <Example />}
            </div>
          </section>
        ) : (
          <section className={`${WRAP} pt-6 pb-14 sm:pt-8 md:pt-16`}>
            <h1 className="type-display max-w-[27ch] text-[1.9rem] leading-[1.02] text-balance min-[400px]:text-[2.15rem] sm:text-[2.4rem] md:text-[4.2rem] lg:text-[4.6rem]">
              Decinos cuál. Te avisamos cuando aparezca.
            </h1>
            <div className="mt-8 grid items-start gap-10 md:mt-12 md:grid-cols-2 md:gap-12">
              <div id="crear-busqueda" className="scroll-mt-24">
                <div className="hidden max-w-[42ch] space-y-2 text-base leading-snug text-pretty text-muted-foreground min-[400px]:block md:text-lg">
                  <p>Ese Auto monitorea las publicaciones y te avisa cuando aparece uno que vale la pena mirar.</p>
                </div>
                <LandingSearch signedIn={Boolean(user)} hero={counted} />
                {cfg.modelFinder?.enabled === true ? <FinderEntry /> : null}
              </div>
              <Example />
            </div>
          </section>
        )}

        <section className="border-t py-16">
          <div className={WRAP}>
            <h2 className="type-heading text-[1.75rem] leading-tight text-balance md:text-4xl">Cómo funciona</h2>
            {/* md:grid-rows-[auto_1fr]: a tall example (the alert) leaves the title and its text together. */}
            <ol className="mt-8 border-t-2 border-foreground">
              {steps(sources.chips, feed?.alert).map((step, i) => (
                <li
                  key={step.title}
                  className="grid grid-cols-[44px_minmax(0,1fr)] gap-x-4.5 gap-y-1.5 border-b py-5.5 md:grid-cols-[64px_minmax(0,5fr)_minmax(0,4fr)] md:grid-rows-[auto_1fr] md:gap-x-7"
                >
                  <span aria-hidden className="type-display row-span-3 text-4xl leading-none md:row-span-2 md:text-[44px]">
                    {i + 1}
                  </span>
                  <h3 className="text-lg leading-snug font-bold text-balance">{step.title}</h3>
                  <p className="max-w-[52ch] text-base text-pretty text-muted-foreground">{step.text}</p>
                  {step.example ? <div className="mt-1.5 md:col-start-3 md:row-span-2 md:row-start-1 md:mt-0.5">{step.example}</div> : null}
                </li>
              ))}
            </ol>
            {/* The ui size goes as text-(length:…): the Button's own cn reads text-ui as a colour (app/globals.css). */}
            <Button asChild className="mt-8 h-11 px-4.5 text-(length:--text-ui) leading-(--text-ui--line-height)">
              <a href="#crear-busqueda">Crear mi búsqueda</a>
            </Button>
          </div>
        </section>

        <section data-testid="home-prices" className="border-t py-16">
          <div className={WRAP}>
            <HomePrices lastDay={lastDay} sites={sourceNames?.length ?? 0} tools={priceTools} />
          </div>
        </section>

        <section id="planes" className="border-t py-16">
          <div className={WRAP}>
            <h2 className="type-heading text-[1.75rem] leading-tight text-balance md:text-4xl">Un plan para tu forma de buscar</h2>
            <p className="mt-3 max-w-3xl text-base text-pretty text-muted-foreground">Probá gratis por 3 días y elegí cuántas búsquedas querés seguir.</p>
            <div className="mt-8">
              <PublicPlans cfg={cfg} signedIn={Boolean(user)} compact founder={founder} />
            </div>
          </div>
        </section>

        <section aria-labelledby="preguntas" data-testid="home-faq" className="border-t py-16">
          <div className={WRAP}>
            <h2 id="preguntas" className="type-heading text-[1.75rem] leading-tight text-balance md:text-4xl">Preguntas frecuentes</h2>
            {/* Closed by default; the answers stay in the HTML (and in the JSON-LD above). items-start: a
                row's open answer doesn't stretch its closed neighbour. */}
            <div className="mt-8 grid items-start border-t-2 border-foreground md:grid-cols-2 md:gap-x-12">
              {faq.map(({ q, a }) => (
                <details key={q} className="group border-b">
                  <summary className="flex min-h-14 cursor-pointer list-none items-center justify-between gap-4 rounded-sm py-3 outline-none focus-visible:ring-3 focus-visible:ring-ring/50 [&::-webkit-details-marker]:hidden">
                    <h3 className="text-lg leading-snug font-bold text-balance">{q}</h3>
                    <ChevronDown aria-hidden className="size-5 shrink-0 transition-transform group-open:rotate-180 motion-reduce:transition-none" strokeWidth={2.4} />
                  </summary>
                  <p className="max-w-[60ch] pb-5 text-base text-pretty text-muted-foreground">
                    {a}
                    {q.includes("revisa") ? (
                      <>
                        {" "}
                        <Link href="/guias" className="underline underline-offset-4">Ver las guías</Link>
                      </>
                    ) : null}
                  </p>
                </details>
              ))}
            </div>
          </div>
        </section>

      </main>

      <SiteFooter />
    </div>
  );
}

/** The example: a week of one model, cheapest first, the one we flag marked. */
function Example() {
  const [first, second] = EXAMPLE;
  return (
    <figure aria-label="Ejemplo de una oportunidad" className="rounded-[10px] bg-muted px-4 pt-5 pb-4.5 sm:px-6.5">
      <figcaption>
        <span className="block text-lg leading-snug font-bold text-balance">Ejemplo: Ford Focus con caja manual en el AMBA</span>
        <span className="mt-0.5 block text-ui text-muted-foreground">Publicados en una semana, del más barato al más caro.</span>
      </figcaption>
      <ol className="mt-3">
        {EXAMPLE.map((row, i) => (
          <li
            key={row.name}
            className={
              i === 0
                ? "mark-row draw -mx-2.5 grid grid-cols-[minmax(0,1fr)_auto] items-center gap-4 px-2.5 py-2.5"
                : "-mx-2.5 grid grid-cols-[minmax(0,1fr)_auto] items-center gap-4 border-t px-2.5 py-2.5"
            }
          >
            <span className="min-w-0 text-lg leading-tight font-semibold">
              {row.name}
              <span className="mt-0.5 block text-meta font-normal text-muted-foreground">{row.km}</span>
            </span>
            <span className="type-figure text-right text-xl leading-tight font-bold">
              {money(row.usd, "USD")}
              {i === 0 ? <span className="block text-meta font-medium [font-stretch:100%]">Alta oportunidad</span> : null}
            </span>
          </li>
        ))}
      </ol>
      <p className="mt-3 border-t pt-3 text-ui leading-snug text-pretty">
        Te avisamos del primero: <b>pide {money(second.usd - first.usd, "USD")} menos</b> que el que le sigue.
      </p>
    </figure>
  );
}

function Chips({ items, label }: { items: string[]; label: string }) {
  return (
    <ul aria-label={label} className="flex flex-wrap gap-1.5">
      {items.map((item) => (
        <li key={item} className="rounded bg-muted px-2.5 py-1 text-ui [font-stretch:92%]">
          {item}
        </li>
      ))}
    </ul>
  );
}
