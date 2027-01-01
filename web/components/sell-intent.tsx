import Link from "next/link";

import { answerSellIntent, requestSellNotice } from "@/app/vender-mi-auto/actions";
import { Button } from "@/components/ui/button";
import { CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { SELL_INTENT, SELL_REFERENCE, type SellIntentAnswer } from "@/lib/sell-intent";
import type { SellIntentRow, SellIntentViewer } from "@/lib/sell-intent-server";
import { SELLER_PRICE_COPY, SELLER_PRICE_PATH } from "@/lib/seller-price";

/** The email link's id and signature, carried through every form of the page. */
function LinkInputs({ viewer }: { viewer: SellIntentViewer }) {
  if (!viewer.link) return null;
  return (
    <>
      <input type="hidden" name="e" value={viewer.link.id} />
      {viewer.link.signature ? <input type="hidden" name="s" value={viewer.link.signature} /> : null}
    </>
  );
}

/** The question with both answers; the email's choice comes marked. Opening the link records nothing. */
export function SellIntentConfirm({ viewer, chosen }: { viewer: SellIntentViewer; chosen: SellIntentAnswer | null }) {
  return (
    <>
      <CardHeader>
        <CardTitle as="h1" className="text-lg">{SELL_INTENT.question}</CardTitle>
        <CardDescription>{SELL_INTENT.confirm}</CardDescription>
      </CardHeader>
      <CardContent>
        <form action={answerSellIntent} className="space-y-4">
          <LinkInputs viewer={viewer} />
          <fieldset className="flex gap-6">
            <legend className="sr-only">{SELL_INTENT.question}</legend>
            {(["yes", "no"] as const).map((answer) => (
              <label key={answer} className="flex items-center gap-2 text-sm">
                <input type="radio" name="r" value={answer} defaultChecked={answer === chosen} required />
                {answer === "yes" ? SELL_INTENT.yes : SELL_INTENT.no}
              </label>
            ))}
          </fieldset>
          <Button type="submit" className="h-10 w-full">
            {SELL_INTENT.send}
          </Button>
        </form>
      </CardContent>
    </>
  );
}

/** «También me interesa que agencias me contacten»: only while its flag is on. */
function AgenciesCheck({ row }: { row: SellIntentRow }) {
  return (
    <label className="flex items-start gap-2 text-sm">
      <input type="checkbox" name="agencias" defaultChecked={row.agencies_contact_ok} className="mt-0.5" />
      {SELL_INTENT.agencies}
    </label>
  );
}

/** TPA-14, after «Sí»: straight to the reference of published prices, and the agencies preference apart. */
export function SellIntentReference({ viewer, row, agenciesContact, saved }: { viewer: SellIntentViewer; row: SellIntentRow; agenciesContact: boolean; saved: boolean }) {
  return (
    <>
      <CardHeader>
        <CardTitle as="h1" className="text-lg">{SELL_REFERENCE.title}</CardTitle>
        <CardDescription>{SELL_REFERENCE.text}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        <Button asChild className="h-10 w-full">
          <Link href={SELLER_PRICE_PATH}>{SELLER_PRICE_COPY.button}</Link>
        </Button>
        {agenciesContact ? (
          <form action={requestSellNotice} className="space-y-3 border-t pt-4">
            <LinkInputs viewer={viewer} />
            <AgenciesCheck row={row} />
            <Button type="submit" variant="outline" className="h-10 w-full">
              {SELL_INTENT.save}
            </Button>
            {saved ? <p role="status" className="text-sm text-muted-foreground">{SELL_REFERENCE.saved}</p> : null}
          </form>
        ) : null}
      </CardContent>
    </>
  );
}

/** After «Sí», while the reference is off: the honest offer. No price, no amount, nothing that says it exists. */
export function SellIntentNotice({ viewer, row, agenciesContact }: { viewer: SellIntentViewer; row: SellIntentRow; agenciesContact: boolean }) {
  return (
    <>
      <CardHeader>
        <CardTitle as="h1" className="text-lg">{row.wants_notice ? SELL_INTENT.notified : SELL_INTENT.question}</CardTitle>
        <CardDescription>{SELL_INTENT.pitch}</CardDescription>
      </CardHeader>
      <CardContent>
        <form action={requestSellNotice} className="space-y-4">
          <LinkInputs viewer={viewer} />
          {viewer.email ? (
            <p className="text-sm">
              {SELL_INTENT.emailLabel} <b data-testid="sell-intent-email">{viewer.email}</b>
            </p>
          ) : null}
          {agenciesContact ? <AgenciesCheck row={row} /> : null}
          {!row.wants_notice || agenciesContact ? (
            <Button type="submit" className="h-10 w-full">
              {row.wants_notice ? SELL_INTENT.save : SELL_INTENT.notify}
            </Button>
          ) : null}
        </form>
      </CardContent>
    </>
  );
}
