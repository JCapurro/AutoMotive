import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Catalog } from "@/lib/catalog";

const model = (name: string) => ({ model: name, trims: [], yearFrom: null, yearTo: null, transmissions: [], fuels: [], bodyTypes: [] });
const CATALOG: Catalog = [{ make: "Ford", models: [model("Focus"), model("Ka")] }];

const m = vi.hoisted(() => ({ rpc: vi.fn() }));
vi.mock("next/cache", () => ({ revalidatePath: () => {} }));
vi.mock("@/lib/auth", () => ({ requireUser: async () => ({ id: "user" }) }));
vi.mock("@/lib/catalog", () => ({ loadCatalog: async () => CATALOG }));
vi.mock("@/lib/supabase/server", () => ({ createClient: async () => ({ rpc: m.rpc }) }));

import { importSheet, previewSheet } from "@/app/agencia/actions";

// The demo agency's sheet of 01/12, cut to two cars: 11 columns, no titulo/descripcion.
const CSV = [
  "marca,modelo,version,año,km,precio,moneda,caja,combustible,color,ingreso",
  "Ford,Focus,SE,2018,90000,15000000,ARS,manual,nafta,gris,2026-11-01",
  "Ford,Ka,S,2016,120000,9000000,ARS,manual,nafta,blanco,2026-11-02",
].join("\n");

/** What sheet-import.tsx sends: the file plus the column map the person chose (11 of the 13 fields). */
const PARTIAL_MAP = {
  make: 0, model: 1, trim: 2, year: 3, mileage_km: 4, price: 5, currency: 6, transmission: 7, fuel: 8, color: 9, in_stock_since: 10,
};

function form(map: unknown): FormData {
  const data = new FormData();
  data.set("file", new File([CSV], "stock.csv", { type: "text/csv" }));
  data.set("map", JSON.stringify(map));
  return data;
}

beforeEach(() => {
  m.rpc.mockReset();
  m.rpc.mockResolvedValue({ data: { imported: 2 }, error: null });
});

describe("a column map without every field", () => {
  it("«Actualizar vista previa» reads the sheet with it", async () => {
    const preview = await previewSheet(form(PARTIAL_MAP));
    expect(preview.error).toBeUndefined();
    expect(preview.map).toEqual(PARTIAL_MAP);
    expect(preview.rows?.map((r) => r.values.model)).toEqual(["Focus", "Ka"]);
  });

  it("«Cargar N autos» loads the cars with it", async () => {
    const result = await importSheet(form(PARTIAL_MAP));
    expect(result).toEqual({ ok: true, count: 2 });
    expect(m.rpc).toHaveBeenCalledWith("dealer_import_items", expect.objectContaining({ p_filename: "stock.csv", p_kind: "csv" }));
  });

  it("takes a map with only the make and model", async () => {
    const preview = await previewSheet(form({ make: 0, model: 1 }));
    expect(preview.map).toEqual({ make: 0, model: 1 });
  });
});

describe("a column map that is still refused", () => {
  it.each([
    ["a key that isn't a field", { ...PARTIAL_MAP, plate: 3 }],
    ["a column below 0", { ...PARTIAL_MAP, price: -1 }],
    ["a column above 200", { ...PARTIAL_MAP, price: 201 }],
    ["a column that isn't an integer", { ...PARTIAL_MAP, price: 1.5 }],
    ["a column that isn't a number", { ...PARTIAL_MAP, price: "5" }],
  ])("%s", async (_, map) => {
    expect(await previewSheet(form(map))).toEqual({ error: "Revisá las columnas elegidas." });
    expect(await importSheet(form(map))).toEqual({ error: "Revisá las columnas elegidas." });
    expect(m.rpc).not.toHaveBeenCalled();
  });
});
