import { cn as defaultCn } from "cn";
import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import { describe, expect, it } from "vitest";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

describe("cn and the type roles (app/globals.css)", () => {
  it("merges text-meta and text-ui as sizes, keeping the colour", () => {
    expect(cn("text-sm text-muted-foreground", "text-ui")).toBe("text-muted-foreground text-ui");
    expect(cn("text-ui font-medium", "border-foreground text-foreground")).toBe("text-ui font-medium border-foreground text-foreground");
    expect(cn("text-xs text-muted-foreground", "text-meta")).toBe("text-muted-foreground text-meta");
    expect(cn("text-meta", "text-ui")).toBe("text-ui");
  });

  it("the default cn, which shadcn's components use, would drop the colour", () => {
    // Why components/ui gets text-(length:--text-ui) instead of text-ui.
    expect(defaultCn("text-sm text-primary-foreground", "text-ui")).toBe("text-sm text-ui");
  });

  it("a Button takes the ui size over its own text-sm and keeps its colours", () => {
    const html = renderToStaticMarkup(createElement(Button, { className: "text-(length:--text-ui) leading-(--text-ui--line-height)" }, "Crear"));
    const classes = /class="([^"]+)"/.exec(html)?.[1].split(" ") ?? [];
    expect(classes).toContain("text-(length:--text-ui)");
    expect(classes).toContain("leading-(--text-ui--line-height)");
    expect(classes).not.toContain("text-sm");
    expect(classes).toContain("text-primary-foreground");
  });
});
