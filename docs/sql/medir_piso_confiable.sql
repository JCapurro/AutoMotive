-- Piso anclado a fuentes confiables en comparables() (2026-12-03). Solo lectura.
--
-- For each target, rebuilds comparables() over comparable_listings() with the
-- Facebook families counted once (as in prod since 2026-12-03) and seven
-- scenarios: cur (today), A<r>k<K> (trusted floor: with at least K
-- confirm_sources comparables, out below r × their median) and B<K> (Facebook
-- without km out when the pool has at least K comparables with km). Also the
-- trusted median of the target's model and year (confirm_sources, active,
-- 0.35 × p75 floor), to judge the result. The migration's final rule is A50k5
-- applied only to targets with a year.
--
-- Usage (VPS, read-only), __TARGETS__ replaced by a filter on t, in chunks of
-- ~20 ids (the pooler cuts a statement at 2 minutes):
--   PGOPTIONS='-c default_transaction_read_only=on' psql "$DATABASE_URL" -A -F, \
--     -c "$(sed "s#__TARGETS__#t.id in ($ids)#" docs/sql/medir_piso_confiable.sql)"
-- Summary: python docs/sql/medir_piso_confiable_resumen.py out.csv [--models]
with cfg as materialized (
  select coalesce((c.value->>'min_n')::int, 5) min_n, coalesce((c.value->>'floor_of_p75')::numeric, 0.35) f,
         c.value->'confirm_sources' cs
    from public.app_config c where c.key = 'comparables'),
sc(name, kind, r, k) as (values ('cur','-',0::numeric,0), ('A50k5','A',0.5,5), ('A50k10','A',0.5,10),
                                ('A60k5','A',0.6,5), ('A60k10','A',0.6,10), ('B5','B',0,5), ('B10','B',0,10)),
targets as materialized (
  select t.*,
         case when t.source = 'facebook' then concat_ws('|', t.source,
           btrim(regexp_replace(lower(regexp_replace(btrim(t.title), '\s+', ' ', 'g')), '^(19|20)\d\d\s+', '')),
           t.price::text, t.currency, t.mileage_km::text) end as family
    from public.listings t
   where __TARGETS__),
rel as materialized (  -- trusted median per model and year (confirm_sources, floor 0.35 x p75)
  with y as (
    select lower(l.make) mk, lower(l.model) md, l.year, l.price_usd
      from public.listings l, cfg
     where (lower(l.make), lower(l.model)) in (select distinct lower(make), lower(model) from targets)
       and cfg.cs ? l.source and l.status = 'active' and l.price_usd > 0 and not l.price_partial
       and l.last_seen_at > now() - interval '30 days'),
  q as (select mk, md, year, 0.35 * percentile_cont(0.75) within group (order by price_usd) fl from y group by 1, 2, 3)
  select y.mk, y.md, y.year, percentile_cont(0.5) within group (order by y.price_usd) rel_med, count(*) rel_n
    from y join q using (mk, md, year) where y.price_usd >= q.fl
   group by 1, 2, 3)
select t.id, t.source, lower(t.make) mk, lower(t.model) md, t.year, round(t.price_usd) price_usd, t.mileage_km is null nokm,
       round(rel.rel_med) rel_med, x.*
  from targets t cross join cfg
  left join rel on rel.mk = lower(t.make) and rel.md = lower(t.model) and rel.year = t.year
 cross join lateral (
  with raw0 as materialized (
    select o.id, o.price_usd, o.mileage_km, o.source,
           lower(o.trim) = lower(t.trim) and o.transmission = t.transmission l1,
           o.transmission = t.transmission l2,
           cfg.cs ? o.source conf,
           case when o.source = 'facebook'
                 and btrim(regexp_replace(lower(regexp_replace(btrim(o.title), '\s+', ' ', 'g')), '^(19|20)\d\d\s+', '')) <> ''
                then concat_ws('|', o.source,
                  btrim(regexp_replace(lower(regexp_replace(btrim(o.title), '\s+', ' ', 'g')), '^(19|20)\d\d\s+', '')),
                  o.price::text, o.currency, o.mileage_km::text) end fam
      from public.comparable_listings(t.id) o),
  raw as materialized (
    select * from (select raw0.*, row_number() over (partition by fam order by id) cp from raw0) z
     where fam is null or (cp = 1 and fam is distinct from t.family)),
  anc as (select count(*) filter (where conf) nc,
                 percentile_cont(0.5) within group (order by price_usd) filter (where conf) mc,
                 count(*) filter (where mileage_km is not null) nk,
                 count(*) filter (where conf) conf_raw
            from raw)
  select s.name sc, y.rank, y.n, round(y.med) med, y.conf_in, anc.nc, round(anc.mc) mc, y.fb_in, y.n_all
    from sc s cross join anc
   cross join lateral (
     with f as (
       select raw.* from raw
        where case s.kind
                when 'A' then not (anc.nc >= s.k and raw.price_usd < s.r * anc.mc)
                when 'B' then not (anc.nk >= s.k and raw.source = 'facebook' and raw.mileage_km is null)
                else true end),
     fl as (select cfg.f * percentile_cont(0.75) within group (order by price_usd) m from f),
     p as (select f.* from f, fl where fl.m is null or f.price_usd >= fl.m),
     lv as (select v.rank, count(p.price_usd) n, percentile_cont(0.5) within group (order by p.price_usd) med
              from (values (1), (2), (3)) v(rank)
              left join p on case v.rank when 1 then p.l1 when 2 then p.l2 else true end
             group by v.rank)
     select lv.rank, lv.n, lv.med,
            (select count(*) from p where conf) conf_in,
            (select count(*) from p where source = 'facebook') fb_in,
            (select count(*) from p) n_all
       from lv where lv.n >= cfg.min_n or lv.rank = 3 order by lv.rank limit 1) y
 ) x
 order by t.id, x.sc;
