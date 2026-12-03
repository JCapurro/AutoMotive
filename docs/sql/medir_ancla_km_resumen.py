"""Summary of medir_ancla_km.py's output: python medir_ancla_km_resumen.py out.jsonl [more.jsonl ...]"""
import collections
import json
import statistics
import sys

rows = [json.loads(line) for path in sys.argv[1:] for line in open(path, encoding="utf-8")]


def med(ref):
    return None if not ref or ref.get("median") is None else float(ref["median"])


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else None


print("targets", len(rows))
print("key absent, identical to the deployed function:", sum(r["same_off"] for r in rows),
      "| different:", [r["id"] for r in not_same] if (not_same := [r for r in rows if not r["same_off"]]) else 0)

up, down, lost, gained = [], [], [], []
for r in rows:
    a, b = med(r["off"]), med(r["on"])
    if a is None or b is None:
        if a is not None:
            lost.append(r["id"])
        elif b is not None:
            gained.append(r["id"])
        continue
    if b > a * 1.1:
        up.append(r)
    elif b < a * 0.9:
        down.append(r)
print(f"\nkey on vs off: up >10 % {len(up)}, down >10 % {len(down)}, reference lost {lost or 0}, gained {gained or 0}")
pm = collections.defaultdict(collections.Counter)
for r in rows:
    pm[r["model"]]["n"] += 1
for r in up:
    pm[r["model"]]["up"] += 1
for r in down:
    pm[r["model"]]["down"] += 1
for k, c in sorted(pm.items(), key=lambda kv: -(kv[1]["up"] + kv[1]["down"])):
    if c["up"] or c["down"]:
        print(f"  {k:28} targets {c['n']:4}  up {c['up']:3}  down {c['down']:3}")

print("\nagainst the trusted median of model and year (rel_n >= 5):")
for s in ("off", "on"):
    low = high = n = 0
    for r in rows:
        m, rel = med(r[s]), r["rel_med"]
        if m is None or not rel or r["rel_n"] < 5:
            continue
        n += 1
        low += m < 0.7 * rel
        high += m > 1.3 * rel
    print(f"  {s:3} compared {n:4}  below 70 % {low:3}  above 130 % {high:3}")

tot = out = 0
for r in rows:
    if r["off"] and r["on"]:
        tot += int(r["off"].get("_conf_in") or 0)
        out += max(0, int(r["off"].get("_conf_in") or 0) - int(r["on"].get("_conf_in") or 0))
print(f"\ntrusted comparables in the final pools (off) {tot}, left out with the key on {out} ({100 * out / max(tot, 1):.2f} %)")

wide = [r for r in rows if r["on"] and r["off"] and r["on"].get("_floor") != r["off"].get("_floor")]
print(f"\nwide anchor used: {len(wide)} targets")
for name, sel in (("all", rows), ("wide anchor used", wide)):
    if sel:
        for i, lab in enumerate(("deployed", "off", "on")):
            xs = [r["ms"][i] for r in sel]
            print(f"  ms {name:17} {lab:8} median {statistics.median(xs):5.0f}  p95 {pct(xs, 0.95):5}  max {max(xs):5}")

print("\nmoved >10 % (id, model, year, km, price, trusted year median: off -> on median, level)")
for r in sorted(up + down, key=lambda r: r["model"]):
    print(f"  {r['id']:7} {r['model']:22} {r['year']} {str(r['km']):>7} {r['price_usd']:8.0f} rel {r['rel_med']}: "
          f"{med(r['off']):8.0f} -> {med(r['on']):8.0f}  {r['on']['level_used']} n {r['on']['n']}")
