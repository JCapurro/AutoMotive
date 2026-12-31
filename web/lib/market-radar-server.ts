import "server-only";

import { type MarketModels, type MarketReport, parseMarketModels, parseMarketReport } from "@/lib/market-radar";
import { createClient } from "@/lib/supabase/server";

/**
 * The report's reads, with the signed-in user's client: both RPCs refuse a
 * plan without market_radar. On a failure only the code is logged.
 */
type Read<T> = { data: T | null; failed: boolean };

export async function marketModels(zone: string): Promise<Read<MarketModels>> {
  const { data, error } = await (await createClient()).rpc("market_radar_models", { p_zone: zone });
  if (error) console.error("market_radar_models:", error.code);
  return { data: error ? null : parseMarketModels(data), failed: Boolean(error) };
}

export async function marketReport(make: string, model: string, zone: string): Promise<Read<MarketReport>> {
  const { data, error } = await (await createClient()).rpc("market_radar", { p_make: make, p_model: model, p_zone: zone });
  if (error) console.error("market_radar:", error.code);
  return { data: error ? null : parseMarketReport(data), failed: Boolean(error) };
}
