import Link from "next/link";

import { Logo } from "@/components/logo";
import { type HeaderTool, HeaderTools } from "@/components/site-header-tools";
import { MODEL_FINDER_PATH } from "@/lib/model-finder";
import { modelFinderOn } from "@/lib/model-finder-server";
import { priceLookupOn } from "@/lib/price-lookup-server";
import { SELLER_PRICE_COPY, SELLER_PRICE_PATH } from "@/lib/seller-price";
import { cn } from "@/lib/utils";

export async function SiteHeader({ signedIn, page }: { signedIn: boolean; page: "home" | "planes" | "guias" | "precio" | "vender" | "elegir" }) {
  // /precio (with the seller's page) and /elegir answer 404 while they are off: no link to them then.
  const [priceLookup, modelFinder] = await Promise.all([priceLookupOn(), modelFinderOn()]);
  const tools: HeaderTool[] = [
    ...(priceLookup ? [{ href: "/precio", label: "¿Está bien de precio?", hint: "Pegá el link de un aviso y miralo contra autos parecidos.", current: page === "precio" },
      { href: SELLER_PRICE_PATH, label: SELLER_PRICE_COPY.title, hint: SELLER_PRICE_COPY.hint, current: page === "vender" }] : []),
    ...(modelFinder ? [{ href: MODEL_FINDER_PATH, label: "¿Qué auto me conviene?", hint: "Cinco preguntas y te mostramos cuáles te alcanzan.", current: page === "elegir" }] : []),
  ];
  const ITEM = "whitespace-nowrap border-b-2 py-2 text-ui font-medium transition-colors hover:text-foreground sm:px-1";
  const ON = "border-foreground text-foreground";
  const OFF = "border-transparent text-muted-foreground";
  return (
    <header className="border-b">
      <div className="mx-auto grid w-full max-w-6xl grid-cols-2 items-center gap-x-4 gap-y-1 px-4 py-3 sm:gap-y-3 sm:py-4 md:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] sm:px-6 lg:px-10">
        <Logo className="justify-self-start" />
        <nav aria-label="Navegación principal" className="col-span-2 row-start-2 flex flex-wrap justify-center gap-x-3 sm:gap-x-6 md:col-span-1 md:col-start-2 md:row-start-1">
          {[
            { href: "/", label: "Inicio", key: "home" },
            { href: "/planes", label: "Planes", key: "planes" },
            { href: "/guias", label: "Guías", key: "guias" },
            // One tool alone (only /elegir can be) keeps its own name in the row; more go under «Herramientas».
            ...(tools.length === 1 ? [{ href: tools[0].href, label: tools[0].label, key: "elegir" }] : []),
          ].map((item) => (
            <Link
              key={item.key}
              href={item.href}
              aria-current={page === item.key ? "page" : undefined}
              className={cn(ITEM, page === item.key ? ON : OFF)}
            >
              {item.label}
            </Link>
          ))}
          {tools.length > 1 ? <HeaderTools tools={tools} className={cn(ITEM, OFF)} activeClassName={ON} /> : null}
        </nav>
        <Link href={signedIn ? "/app" : "/login"} className="col-start-2 row-start-1 justify-self-end px-1 py-2 text-ui font-medium underline-offset-4 hover:underline md:col-start-3">
          {signedIn ? "Ir a la app" : "Ingresar"}
        </Link>
      </div>
    </header>
  );
}
