"use server";

import { headers } from "next/headers";

import { parseAnswers, type Pick, recommend } from "@/lib/model-finder";
import { fixtureZone, loadMarket, modelFinderMinSupply, modelFinderOn } from "@/lib/model-finder-server";
import { zoneFromHeaders } from "@/lib/model-finder-zone";

export type FinderAnswer =
  | { status: "ok"; picks: Pick[]; maxUsd: number | null }
  | { status: "invalid" | "paused" | "failed" };

/** The five answers in, the picks out. The zone comes from the request, never asked. */
export async function findModels(raw: unknown): Promise<FinderAnswer> {
  if (!(await modelFinderOn())) return { status: "paused" };
  const answers = parseAnswers(raw);
  if (!answers) return { status: "invalid" };
  const zone = zoneFromHeaders(await headers()) ?? fixtureZone();
  try {
    const [market, minSupply] = await Promise.all([loadMarket(zone), modelFinderMinSupply()]);
    const { picks, budget } = recommend(market, answers, { zone, minSupply });
    return { status: "ok", picks, maxUsd: budget.maxUsd };
  } catch (error) {
    console.error("model finder:", error instanceof Error ? error.message : error);
    return { status: "failed" };
  }
}
