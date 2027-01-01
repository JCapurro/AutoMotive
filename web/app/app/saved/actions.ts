"use server";

import { requireUser } from "@/lib/auth";
import { COMPARE_MAX, COMPARE_MIN } from "@/lib/compare";
import { track } from "@/lib/events";
import { createClient } from "@/lib/supabase/server";

/** saved_compared: how many saved cars were put side by side, and whether they are the same model. */
export async function trackCompare(cars: number, sameModel: boolean): Promise<void> {
  try {
    if (!Number.isInteger(cars) || cars < COMPARE_MIN || cars > COMPARE_MAX) return;
    const user = await requireUser();
    await track(await createClient(), user.id, "saved_compared", { cars, same_model: sameModel === true });
  } catch {
    // An event must never break the page.
  }
}
