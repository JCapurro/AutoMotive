"use client";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { PRICE_LOOKUP_COPY as COPY, type ManualField } from "@/lib/price-lookup";

export type Make = { make: string; models: string[] };

/** The car typed by hand, for /precio and the seller's page: one labelled input per field, with the catalog's makes and models. */
export function CarFields({ fields, values, onChange, invalid, makes }: {
  fields: ManualField[];
  values: Record<ManualField, string>;
  onChange: (name: ManualField, value: string) => void;
  invalid: ManualField | null;
  makes: Make[];
}) {
  const models = makes.find((m) => m.make.toLowerCase() === values.make.trim().toLowerCase())?.models ?? [];
  return (
    <>
      {fields.map((name) => (
        <div key={name} className={name === "price" ? "col-span-2 sm:col-span-1" : ""}>
          <Label htmlFor={`price-lookup-${name}`}>{COPY[name]}</Label>
          <Input
            id={`price-lookup-${name}`}
            list={name === "make" || name === "model" ? `price-lookup-${name}s` : undefined}
            inputMode={name === "year" || name === "km" || name === "price" ? "numeric" : undefined}
            autoComplete="off"
            value={values[name]}
            onChange={(e) => onChange(name, e.target.value)}
            aria-invalid={invalid === name || undefined}
            aria-describedby={invalid === name ? "price-lookup-field-error" : undefined}
            className="mt-1.5 h-12 text-base"
          />
          {invalid === name ? (
            <p id="price-lookup-field-error" role="alert" className="mt-1 text-sm text-destructive">{COPY.fieldErrors[name]}</p>
          ) : null}
        </div>
      ))}
      <datalist id="price-lookup-makes">{makes.map((m) => <option key={m.make} value={m.make} />)}</datalist>
      <datalist id="price-lookup-models">{models.map((m) => <option key={m} value={m} />)}</datalist>
    </>
  );
}
