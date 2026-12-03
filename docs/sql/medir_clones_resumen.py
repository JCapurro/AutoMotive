"""Resumen de docs/sql/medir_clones_en_referencia.sql (2026-12-03).

    python docs/sql/medir_clones_resumen.py clones.csv [--ids moved_ids.txt]

Cuenta los avisos cuya referencia (mediana de comparables()) se mueve más de
10 % cuando cada familia de clones cuenta una vez (once) y cuando no cuenta
(none), en total y por modelo; la muestra es uno de cada 25 por id. Con --ids
escribe los ids que se mueven en «once», para contar sus matches.price_ref.
"""
from __future__ import annotations

import csv
import sys
from collections import defaultdict

SAMPLE = 25
THRESHOLD = 0.10


def main(path: str, ids_out: str | None) -> None:
    rows: dict[int, dict] = defaultdict(dict)
    meta: dict[int, tuple] = {}
    for r in csv.reader(open(path, encoding="utf-8")):
        if len(r) != 12 or not r[0].isdigit():
            continue
        lid, source, make, model, year, price, is_clone, scen, rank, n, clones, median = r
        rows[int(lid)][scen] = (float(median) if median else None, int(n), int(clones))
        meta[int(lid)] = (source, f"{make} {model}".lower(), is_clone == "t")
    total = moved_once = moved_none = with_clone = 0
    by_model: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0, 0])
    moved_ids = []
    examples = []
    for lid, sc in rows.items():
        if 120257 == lid and lid % SAMPLE:
            continue                   # the finding's 208, outside the sample
        b, o, z = sc.get("before"), sc.get("once"), sc.get("none")
        if not (b and o and z and b[0]):
            continue
        total += 1
        m = by_model[meta[lid][1]]
        m[0] += 1
        if b[2]:
            with_clone += 1
            m[1] += 1
        if o[0] and abs(o[0] / b[0] - 1) > THRESHOLD:
            moved_once += 1
            m[2] += 1
            moved_ids.append(lid)
            examples.append((abs(o[0] / b[0] - 1), lid, meta[lid][1], b[0], o[0], z[0]))
        if z[0] and abs(z[0] / b[0] - 1) > THRESHOLD:
            moved_none += 1
            m[3] += 1
    print(f"avisos activos en la muestra (1 de {SAMPLE}): {total}")
    print(f"  con algún clon en su referencia: {with_clone} (~{with_clone * SAMPLE} en total)")
    print(f"  referencia se mueve >10 % si cada familia cuenta una vez: {moved_once} (~{moved_once * SAMPLE})")
    print(f"  referencia se mueve >10 % si las familias no cuentan: {moved_none} (~{moved_none * SAMPLE})")
    print("\npor modelo (muestra): avisos, con clon, >10 % once, >10 % none")
    for model, (n, c, mo, mz) in sorted(by_model.items(), key=lambda kv: -kv[1][2])[:25]:
        if mo or mz:
            print(f"  {model:28} {n:5} {c:5} {mo:5} {mz:5}")
    print("\nlos que más se mueven (once): id, modelo, antes, once, none")
    for d, lid, model, b, o, z in sorted(examples, reverse=True)[:12]:
        print(f"  {lid:7} {model:24} {b:9.0f} {o:9.0f} {z:9.0f}  ({o / b - 1:+.0%})")
    if ids_out:
        open(ids_out, "w").write("\n".join(map(str, moved_ids)))


if __name__ == "__main__":
    args = sys.argv[1:]
    out = args[args.index("--ids") + 1] if "--ids" in args else None
    main(args[0], out)
