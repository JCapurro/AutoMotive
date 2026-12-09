"use client";

import Link from "next/link";

import { ErrorScreen, HOME_LINK_CLASS } from "@/components/error-screen";

// A page or nested layout that fails to render lands here, inside the root layout.
export default function Error({ retry }: { error: unknown; retry: () => void }) {
  return (
    <ErrorScreen
      retry={retry}
      home={
        <Link href="/" className={HOME_LINK_CLASS}>
          Ir al inicio
        </Link>
      }
    />
  );
}
