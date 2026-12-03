"""Resumen de docs/sql/medir_clones_en_referencia.sql (2026-12-03).

    python docs/sql/medir_clones_resumen.py clones.csv [--ids moved_ids.txt]

Cuenta los avisos cuya referencia (mediana de comparables()) se mueve más de
10 % entre «before» (hoy) y «after» (20270130120000 con once_sources =
["facebook"]), en total y por modelo; la muestra es uno de cada 25 por id. Con
--ids escribe los ids que se mueven, para contar sus matches.price_ref.
"""
from __future__ import annotations

import csv
import sys
from collections import defaultdict

SAMPLE = 25
THRESHOLD = 0.10


def main(path: str, ids_out: str | None) -> None:
    rows: dict[int, dict] = defaultdict(dict)
    meta: dict[int, str] = {}
    for r in csv.reader(open(path, encoding="utf-8")):
        if len(r) != 10 or not r[0].isdigit():
            continue
        lid, source, make, model, year, price, scen, rank, n, median = r
        rows[int(lid)][scen] = (float(median) if median else None, int(n))
        meta[int(lid)] = f"{make} {model}".lower()
    total = changed = moved = 0
    by_model: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    moved_ids, examples = [], []
    for lid, sc in rows.items():
        if lid % SAMPLE:
            continue                   # 120257, outside the sample: printed apart
        b, a = sc.get("before"), sc.get("after")
        if not (b and a and b[0] and a[0]):
            continue
        total += 1
        m = by_model[meta[lid]]
        m[0] += 1
        if b[1] != a[1]:
            changed += 1
            m[1] += 1
        if abs(a[0] / b[0] - 1) > THRESHOLD:
            moved += 1
            m[2] += 1
            moved_ids.append(lid)
            examples.append((abs(a[0] / b[0] - 1), lid, meta[lid], b, a))
    print(f"avisos activos en la muestra (1 de {SAMPLE}): {total}")
    print(f"  cambia su n: {changed} (~{changed * SAMPLE})")
    print(f"  su referencia se mueve más de 10 %: {moved} (~{moved * SAMPLE})")
    if 120257 in rows:
        print(f"  120257: before {rows[120257].get('before')}  after {rows[120257].get('after')}")
    print("\npor modelo (muestra): avisos, cambia n, >10 %")
    for model, (n, c, mo) in sorted(by_model.items(), key=lambda kv: -kv[1][2])[:20]:
        if mo:
            print(f"  {model:28} {n:5} {c:5} {mo:5}")
    print("\nlos que más se mueven: id, modelo, antes (mediana, n), después")
    for d, lid, model, b, a in sorted(examples, reverse=True)[:10]:
        print(f"  {lid:7} {model:24} {b[0]:9.0f} {b[1]:4} {a[0]:9.0f} {a[1]:4}  ({a[0] / b[0] - 1:+.0%})")
    if ids_out:
        open(ids_out, "w").write("\n".join(map(str, moved_ids)))


if __name__ == "__main__":
    args = sys.argv[1:]
    main(args[0], args[args.index("--ids") + 1] if "--ids" in args else None)
