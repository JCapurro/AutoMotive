import "server-only";

import { readFile } from "node:fs/promises";

import { webConfig } from "@/lib/config";
import type { MarketModel } from "@/lib/model-finder";
import { createAdminClient } from "@/lib/supabase/admin";

/**
 * In development only, MODEL_FINDER_FIXTURE=<path to a JSON of
 * model_finder_market> opens /elegir without the switch or a database, to look
 * at the screens (like /?hero=b for the home). Never in production.
 */
function fixturePath(): string | null {
  if (process.env.NODE_ENV === "production") return null;
  return process.env.MODEL_FINDER_FIXTURE?.trim() || null;
}

/** With the fixture, MODEL_FINDER_ZONE stands in for the request's zone (local requests have none). */
export function fixtureZone(): string | null {
  return fixturePath() ? process.env.MODEL_FINDER_ZONE?.trim() || null : null;
}

/** /elegir and its entrances: app_config.model_finder.enabled. */
export async function modelFinderOn(): Promise<boolean> {
  if (fixturePath()) return true;
  return (await webConfig()).modelFinder.enabled;
}

export async function modelFinderMinSupply(): Promise<number> {
  if (fixturePath()) return 5;
  return (await webConfig()).modelFinder.minSupply;
}

function asModels(raw: unknown): MarketModel[] {
  if (!Array.isArray(raw)) return [];
  return raw.filter((m): m is MarketModel =>
    Boolean(m) && typeof m === "object" && typeof (m as MarketModel).make === "string" && Array.isArray((m as MarketModel).bands));
}

/** Every model with a price in the last 3 weeks, its bands in the zone and the country. Throws when the database fails. */
export async function loadMarket(zone: string | null): Promise<MarketModel[]> {
  const fixture = fixturePath();
  if (fixture) return asModels(JSON.parse(await readFile(fixture, "utf8")));
  const { data, error } = await createAdminClient().rpc("model_finder_market", { p_zone: zone });
  if (error) throw new Error(`model_finder_market: ${error.message}`);
  return asModels(data);
}
