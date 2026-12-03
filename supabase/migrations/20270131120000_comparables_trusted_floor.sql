-- Piso anclado a las fuentes confiables en la referencia de precio (2026-12-03).
--
-- With Facebook copies counted once (20270130120000, once_sources on since
-- 2026-12-03) a recent Peugeot 208 could still get a reference of ~USD 5.400:
-- Facebook down payments and bait ads that are not exact copies (each its own
-- title and price, ARS 5 to 9 million, no km) are most of the pool in those
-- segments, and the 0.35 × p75 floor is taken over that same pool, so it does
-- not cut them. Listing 39535 (2022 Feline automatic at USD 14.715) had 88
-- comparables at its trim+transmission level, all Facebook, 79 below USD 6.500.
-- Text rules (PR #213) reach ~65 of the 1.726 such 208s; 1.325 have no
-- description.
--
-- Now comparables(), after counting families once and before the p75 floor,
-- takes the median of the comparables from app_config.comparables.
-- confirm_sources (Mercado Libre, RosarioGarage and the small dealer sites,
-- each already confirmed alive by comparable_listings()) and, when there are
-- at least trusted_floor.min_n of them, leaves out every comparable below
-- trusted_floor.ratio × that median, whatever its source. The anchor is taken
-- over the whole pool (all trims, the year window), the same set the p75 floor
-- reads. With fewer trusted comparables, or a target without a year (its pool
-- spans every year), nothing changes.
--
-- Off until trusted_floor says so (absent, not an object, or a ratio outside
-- (0, 1) = today's result):
--   update public.app_config
--      set value = value || '{"trusted_floor": {"ratio": 0.5, "min_n": 10}}'
--    where key = 'comparables';   -- with Juan's OK and its admin_config_audit row
--
-- Not changed: comparable_listings() and comparable_pool() (the listing page's
-- four examples), price_pool(), dealer_market_ref() / dealer_market_listings()
-- and the worker's Python twin of this reference
-- (intelligence/fair_value._cohort_median, shadow only).
-- No SCORING_VERSION bump: the 6-hourly rescore refills matches.price_ref.
-- Same signature, keys and grants as 20270130120000_comparables_once_per_family.sql.
-- Rollback: remove the key (value - 'trusted_floor'); the code: re-apply the
-- comparables() body of 20270130120000_comparables_once_per_family.sql.

create or replace function public.comparables(
  p_listing_id   bigint,
  p_min_n        integer default null,
  p_year_tol     integer default null,
  p_km_tol_pct   numeric default null,
  p_max_age_days integer default null
) returns jsonb
language sql
stable
set search_path = ''
as $$
  with cfg as (
    select coalesce(p_min_n, (c.value->>'min_n')::integer, 5) as min_n,
           coalesce((c.value->>'floor_of_p75')::numeric, 0.35) as floor_of_p75,
           case when jsonb_typeof(c.value->'once_sources') = 'array'
                then c.value->'once_sources' else '[]'::jsonb end as once_sources,
           case when jsonb_typeof(c.value->'confirm_sources') = 'array'
                then c.value->'confirm_sources' else '[]'::jsonb end as confirm_sources,
           -- null = off: no object, no number, or a ratio that is not a fraction.
           case when jsonb_typeof(c.value->'trusted_floor'->'ratio') = 'number'
                 and (c.value->'trusted_floor'->>'ratio')::numeric > 0
                 and (c.value->'trusted_floor'->>'ratio')::numeric < 1
                then (c.value->'trusted_floor'->>'ratio')::numeric end as trusted_ratio,
           case when jsonb_typeof(c.value->'trusted_floor'->'min_n') = 'number'
                then greatest((c.value->'trusted_floor'->>'min_n')::numeric, 1) else 10 end as trusted_min_n
      from (select 1) as one
      left join public.app_config c on c.key = 'comparables'
  ),
  target as (
    select l.*,
           case when cfg.once_sources ? l.source then concat_ws('|', l.source,
                  btrim(regexp_replace(lower(regexp_replace(btrim(l.title), '\s+', ' ', 'g')), '^(19|20)\d\d\s+', '')),
                  l.price::text, l.currency, l.mileage_km::text) end as family
      from public.listings l cross join cfg
     where l.id = p_listing_id and l.make is not null and l.model is not null
  ),
  raw0 as (
    select o.id, o.price_usd, o.mileage_km, o.source, o.price, o.currency,
           lower(o.trim) = lower(t.trim) and o.transmission = t.transmission as same_trim_transmission,
           o.transmission = t.transmission                                    as same_transmission,
           coalesce(o.seller_type = 'dealer' or o.dealer_inferred, false)     as is_dealer,
           coalesce(o.seller_type = 'private' and not o.dealer_inferred, false) as is_private,
           -- The title a clone repeats, only for once_sources (one regexp pass per row).
           case when cfg.once_sources ? o.source then
             btrim(regexp_replace(lower(regexp_replace(btrim(o.title), '\s+', ' ', 'g')), '^(19|20)\d\d\s+', ''))
           end as title_key,
           t.family as target_family
      from target t
     cross join cfg
     cross join public.comparable_listings(p_listing_id, p_year_tol, p_km_tol_pct, p_max_age_days) o
  ),
  raw1 as (
    -- A clone's family: null outside once_sources and for a title that is only a year.
    select raw0.*,
           case when raw0.title_key <> '' then concat_ws('|', raw0.source, raw0.title_key, raw0.price::text,
                                                         raw0.currency, raw0.mileage_km::text) end as family
      from raw0
  ),
  raw as (
    select r.* from (
      select raw1.*, row_number() over (partition by raw1.family order by raw1.id) as copy
        from raw1) r
     where r.family is null
        or (r.copy = 1 and r.family is distinct from r.target_family)
  ),
  -- The trusted sources' median, the anchor of the floor below (null when off or too few).
  -- Not for a target without a year: its pool spans every year, and old real cars sit below half
  -- of that median (most of the trusted cars the floor would cut in the measurement were there).
  trusted_floor as materialized (
    select case when count(*) >= cfg.trusted_min_n
                then cfg.trusted_ratio * percentile_cont(0.5) within group (order by raw.price_usd) end as min_usd
      from raw cross join cfg cross join target t
     where cfg.trusted_ratio is not null and t.year is not null and cfg.confirm_sources ? raw.source
     group by cfg.trusted_ratio, cfg.trusted_min_n
  ),
  anchored as (
    select raw.* from raw
      left join trusted_floor on true
     where trusted_floor.min_usd is null or raw.price_usd >= trusted_floor.min_usd
  ),
  -- Materialized: inlined, the planner may aggregate it again for every comparable (10x slower).
  price_floor as materialized (
    select cfg.floor_of_p75 * percentile_cont(0.75) within group (order by anchored.price_usd) as min_usd
      from anchored cross join cfg
     group by cfg.floor_of_p75
  ),
  pool as (
    select anchored.* from anchored
      left join price_floor on true
     where price_floor.min_usd is null or anchored.price_usd >= price_floor.min_usd
  ),
  levels as (
    select v.rank, v.level_used,
           count(p.price_usd)                                              as n,
           percentile_cont(0.5)  within group (order by p.price_usd)       as median,
           percentile_cont(0.25) within group (order by p.price_usd)       as p25,
           percentile_cont(0.75) within group (order by p.price_usd)       as p75,
           percentile_cont(0.5)  within group (order by p.mileage_km)      as median_km,
           count(p.price_usd) filter (where p.is_dealer)                   as dealer_n,
           percentile_cont(0.5)  within group (order by p.price_usd) filter (where p.is_dealer)  as dealer_median,
           count(p.price_usd) filter (where p.is_private)                  as private_n,
           percentile_cont(0.5)  within group (order by p.price_usd) filter (where p.is_private) as private_median
      from (values (1, 'trim_transmission'), (2, 'transmission'), (3, 'model')) as v (rank, level_used)
      left join pool p
        on case v.rank when 1 then p.same_trim_transmission
                       when 2 then p.same_transmission
                       else true end
     group by v.rank, v.level_used
  )
  select jsonb_build_object(
           'median',     round(lv.median::numeric, 2),
           'p25',        round(lv.p25::numeric, 2),
           'p75',        round(lv.p75::numeric, 2),
           'median_km',  round(lv.median_km::numeric),
           'n',          lv.n,
           'diff_pct',   case when lv.median > 0 and t.price_usd > 0
                              then round((1 - t.price_usd / lv.median::numeric) * 100, 2) end,
           'level_used', lv.level_used,
           'dealer_median',  round(lv.dealer_median::numeric, 2),
           'dealer_n',       lv.dealer_n,
           'private_median', round(lv.private_median::numeric, 2),
           'private_n',      lv.private_n)
    from levels lv
   cross join cfg
   cross join target t
   where lv.n >= cfg.min_n or lv.rank = 3
   order by lv.rank
   limit 1
$$;

comment on function public.comparables(bigint, integer, integer, numeric, integer) is
  'Price Intelligence v2 (sección 6.2): median/p25/p75 of comparable_listings() in USD with the '
  'trim+transmission → transmission → model cascade, plus dealer/private n and median at the chosen level '
  '(F-02 paso 3; dealer = seller_type dealer or dealer_inferred). For the sources in '
  'app_config.comparables.once_sources a family (same source, title without its leading year, price, currency '
  'and km) counts once and the target''s own family not at all. For a target with a year and at least '
  'trusted_floor.min_n comparables from confirm_sources, those below trusted_floor.ratio × their median are left out (absent = off). Then '
  'comparables below app_config.comparables.floor_of_p75 (default 0.35) × the pool''s p75 are left out. '
  'Stored in matches.price_ref.';
