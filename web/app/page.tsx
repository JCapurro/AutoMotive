import { ArrowRight } from "lucide-react";
import { cookies } from "next/headers";
import Link from "next/link";

import { LandingFeedList } from "@/components/landing-feed";
import { LandingSearch } from "@/components/landing-search";
import { PublicPlans } from "@/components/public-plans";
import { SiteFooter } from "@/components/site-footer";
import { SiteHeader } from "@/components/site-header";
import { Button } from "@/components/ui/button";
import { MODEL_FINDER_COPY, MODEL_FINDER_PATH } from "@/lib/model-finder";
import { currentUser } from "@/lib/auth";
import { money } from "@/lib/format";
import { webConfig } from "@/lib/config";
import { siteUrl } from "@/lib/env";
import { jsonLdScript } from "@/lib/guides";
import { landingFeed } from "@/lib/landing-feed";
import { HERO_COOKIE, heroBucket, heroModels, heroVariant } from "@/lib/landing-hero";
import { HOME_FAQ, homeJsonLd } from "@/lib/site-jsonld";

// §50: hero, an example of what we flag, how it works, the four benefits and
// the "Crear mi búsqueda" CTA. No chart to decode: a price list read with a
// highlighter, the way anyone reads a price guide.
const EXAMPLE = [
  { name: "Ford Focus 2.0 Trend 2014", km: "105.420 km", usd: 6949 },
  { name: "Ford Focus S 2014", km: "86.000 km", usd: 9523 },
  { name: "Ford Focus S 2015", km: "81.049 km", usd: 9723 },
  { name: "Ford Focus SE Plus 2016", km: "113.759 km", usd: 9994 },
  { name: "Ford Focus S 2016", km: "84.007 km", usd: 10258 },
];

const STEPS = [
  {
    title: "Decinos qué auto buscás.",
    text: "Marca, modelo, años, presupuesto y zona.",
    example: <Chips items={["Ford Focus", "2014 a 2017", "hasta 120.000 km", "AMBA"]} label="Ejemplo de búsqueda" />,
  },
  {
    title: "Revisamos las publicaciones por vos.",
    text: "Seguimos las fuentes disponibles y comparamos cada auto con otros parecidos. La frecuencia depende de cada portal.",
    example: <Chips items={["MercadoLibre", "Facebook Marketplace", "Kavak", "V6", "Autocosmos"]} label="Fuentes" />,
  },
  {
    title: "Te avisamos cuando aparece uno que vale la pena mirar.",
    text: "Por email, con el precio comparado y las preguntas para hacerle al vendedor.",
    example: (
      <p className="inline-block rounded-md bg-muted px-3.5 py-3 text-[15px] leading-snug">
        <span className="block text-[13px] text-muted-foreground">Nueva oportunidad</span>
        <span className="mark">Ford Focus 2.0 Trend 2014, USD 6.949</span>
      </p>
    ),
  },
];

const BENEFITS = [
  { title: "No busques todo el día.", text: "Ese Auto monitorea por vos." },
  { title: "No revises cientos de publicaciones.", text: "Filtramos según lo que realmente buscás." },
  { title: "Detectá oportunidades.", text: "Comparamos cada publicación contra vehículos similares." },
  { title: "Llegá temprano.", text: "Recibí la alerta cuando aparece." },
];

/** /elegir, while app_config.model_finder is on: for who doesn't know the model yet. */
function FinderEntry() {
  return (
    <Link href={MODEL_FINDER_PATH} className="group mt-3 flex min-h-14 sm:mt-5 items-center justify-between gap-3 rounded-[10px] bg-muted px-4 py-2.5 outline-none sm:py-3 transition-colors hover:bg-(--panel-2) focus-visible:ring-3 focus-visible:ring-ring/50 active:bg-border" data-testid="model-finder-entry">
      <span className="min-w-0">
        <span className="block text-[16px] leading-snug font-bold">{MODEL_FINDER_COPY.entryTitle}</span>
        <span className="hidden text-[14px] leading-snug text-muted-foreground min-[400px]:block">{MODEL_FINDER_COPY.entryHint}</span>
      </span>
      <span aria-hidden className="grid size-8 shrink-0 place-items-center rounded-full bg-foreground text-background transition-transform group-hover:translate-x-0.5 motion-reduce:transition-none">
        <ArrowRight className="size-4" strokeWidth={2.4} />
      </span>
    </Link>
  );
}

