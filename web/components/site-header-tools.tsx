"use client";

import { ChevronDown } from "lucide-react";
import Link from "next/link";
import { useEffect, useId, useRef, useState } from "react";

import { cn } from "@/lib/utils";

export type HeaderTool = { href: string; label: string; hint: string; current: boolean };

/**
 * «Herramientas» in the public header (Juan, 07/12): the free tools under one
 * item, so the row stays short on a phone. The links are always in the page
 * (hidden while closed), so they are there without JavaScript's menu and for
 * whoever reads the HTML.
 */
export function HeaderTools({ tools, className, activeClassName }: { tools: HeaderTool[]; className: string; activeClassName: string }) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const id = useId();
  const current = tools.some((t) => t.current);

  useEffect(() => {
    if (!open) return;
    const outside = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setOpen(false);
      root.current?.querySelector("button")?.focus();
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  return (
    <div ref={root} className="relative">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen((o) => !o)}
        className={cn(className, "inline-flex items-center gap-1 outline-none focus-visible:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50", (current || open) && activeClassName)}
        data-testid="header-tools"
      >
        Herramientas
        <ChevronDown aria-hidden className={cn("size-3.5 transition-transform duration-200 motion-reduce:transition-none", open && "rotate-180")} strokeWidth={2.4} />
      </button>
      <ul
        id={id}
        hidden={!open}
        className="absolute top-full right-0 z-50 mt-1 w-[17rem] max-w-[calc(100vw-2rem)] rounded-lg bg-popover p-1 text-left text-popover-foreground shadow-md ring-1 ring-foreground/10 motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-top-2 motion-safe:duration-150"
      >
        {tools.map((tool) => (
          <li key={tool.href}>
            <Link
              href={tool.href}
              aria-current={tool.current ? "page" : undefined}
              onClick={() => setOpen(false)}
              className="block rounded-md px-3 py-2.5 outline-none transition-colors hover:bg-muted focus-visible:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 active:bg-border aria-[current=page]:bg-muted"
            >
              <span className="block text-ui leading-snug font-semibold">{tool.label}</span>
              <span className="block text-meta leading-snug text-muted-foreground">{tool.hint}</span>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
