"""Ancla confiable sin la ventana de km en comparables() (2026-12-03). Solo lectura.

Runs the comparables() body of a migration as a plain query next to the deployed
public.comparables(), both in one REPEATABLE READ READ ONLY transaction per
target, with extra keys merged into app_config.comparables through a derived
table (nothing is created or changed in the database):

  dep  public.comparables(id) as deployed
  off  the migration's body, app_config as it is            (must equal dep)
  on   the migration's body, app_config || {"trusted_anchor_any_km": true}

plus, per target, the trusted median of its model and year (confirm_sources,
active, 0.35 × p75 floor) to judge the result. Writes one JSON line per target.

Usage (VPS, worker venv, as in the PR description):
  python medir_ancla_km.py <migration.sql> <out.jsonl> sample  [MOD] [REM]
  python medir_ancla_km.py <migration.sql> <out.jsonl> ids 39697,39535,...
`sample` takes the active listings with a year matched by a live search whose
id % MOD = REM (default 40 / 7). Summary: medir_ancla_km_resumen.py out.jsonl
"""
import json
import re
import sys
import time

import config
import psycopg

ON = {"trusted_anchor_any_km": True}


def body_query(path: str) -> str:
    src = open(path, encoding="utf-8").read()
    fn = src[src.index("create or replace function public.comparables("):]
    body = fn[fn.index("as $$") + len("as $$"):fn.index("\n$$;")]
    body = body.replace("%", "%%")
    body = body.replace(
        "left join public.app_config c on c.key = 'comparables'",
        "left join (select key, value || %(extra)s::jsonb as value from public.app_config) c"
        " on c.key = 'comparables'")
    body = body.replace("p_listing_id", "%(id)s::bigint")
    for p, ty in (("p_min_n", "integer"), ("p_year_tol", "integer"),
                  ("p_km_tol_pct", "numeric"), ("p_max_age_days", "integer")):
        body = re.sub(rf"\b{p}\b", f"null::{ty}", body)
    # Instrumentation, stripped before comparing with the deployed answer.
    tail = "'private_n',      lv.private_n)"
    assert body.count(tail) == 1
    body = body.replace(tail, "'private_n',      lv.private_n,"
                        " '_conf_in', (select count(*) from pool where cfg.confirm_sources ? pool.source),"
                        " '_conf_raw', (select n from trusted_pool),"
                        " '_floor', (select round(min_usd::numeric) from trusted_floor))")
    return body


REL = """
with cs as (select value->'confirm_sources' cs from public.app_config where key = 'comparables'),
t as (select lower(make) mk, lower(model) md, year from public.listings where id = %(id)s),
y as (select l.price_usd from public.listings l, cs, t
       where lower(l.make) = t.mk and lower(l.model) = t.md and l.year = t.year
         and cs.cs ? l.source and l.status = 'active' and l.price_usd > 0 and not l.price_partial
         and l.last_seen_at > now() - interval '30 days'),
q as (select 0.35 * percentile_cont(0.75) within group (order by price_usd) fl from y)
select round(percentile_cont(0.5) within group (order by price_usd)), count(*) from y, q where price_usd >= q.fl
"""

SAMPLE = """
select distinct l.id
  from public.matches m
  join public.search_profiles sp on sp.id = m.search_profile_id
  join public.listings l on l.id = m.listing_id
 where sp.enabled and public.search_access_active(sp.id)
   and l.status = 'active' and l.year is not null and l.price_usd > 0 and l.id %% %(mod)s = %(rem)s
 order by l.id
"""


def strip(ref):
    return None if ref is None else {k: v for k, v in ref.items() if not k.startswith("_")}


def main():
    mig, out, mode = sys.argv[1], sys.argv[2], sys.argv[3]
    q = body_query(mig)
    with psycopg.connect(config.DATABASE_URL, autocommit=True, prepare_threshold=None) as c:
        c.execute("set default_transaction_read_only = on")
        c.execute("set statement_timeout = '60s'")
        if mode == "sample":
            mod = int(sys.argv[4]) if len(sys.argv) > 4 else 40
            rem = int(sys.argv[5]) if len(sys.argv) > 5 else 7
            ids = [r[0] for r in c.execute(SAMPLE, {"mod": mod, "rem": rem}).fetchall()]
        else:
            ids = [int(x) for x in sys.argv[4].split(",")]
        print("targets", len(ids), flush=True)
        with open(out, "w") as f:
            for n, i in enumerate(ids, 1):
                c.execute("begin isolation level repeatable read read only")
                try:
                    t = c.execute("select source, lower(make)||' '||lower(model), year, mileage_km,"
                                  " round(price_usd) from public.listings where id = %s", (i,)).fetchone()
                    t0 = time.perf_counter()
                    dep = c.execute("select public.comparables(%s)", (i,)).fetchone()[0]
                    t1 = time.perf_counter()
                    off = c.execute(q, {"id": i, "extra": "{}"}).fetchone()
                    t2 = time.perf_counter()
                    on = c.execute(q, {"id": i, "extra": json.dumps(ON)}).fetchone()
                    t3 = time.perf_counter()
                    rel = c.execute(REL, {"id": i}).fetchone()
                finally:
                    c.execute("commit")
                off, on = (off[0] if off else None), (on[0] if on else None)
                f.write(json.dumps({
                    "id": i, "source": t[0], "model": t[1], "year": t[2], "km": t[3],
                    "price_usd": float(t[4]), "rel_med": float(rel[0]) if rel[0] is not None else None,
                    "rel_n": rel[1], "dep": dep, "off": off, "on": on,
                    "same_off": strip(dep) == strip(off),
                    "ms": [round((t1 - t0) * 1000), round((t2 - t1) * 1000), round((t3 - t2) * 1000)],
                }, default=float) + "\n")
                if n % 50 == 0:
                    print(n, flush=True)


if __name__ == "__main__":
    main()
