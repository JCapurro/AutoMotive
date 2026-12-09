"use client";

import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";

/**
 * What a visitor sees when a page fails to render (app/error.tsx, and
 * app/global-error.tsx when the root layout itself fails). Same shape as
 * not-found.tsx. Never the error itself: Next already logs it (the server
 * log for server errors, with the digest), and it means nothing to a buyer.
 * `home` is a plain link in global-error, where the app around it is gone.
 */
export function ErrorScreen({ retry, home }: { retry: () => void; home: ReactNode }) {
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-4 px-4 text-center">
      <h1 className="text-xl font-semibold">Algo falló al cargar la página.</h1>
      <div className="flex flex-col items-center gap-3">
        <Button type="button" onClick={() => retry()}>
          Probar de nuevo
        </Button>
        {home}
      </div>
    </main>
  );
}

export const HOME_LINK_CLASS = "text-sm underline underline-offset-4";
