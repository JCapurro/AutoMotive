import Link from "next/link";

import { Logo } from "@/components/logo";
import { priceLookupOn } from "@/lib/price-lookup-server";
import { cn } from "@/lib/utils";

export async function SiteHeader({ signedIn, page }: { signedIn: boolean; page: "home" | "planes" | "guias" | "precio" | "elegir" }) {
  // /precio answers 404 while it is off: no link to it then.
  const priceLookup = await priceLookupOn();
  return (
    <header className="border-b">
      <div className="mx-auto grid w-full max-w-6xl grid-cols-2 items-center gap-x-4 gap-y-3 px-4 py-4 md:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] sm:px-6 lg:px-10">
        <Logo className="justify-self-start" />
        <nav aria-label="Navegación principal" className="col-span-2 row-start-2 flex flex-wrap justify-center gap-x-3 sm:gap-x-6 md:col-span-1 md:col-start-2 md:row-start-1">
          {[
            { href: "/", label: "Inicio", key: "home" },
            { href: "/planes", label: "Planes", key: "planes" },
            { href: "/guias", label: "Guías", key: "guias" },
            ...(priceLookup ? [{ href: "/precio", label: "¿Está bien de precio?", key: "precio" }] : []),
          ].map((item) => (
            <Link
              key={item.key}
              href={item.href}
              aria-current={page === item.key ? "page" : undefined}
              className={cn(
                "whitespace-nowrap border-b-2 py-2 text-[15px] font-medium transition-colors hover:text-foreground sm:px-1",
                page === item.key ? "border-foreground text-foreground" : "border-transparent text-muted-foreground",
              )}
            >
              {item.label}
            </Link>
          ))}
        </nav>
        <Link href={signedIn ? "/app" : "/login"} className="col-start-2 row-start-1 justify-self-end px-1 py-2 text-[15px] font-medium underline-offset-4 hover:underline md:col-start-3">
          {signedIn ? "Ir a la app" : "Ingresar"}
        </Link>
      </div>
    </header>
  );
}
