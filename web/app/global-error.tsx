"use client";

import { Archivo } from "next/font/google";

import { ErrorScreen, HOME_LINK_CLASS } from "@/components/error-screen";

import "./globals.css";

// Replaces the root layout when that fails, so it brings its own document,
// styles and font (the same Archivo as app/layout.tsx).
const sans = Archivo({ variable: "--font-sans", subsets: ["latin"], axes: ["wdth"] });

export default function GlobalError({ retry }: { error: unknown; retry: () => void }) {
  return (
    <html lang="es-AR" className={`${sans.variable} h-full antialiased`}>
      <body className="flex min-h-full flex-col">
        <title>Algo falló · eseauto.com.ar</title>
        <ErrorScreen
          retry={retry}
          home={
            // A full load on purpose: the root layout around this page is what failed.
            // eslint-disable-next-line @next/next/no-html-link-for-pages
            <a href="/" className={HOME_LINK_CLASS}>
              Ir al inicio
            </a>
          }
        />
      </body>
    </html>
  );
}
