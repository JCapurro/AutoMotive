import { CONDITION_NOTE, CONDITION_TITLE, type DealerCondition } from "@/lib/dealer-condition";

/** «Lo que declaran los avisos»: the look-alikes by what their ads declare, and the agency's own ad (lib/dealer-condition.ts). */
export function ConditionBlock({ condition }: { condition: DealerCondition | null }) {
  if (!condition || (!condition.pool && !condition.own.length)) return null;
  return (
    <section className="space-y-2 rounded-lg border p-4" data-testid="dealer-condition">
      <h2 className="type-heading text-lg leading-tight">{CONDITION_TITLE}</h2>
      {condition.pool ? <p className="text-[15px]" data-testid="dealer-condition-pool">{condition.pool}</p> : null}
      {condition.own.length ? (
        <ul className="list-disc space-y-1 pl-5 text-[15px]" data-testid="dealer-condition-own">
          {condition.own.map((line) => <li key={line}>{line}</li>)}
        </ul>
      ) : null}
      <p className="text-xs text-muted-foreground">{CONDITION_NOTE}</p>
    </section>
  );
}
