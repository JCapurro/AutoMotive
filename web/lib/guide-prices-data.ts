import "server-only";

import { guidePricesEnabled, type GuidePriceTable, parseGuidePriceTable } from "@/lib/guide-prices";
import { createAdminClient } from "@/lib/supabase/admin";

/**
 * The «precios publicados» table of a guide, or null: the switch off (then
 * there is no RPC call at all), a missing row, any error or a malformed answer.
 * Extra, like «Otras guías»: a problem here never takes the guide down.
 */
export async function guidePriceTable(make: string, model: string, yearFrom: number | null, yearTo: number | null): Promise<GuidePriceTable | null> {
  try {
    const admin = createAdminClient();
    const { data: config, error: configError } = await admin.from("app_config").select("value").eq("key", "guide_prices").maybeSingle();
    if (configError || !guidePricesEnabled(config?.value)) return null;
    const { data, error } = await admin.rpc("guide_price_table", {
      p_make: make,
      p_model: model,
      p_year_from: yearFrom,
      p_year_to: yearTo,
    });
    if (error) return null;
    return parseGuidePriceTable(data);
  } catch {
    return null;
  }
}
