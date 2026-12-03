-- Clones de Facebook en la referencia de precio (2026-12-03). Solo lectura.
--
-- Para cada aviso activo de un modelo que tiene alguna familia de Facebook
-- (misma fuente, título sin el año del principio, precio, moneda y km, 2 o más
-- en el pool de algún aviso), rehace comparables() dos veces sobre
-- comparable_listings():
--   before: el cuerpo de 20261215120000 (hoy);
--   after:  el de 20270130120000 con once_sources = ["facebook"]: una por
--           familia (la de menor id) y sin la familia del propio aviso.
-- Una fila por aviso y escenario (CSV); el resumen sale de
-- docs/sql/medir_clones_resumen.py.
--
-- Muestra: uno de cada 25 avisos por id (multiplicar por 25) más el 120257.
-- Uso (VPS, solo lectura), por tramos de ids: el pooler corta una sentencia a
-- los 2 minutos.
--   for lo in $(seq 0 4000 200000); do
--     psql "$DATABASE_URL" -A -F, -t -v lo=$lo -v hi=$((lo+4000)) \
--       -f docs/sql/medir_clones_en_referencia.sql >> clones.csv
--   done
-- Columnas: id, source, make, model, year, price_usd, scenario, rank
-- (1 versión+caja, 2 caja, 3 modelo), n, median.
begin transaction read only;
with cfg as materialized (
  select coalesce((c.value->>'min_n')::int, 5) min_n, coalesce((c.value->>'floor_of_p75')::numeric, 0.35) f
    from (select 1) one left join public.app_config c on c.key = 'comparables'),
models as materialized (
  select distinct lower(x.make) mk, lower(x.model) md
    from public.listings x
   where x.source = 'facebook' and x.make is not null and x.model is not null
     and x.price_usd > 0 and not x.price_partial and x.last_seen_at > now() - interval '30 days'
   group by lower(x.make), lower(x.model), x.price, x.currency, x.mileage_km,
            btrim(regexp_replace(lower(regexp_replace(btrim(x.title), '\s+', ' ', 'g')), '^(19|20)\d\d\s+', ''))
  having count(*) >= 2),
targets as materialized (
  select t.*,
         case when t.source = 'facebook' then concat_ws('|', t.source,
           btrim(regexp_replace(lower(regexp_replace(btrim(t.title), '\s+', ' ', 'g')), '^(19|20)\d\d\s+', '')),
           t.price::text, t.currency, t.mileage_km::text) end as family
    from public.listings t join models m on lower(t.make) = m.mk and lower(t.model) = m.md
   where t.status = 'active' and t.price_usd > 0
     and (t.id % 25 = 0 or t.id = 120257)
     and t.id >= :lo and t.id < :hi)
select t.id, t.source, t.make, t.model, t.year, t.price_usd, r.scenario, r.rank, r.n, round(r.med::numeric, 2) median
  from targets t
  cross join lateral (
    with raw0 as (
      select o.id, o.price_usd,
             lower(o.trim) = lower(t.trim) and o.transmission = t.transmission as l1,
             o.transmission = t.transmission as l2,
             case when o.source = 'facebook'
                       and btrim(regexp_replace(lower(regexp_replace(btrim(o.title), '\s+', ' ', 'g')),
                                                '^(19|20)\d\d\s+', '')) <> ''
                  then concat_ws('|', o.source,
                         btrim(regexp_replace(lower(regexp_replace(btrim(o.title), '\s+', ' ', 'g')), '^(19|20)\d\d\s+', '')),
                         o.price::text, o.currency, o.mileage_km::text) end as family
        from public.comparable_listings(t.id) o),
    raw as (select raw0.*, row_number() over (partition by family order by id) copy from raw0),
    sc as (
      select s.scenario, raw.* from raw cross join (values ('before'), ('after')) s(scenario)
       where s.scenario = 'before' or raw.family is null
          or (raw.copy = 1 and raw.family is distinct from t.family)),
    fl as (select scenario, cfg.f * percentile_cont(0.75) within group (order by price_usd) m
             from sc, cfg group by scenario, cfg.f),
    pool as (select sc.* from sc join fl using (scenario) where sc.price_usd >= fl.m),
    lv as (
      select p.scenario, v.rank, count(*) n, percentile_cont(0.5) within group (order by p.price_usd) med
        from (values (1), (2), (3)) v(rank)
        join pool p on case v.rank when 1 then p.l1 when 2 then p.l2 else true end
       group by 1, 2)
    select distinct on (lv.scenario) lv.* from lv, cfg
     where lv.n >= cfg.min_n or lv.rank = 3 order by lv.scenario, lv.rank) r
 order by t.id, r.scenario;
commit;
