import csv, sys, collections

rows = list(csv.DictReader(open(sys.argv[1], encoding="utf-8")))
by = collections.defaultdict(dict)
meta = {}
for r in rows:
    by[r["id"]][r["sc"]] = r
    meta[r["id"]] = r
scs = ["cur", "A50k5", "A50k10", "A60k5", "A60k10", "B5", "B10"]

def f(x):
    return float(x) if x not in ("", None) else None

print("targets", len(by))
print("\n== vs trusted median of the year (rel_med, rel_n any) ==")
for s in scs:
    low = high = nomed = 0; low_normal = 0; n = 0
    for i, d in by.items():
        r = d.get(s); m = meta[i]
        if not r: continue
        med, rel = f(r["med"]), f(m["rel_med"])
        if med is None: nomed += 1; continue
        if rel is None: continue
        n += 1
        if med < 0.7 * rel:
            low += 1
            if f(m["price_usd"]) >= 0.7 * rel: low_normal += 1
        if med > 1.3 * rel: high += 1
    print(f"{s:7} compared {n:4} below70 {low:3} (normal-price cars {low_normal:3}) above130 {high:3} no-median {nomed}")

print("\n== change vs cur (>10%) ==")
for s in scs[1:]:
    up = down = lost = 0
    for i, d in by.items():
        c, r = d.get("cur"), d.get(s)
        if not c or not r: continue
        a, b = f(c["med"]), f(r["med"])
        if a is None or b is None:
            if a != b: lost += 1
            continue
        if b > a * 1.1: up += 1
        elif b < a * 0.9: down += 1
    print(f"{s:7} up {up:4} down {down:4} median-lost/gained {lost}")

print("\n== confirm_sources comparables removed by the rule (vs cur, chosen level ignored: whole pool) ==")
for s in scs[1:]:
    tot = out = 0
    for i, d in by.items():
        c, r = d.get("cur"), d.get(s)
        if not c or not r: continue
        tot += int(c["conf_in"]); out += max(0, int(c["conf_in"]) - int(r["conf_in"]))
    print(f"{s:7} conf in pools {tot:6} removed {out:5} ({100*out/max(tot,1):.2f} %)")

if "--models" in sys.argv:
    print("\n== per model, A50k10 / A60k10 / B10: n targets, up>10 %, down>10 % ==")
    pm = collections.defaultdict(lambda: collections.Counter())
    for i, d in by.items():
        m = meta[i]; key = m["mk"] + " " + m["md"]
        pm[key]["n"] += 1
        for s in ("A50k10", "A60k10", "A50k5", "B10"):
            c, r = d.get("cur"), d.get(s)
            a, b = f(c["med"]) if c else None, f(r["med"]) if r else None
            if a and b:
                if b > a * 1.1: pm[key][s + "+"] += 1
                elif b < a * 0.9: pm[key][s + "-"] += 1
    for k, c in sorted(pm.items(), key=lambda kv: -(kv[1]["A50k10+"] + kv[1]["A50k10-"] + kv[1]["B10+"] + kv[1]["B10-"])):
        if any(c[x] for x in c if x != "n"):
            print(f"{k:32} n {c['n']:3} | A50k10 +{c['A50k10+']} -{c['A50k10-']} | A50k5 +{c['A50k5+']} -{c['A50k5-']} | A60k10 +{c['A60k10+']} -{c['A60k10-']} | B10 +{c['B10+']} -{c['B10-']}")

print("\n== the cheap Facebook ads themselves (FB, price < 0.5 x trusted year median): diff vs reference ==")
for s in scs:
    buckets = collections.Counter()
    for i, d in by.items():
        m = meta[i]; r = d.get(s)
        rel = f(m["rel_med"])
        if m["source"] != "facebook" or not rel or f(m["price_usd"]) >= 0.5 * rel or not r or not f(r["med"]):
            continue
        diff = (1 - f(m["price_usd"]) / f(r["med"])) * 100
        buckets["excluded>=65" if diff >= 65 else "capped50-65" if diff >= 50 else "10-50" if diff >= 10 else "<10"] += 1
    print(f"{s:7} {dict(sorted(buckets.items()))}")