const WRAP = "mx-auto w-full max-w-6xl px-4 sm:px-6 lg:px-10";

export default async function Landing({ searchParams }: PageProps<"/">) {
  const [user, params, cfg, store] = await Promise.all([currentUser(), searchParams, webConfig(), cookies()]);
  // The hero test (lib/landing-hero.ts): b is the hero built by tapping, a the one of today.
  const bucket = store.get(HERO_COOKIE)?.value;
  // In development, /?hero=b shows the new hero without touching the switch.
  const preview = process.env.NODE_ENV !== "production" && params.hero === "b";
  const variant = preview ? "b" : heroVariant(cfg.landingHero, bucket, Boolean(user));
  // Counted only while the test runs, and only visitors who were given a bucket.
  const counted = cfg.landingHero?.enabled && !user && heroBucket(bucket) !== null ? variant : undefined;
  const feed = variant === "b" ? await landingFeed() : null;
  const number = new Intl.NumberFormat("es-AR");

  return (
    <div className="flex min-h-dvh flex-col">
      <SiteHeader signedIn={Boolean(user)} page="home" />

      <main className="flex-1">
        <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: jsonLdScript(homeJsonLd(siteUrl)) }} />
        {params.cuenta === "borrada" ? (
          <p role="status" className={`${WRAP} text-sm text-muted-foreground`}>
            Borramos tu cuenta y todos tus datos.
          </p>
        ) : null}

        {variant === "b" ? (
          <section className={`${WRAP} pt-3 pb-14 sm:pt-8 md:pt-14`}>
            {feed && feed.flagged24h >= 10 ? (
              <a href={feed.rows.length >= 3 ? "#hoy" : "#crear-busqueda"} className="mb-2 inline-flex min-h-8 sm:mb-3 items-center gap-2 rounded-full bg-muted py-1 pr-3 pl-2.5 text-[13.5px] font-semibold">
                <span aria-hidden className="size-2 rounded-full bg-emerald-600 motion-safe:animate-pulse" />
                {number.format(feed.flagged24h)} oportunidades en las últimas 24 h
              </a>
            ) : null}
            <h1 className="type-display max-w-[27ch] text-[1.9rem] leading-[1.02] text-balance min-[400px]:text-[2.15rem] sm:text-[2.4rem] md:text-[4.2rem] lg:text-[4.6rem]">
              Decinos cuál. Te avisamos cuando aparezca.
            </h1>
            <div className="mt-2 grid items-start gap-9 sm:mt-3 md:mt-10 md:grid-cols-2 md:gap-12">
              {/* min-w-0: the chip rows scroll inside the column instead of widening it. */}
              <div id="crear-busqueda" className="min-w-0 scroll-mt-24">
                {/* Under 400 px the sentence gives its room to the form: the headline already says it. */}
                <p className="hidden max-w-[42ch] text-[16.5px] leading-snug text-muted-foreground min-[400px]:block md:text-[19px]">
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
                <div className="hidden max-w-[42ch] space-y-2 text-[19px] leading-snug text-muted-foreground min-[400px]:block">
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
            <h2 className="type-heading text-[1.75rem] leading-tight md:text-4xl">Cómo funciona</h2>
            <ol className="mt-8 border-t-2 border-foreground">
              {STEPS.map((step, i) => (
                <li
                  key={step.title}
                  className="grid grid-cols-[44px_minmax(0,1fr)] gap-x-4.5 gap-y-1.5 border-b py-5.5 md:grid-cols-[64px_minmax(0,5fr)_minmax(0,4fr)] md:gap-x-7"
                >
                  <span aria-hidden className="type-display row-span-3 text-4xl leading-none md:row-span-2 md:text-[44px]">
                    {i + 1}
                  </span>
                  <h3 className="text-xl leading-snug font-bold">{step.title}</h3>
                  <p className="max-w-[52ch] text-muted-foreground">{step.text}</p>
                  <div className="mt-1.5 md:col-start-3 md:row-span-2 md:row-start-1 md:mt-0.5">{step.example}</div>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section className="border-t py-16">
          <div className={WRAP}>
            <h2 className="type-heading max-w-[22ch] text-[1.75rem] leading-tight text-balance md:text-4xl">
              Lo que hacemos mientras hacés otra cosa.
            </h2>
            <dl className="mt-8 grid md:grid-cols-2 md:gap-x-12">
              {BENEFITS.map((b) => (
                <div key={b.title} className="space-y-1 border-b py-4.5">
                  <dt className="text-lg font-bold">{b.title}</dt>
                  <dd className="text-muted-foreground">{b.text}</dd>
                </div>
              ))}
            </dl>
          </div>
        </section>

        <section id="planes" className="border-t py-16">
          <div className={WRAP}>
            <h2 className="type-heading text-[1.75rem] leading-tight md:text-4xl">Un plan para tu forma de buscar</h2>
            <p className="mt-3 max-w-3xl text-muted-foreground">Probá gratis por 3 días y elegí cuántas búsquedas querés seguir.</p>
            <div className="mt-8">
              <PublicPlans cfg={cfg} signedIn={Boolean(user)} />
            </div>
          </div>
        </section>

        <section aria-labelledby="preguntas" data-testid="home-faq" className="border-t py-16">
          <div className={WRAP}>
            <h2 id="preguntas" className="type-heading text-[1.75rem] leading-tight md:text-4xl">Preguntas frecuentes</h2>
            <div className="mt-8 grid border-t-2 border-foreground md:grid-cols-2 md:gap-x-12">
              {HOME_FAQ.map(({ q, a }) => (
                <div key={q} className="space-y-1.5 border-b py-5">
                  <h3 className="text-lg leading-snug font-bold">{q}</h3>
                  <p className="max-w-[60ch] text-muted-foreground">
                    {a}
                    {q.includes("revisa") ? (
                      <>
                        {" "}
                        <Link href="/guias" className="underline underline-offset-4">Ver las guías</Link>
                      </>
                    ) : null}
                  </p>
                </div>
              ))}
            </div>
          </div>
        </section>

        <section className="border-t pt-18 pb-22">
          <div className={WRAP}>
            <h2 className="type-display max-w-[20ch] text-[1.9rem] leading-[1.05] md:text-[2.8rem]">
              Vos elegís qué auto querés. Ese Auto busca por vos.
            </h2>
            <Button asChild className="mt-7 h-11 px-4.5 text-[15px]">
              <a href="#crear-busqueda">Crear mi búsqueda</a>
            </Button>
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
        <span className="block text-[17px] font-bold">Ejemplo: Ford Focus con caja manual en el AMBA</span>
        <span className="mt-0.5 block text-sm text-muted-foreground">Publicados en una semana, del más barato al más caro.</span>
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
            <span className="min-w-0 leading-tight font-semibold">
              {row.name}
              <span className="mt-0.5 block text-[13px] font-normal text-muted-foreground">{row.km}</span>
            </span>
            <span className="type-figure text-right text-[17px] leading-tight font-bold">
              {money(row.usd, "USD")}
              {i === 0 ? <span className="block text-xs font-medium [font-stretch:100%]">Alta oportunidad</span> : null}
            </span>
          </li>
        ))}
      </ol>
      <p className="mt-3 border-t pt-3 text-[15px] leading-snug">
        Te avisamos del primero: <b>pide {money(second.usd - first.usd, "USD")} menos</b> que el que le sigue.
      </p>
    </figure>
  );
}

function Chips({ items, label }: { items: string[]; label: string }) {
  return (
    <ul aria-label={label} className="flex flex-wrap gap-1.5">
      {items.map((item) => (
        <li key={item} className="rounded bg-muted px-2.5 py-1 text-sm [font-stretch:92%]">
          {item}
        </li>
      ))}
    </ul>
  );
}
