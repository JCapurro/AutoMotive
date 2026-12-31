"use client";

import { Activity, Bookmark, Car, ChartColumn, ChevronDown, Home, LogOut, Plus, Settings, Store, UserRound } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useRef } from "react";

import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { MARKET, MARKET_PATH } from "@/lib/market-radar";
import { cn } from "@/lib/utils";


const ITEMS = [
  { href: "/app", label: "Inicio", icon: Home, exact: true },
  { href: "/app/saved", label: "Guardados", icon: Bookmark },
];
const MARKET_ITEM = { href: MARKET_PATH, label: MARKET.title, icon: ChartColumn, exact: false };

function active(pathname: string, href: string, exact?: boolean) {
  return exact ? pathname === href || pathname.startsWith("/app/searches") : pathname.startsWith(href);
}

/** Desktop: links in the header. */
export function TopNav({ admin = false, healthOwner = false, dealer = false, market = false, canAcquirePlan }: { admin?: boolean; healthOwner?: boolean; dealer?: boolean; market?: boolean; canAcquirePlan: boolean }) {
  const pathname = usePathname();
  return (
    <nav aria-label="Principal" className="hidden h-full flex-1 items-stretch gap-1 md:flex">
      {/* The market report (TPA-10): only with the plan that has it. */}
      {(market ? [...ITEMS, MARKET_ITEM] : ITEMS).map(({ href, label, exact }) => (
        <Link
          key={href}
          href={href}
          aria-current={active(pathname, href, exact) ? "page" : undefined}
          className={cn(
            "inline-flex items-center gap-1.5 px-2.5 text-[15px] text-muted-foreground transition-colors hover:text-foreground",
            active(pathname, href, exact) && "font-semibold text-foreground shadow-[inset_0_-3px_0_var(--foreground)]",
          )}
        >
          {label}
        </Link>
      ))}
      {healthOwner ? <Link href="/app/health" aria-current={pathname === "/app/health" ? "page" : undefined} className="inline-flex items-center px-2.5 text-[15px] text-muted-foreground hover:text-foreground">Health</Link> : null}
      {/* Agencias: only with the panel on and an agency of one's own. */}
      {dealer ? (
        <Link href="/agencia" className="inline-flex items-center px-2.5 text-[15px] text-muted-foreground hover:text-foreground">
          Mi agencia
        </Link>
      ) : null}
      {admin ? (
        <Link href="/admin" className="inline-flex items-center px-2.5 text-[15px] text-muted-foreground hover:text-foreground">
          Admin
        </Link>
      ) : null}
      <div className="my-auto ml-auto flex items-center gap-2">
        <AcquirePlanButton canAcquirePlan={canAcquirePlan} />
        <Button asChild className="h-9 px-3.5">
          <Link href="/app/searches/new">
            <Plus aria-hidden /> Nueva búsqueda
          </Link>
        </Button>
      </div>
    </nav>
  );
}

/** Desktop and mobile share the same plan acquisition rule. */
export function AcquirePlanButton({ canAcquirePlan, className }: { canAcquirePlan: boolean; className?: string }) {
  if (!canAcquirePlan) return null;
  return (
    <Button asChild variant="outline" className={cn("h-9 px-3.5", className)}>
      <Link href="/app/pro">Planes</Link>
    </Button>
  );
}

/**
 * Mobile: the same places as icons in the header, next to the logo (Juan 02/11:
 * no bottom tab bar, so the screen stays clean). The current one gets the
 * highlighter behind its icon; "Nueva" closes the row, as on desktop. Each link
 * takes the header's full height, so the touch target stays tall. Sizes are in
 * px: the icons aren't text, and in rem they grew with a large text setting
 * until the account menu left the screen (390 px at 200 %).
 */
