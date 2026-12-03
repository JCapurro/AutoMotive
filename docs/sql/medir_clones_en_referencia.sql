-- Clones de Facebook en la referencia de precio (2026-12-03). Solo lectura.
--
-- Familia de clones: avisos de Facebook con la misma marca, modelo, título (sin
-- el año del principio, en minúsculas y con los espacios juntos), precio y
-- moneda, 2 o más vistos en los últimos 30 días, sin dos kilometrajes que se
-- contradigan. Es lo que el worker une ahora con probable_repost_of
-- (db/repos/listings.find_clone_of).
--
-- Para cada aviso activo de un modelo que tiene alguna familia, rehace
-- comparables() (mismo piso 0,35 × p75, misma cascada y min_n) tres veces:
--   before: como hoy;
--   once:   cada familia cuenta una vez (la de id más bajo en el pool), que es lo
--           que hace comparable_listings() con un reposteo cuyo original vive;
--   none:   ninguna familia cuenta.
-- Una fila por aviso (CSV); el resumen por modelo y el de matches.price_ref
-- salen de docs/sql/medir_clones_resumen.py.
--
-- Los avisos: uno de cada 25 por id (multiplicar los conteos por 25).
-- Uso (VPS, solo lectura), por tramos de ids: el pooler corta una sentencia a
-- los 2 minutos.
--   for lo in $(seq 0 4000 200000); do
--     psql "$DATABASE_URL" -A -F, -t -v lo=$lo -v hi=$((lo+4000)) \
--       -f docs/sql/medir_clones_en_referencia.sql >> clones.csv
--   done
-- Columnas: id, source, make, model, year, price_usd, target_is_clone,
-- scenario, rank (1 versión+caja, 2 caja, 3 modelo), n, clones, median.
begin transaction read only;
with cfg as materialized (
  select coalesce((c.value->>'min_n')::int, 5) min_n, coalesce((c.value->>'floor_of_p75')::numeric, 0.35) f
    from (select 1) one left join public.app_config c on c.key = 'comparables'),
fb as materialized (
  select x.id, lower(x.make) mk, lower(x.model) md, x.mileage_km,
         md5(concat_ws('|', lower(x.make), lower(x.model), x.price::text, x.currency,
             btrim(regexp_replace(lower(regexp_replace(btrim(x.title), '\s+', ' ', 'g')), '^(19|20)\d\d\s+', '')))) fk
    from public.listings x
   where x.source = 'facebook' and x.make is not null and x.model is not null
     and x.price_usd > 0 and not x.price_partial and x.last_seen_at > now() - interval '30 days'),
fams as materialized (
  select mk, md, fk, count(*) n from fb group by 1, 2, 3
  having count(*) >= 2
     -- two stated mileages more than 10 % apart: two cars
     and coalesce(max(mileage_km) <= 1.1 * min(mileage_km), true)),
clone_ids as materialized (select fb.id, fb.fk from fb join fams using (mk, md, fk)),
models as materialized (select distinct mk, md from fams),
targets as materialized (
  select t.* from public.listings t join models m on lower(t.make) = m.mk and lower(t.model) = m.md
   where t.status = 'active' and t.price_usd > 0
     -- one in 25 (by id) plus the 208 of the finding: all of them would be
     -- ~103.000 calls to comparable_listings(); the sample is ~4.100
     and (t.id % 25 = 0 or t.id = 120257)
     -- in id ranges: the pooler cuts a statement at 2 minutes
     and t.id >= :lo and t.id < :hi)
select t.id, t.source, t.make, t.model, t.year, t.price_usd, ci_t.id is not null as target_is_clone,
       r.scenario, r.rank, r.n, r.clones, round(r.med::numeric, 2) median
  from targets t
  left join clone_ids ci_t on ci_t.id = t.id
  cross join lateral (
    with raw as (
      select o.id, o.price_usd,
             lower(o.trim) = lower(t.trim) and o.transmission = t.transmission as l1,
             o.transmission = t.transmission as l2,
             ci.fk, ci.id is not null as clone
        from public.comparable_listings(t.id) o
        left join clone_ids ci on ci.id = o.id),
    rn as (select raw.*, row_number() over (partition by fk order by id) rn from raw),
    sc as (
      select s.scenario, rn.* from rn cross join (values ('before'), ('once'), ('none')) s(scenario)
       where s.scenario = 'before' or not rn.clone or (s.scenario = 'once' and rn.rn = 1)),
    fl as (select scenario, cfg.f * percentile_cont(0.75) within group (order by price_usd) m
             from sc, cfg group by scenario, cfg.f),
    pool as (select sc.* from sc join fl using (scenario) where sc.price_usd >= fl.m),
    lv as (
      select p.scenario, v.rank, count(*) n, percentile_cont(0.5) within group (order by p.price_usd) med,
             count(*) filter (where p.clone) clones
        from (values (1), (2), (3)) v(rank)
        join pool p on case v.rank when 1 then p.l1 when 2 then p.l2 else true end
       group by 1, 2)
    select distinct on (lv.scenario) lv.* from lv, cfg
     where lv.n >= cfg.min_n or lv.rank = 3 order by lv.scenario, lv.rank) r
 order by t.id, r.scenario;
commit;
