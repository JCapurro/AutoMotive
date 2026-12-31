"use server";

import { webConfig } from "@/lib/config";
import { type CarField, parseTypedCar, type TypedCar } from "@/lib/price-lookup";
import { canonicalCar, logLookupEvent, mayLookUp, priceLookupOn } from "@/lib/price-lookup-server";
import { type SellerPrice, sellerPrice } from "@/lib/seller-price";
import { createAdminClient } from "@/lib/supabase/admin";
import type { PriceRef } from "@/lib/types";

export type SellerAnswer =
  | { status: "invalid"; field: CarField }
  | { status: "problem"; problem: "limit" | "paused" }
  | { status: "answered"; car: TypedCar; price: SellerPrice };

/** The published prices of cars like the one someone is about to sell. No price is asked: price_check_car reads the comparables without it. */
export async function checkSellerPrice(input: Record<CarField, string>): Promise<SellerAnswer> {
  if (!(await priceLookupOn())) return { status: "problem", problem: "paused" };
  const parsed = parseTypedCar({
    make: String(input.make ?? ""), model: String(input.model ?? ""), year: String(input.year ?? ""), km: String(input.km ?? ""),
  });
  if ("field" in parsed) return { status: "invalid", field: parsed.field };
  if (!(await mayLookUp())) return { status: "problem", problem: "limit" };
  const car = { ...parsed.car, ...(await canonicalCar(parsed.car.make, parsed.car.model)) };
  const { data, error } = await createAdminClient().rpc("price_check_car", {
    p_make: car.make, p_model: car.model, p_year: car.year, p_km: car.km, p_price: null, p_currency: "USD",
  });
  if (error) {
    console.error("price_check_car:", error.message);
    return { status: "problem", problem: "paused" };
  }
  const price = sellerPrice((data as { comparables: PriceRef | null }).comparables, (await webConfig()).minComparables);
  // Not price_lookup_car: that one counts what buyers look at (demand for agencies).
  await logLookupEvent("seller_price_submitted", { ...car, result: price.status, n: price.n });
  return { status: "answered", car, price };
}