export function MobileNav({ healthOwner = false }: { healthOwner?: boolean }) {
  const pathname = usePathname();
  const tabs = healthOwner ? [...ITEMS, { href: "/app/health", label: "Health", icon: Activity, exact: true }] : ITEMS;
  const creating = pathname === "/app/searches/new";
  return (
    <nav aria-label="Principal" className="flex h-full items-stretch">
      {tabs.map(({ href, label, icon: Icon, exact }) => {
        const current = !creating && active(pathname, href, exact);
        return (
          <Link
            key={href}
            href={href}
            aria-label={label}
            title={label}
            aria-current={current ? "page" : undefined}
            className={cn("grid w-[36px] place-items-center text-muted-foreground hover:text-foreground", current && "text-foreground")}
          >
            <span className={cn("grid size-[32px] place-items-center rounded-full transition-colors", current && "bg-mark text-[#14213d]")}>
              <Icon className="size-[20px]" strokeWidth={current ? 2.4 : 2} aria-hidden />
            </span>
          </Link>
        );
      })}
      <Link
        href="/app/searches/new"
        aria-label="Nueva búsqueda"
        title="Nueva búsqueda"
        aria-current={creating ? "page" : undefined}
        className="grid w-[40px] place-items-center"
      >
        <span className="grid size-[32px] place-items-center rounded-full bg-primary text-primary-foreground shadow-sm">
          <Plus className="size-[20px]" strokeWidth={2.5} aria-hidden />
        </span>
      </Link>
    </nav>
  );
}

/**
 * Top right, on desktop and mobile (Juan 04/11): the account. Mis datos,
 * Ajustes and signing out live here, so the header keeps only the places
 * people go to work.
 */
export function AccountMenu({ email, dealer = false, market = false }: { email: string | null; dealer?: boolean; market?: boolean }) {
  const pathname = usePathname();
  const signOut = useRef<HTMLFormElement>(null);
  const current = pathname.startsWith("/app/datos") || pathname.startsWith("/app/settings") || pathname.startsWith("/app/cuenta");
  return (
    <>
      <DropdownMenu modal={false}>
        <DropdownMenuTrigger asChild>
          {/* Juan, 04/11: the car with the arrow, not the email's initial. */}
          <button type="button" aria-label="Tu cuenta" title="Tu cuenta" data-testid="account-menu"
            className="group flex h-full shrink-0 items-center gap-[2px] px-[4px] text-muted-foreground outline-none hover:text-foreground focus-visible:text-foreground">
            <span className={cn(
              "grid size-[32px] place-items-center rounded-full border bg-muted text-foreground transition-colors",
              current && "border-transparent bg-mark text-[#14213d]",
            )}>
              <Car className="size-[18px]" aria-hidden />
            </span>
            <ChevronDown className="size-[14px] transition-transform group-data-[state=open]:rotate-180" aria-hidden />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" sideOffset={2} className="w-64 max-w-(--radix-dropdown-menu-content-available-width)">
          {email ? <DropdownMenuLabel className="text-sm font-normal [overflow-wrap:anywhere]">
            <span className="block text-xs text-muted-foreground">Entraste como</span>
            <span className="font-medium text-foreground">{email}</span>
          </DropdownMenuLabel> : null}
          {email ? <DropdownMenuSeparator /> : null}
          <DropdownMenuItem asChild className="py-2">
            <Link href="/app/datos"><UserRound aria-hidden /> Mis datos</Link>
          </DropdownMenuItem>
          <DropdownMenuItem asChild className="py-2">
            <Link href="/app/settings"><Settings aria-hidden /> Ajustes</Link>
          </DropdownMenuItem>
          {/* On a phone the header has no room for it: this is its place there. */}
          {market ? (
            <DropdownMenuItem asChild className="py-2">
              <Link href={MARKET_PATH}><ChartColumn aria-hidden /> {MARKET.title}</Link>
            </DropdownMenuItem>
          ) : null}
          {dealer ? (
            <DropdownMenuItem asChild className="py-2">
              <Link href="/agencia"><Store aria-hidden /> Mi agencia</Link>
            </DropdownMenuItem>
          ) : null}
          <DropdownMenuSeparator />
          {/* The form sits outside the menu: closing the menu would unmount it mid-submit. */}
          <DropdownMenuItem className="py-2" onSelect={() => signOut.current?.requestSubmit()}>
            <LogOut aria-hidden /> Cerrar sesión
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <form ref={signOut} action="/auth/signout" method="post" hidden />
    </>
  );
}
