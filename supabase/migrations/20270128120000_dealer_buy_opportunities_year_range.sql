-- «Qué comprar» showed «Volkswagen Golf 2015 a 2014» on 2026-12-02: the «desde» above
-- the «hasta». dealer_buy_opportunities() takes the median of the searches' year_min and,
-- apart, the median of their year_max. Searches whose ranges don't overlap (or that give
-- only a «desde» or only a «hasta») cross them: «desde 2015» ×3 and «hasta 2014» ×3 give
-- 2015 and 2014. The supply count then filtered year >= 2015 and <= 2014: always 0.
--
-- Fix, nothing else changes:
-- * a search typed backwards (year_min 2020, year_max 2018) counts as 2018-2020;
-- * when both medians are shown and cross, the row shows the range between them
--   (2014 a 2015), and the supply count uses that range too.
--
-- Same function as 20270125120000_dealer_buy_opportunities_fast.sql otherwise (no index,
-- no dealer_json_int change). Rollback: re-run dealer_buy_opportunities from that file.

create or replace function public.dealer_buy_opportunities()
returns table (make text, model text, searches integer, active_searches jsonb,
               year_from integer, year_to integer, budget numeric, budget_currency text,
               supply_total integer, supply_near integer)
language plpgsql stable security definer set search_path = '' as $$
#variable_conflict use_column
declare
  v_dealer bigint := public.dealer_require_approved();
  v_min    integer := (public.dealer_program() ->> 'demand_min_count')::integer;
  v_blue   numeric := public.dealer_blue_rate();
  v_d      public.dealers;
begin
  select d.* into v_d from public.dealers d where d.id = v_dealer;

  return query
  with base as (
    select sp.user_id, sp.enabled, sp.filters as f, sp.origin_lat, sp.origin_lon, sp.radius_km,
           btrim(sp.filters ->> 'model') as s_model,
           case when jsonb_typeof(sp.filters -> 'make') = 'string' then nullif(btrim(sp.filters ->> 'make'), '') end
             as s_make
      from public.search_profiles sp
      join public.profiles pr on pr.id = sp.user_id
     where (sp.enabled or sp.created_at >= now() - interval '90 days')
       and jsonb_typeof(sp.filters -> 'model') = 'string'
       and btrim(sp.filters ->> 'model') <> ''
       and pr.role <> 'admin'
       and not exists (select 1 from public.dealer_members m
                        where m.dealer_id = v_dealer and m.user_id = sp.user_id)
  ), parsed as (
    select b.*,
           -- Same readings as dealer_demand: guarded, never a failing cast.
           coalesce(public.dealer_json_int(b.f -> 'year_min'),
                    case when jsonb_typeof(b.f -> 'years') = 'array'
                         then (select min(public.dealer_json_int(y)) from jsonb_array_elements(b.f -> 'years') y) end)
             as year_lo,
           coalesce(public.dealer_json_int(b.f -> 'year_max'),
                    case when jsonb_typeof(b.f -> 'years') = 'array'
                         then (select max(public.dealer_json_int(y)) from jsonb_array_elements(b.f -> 'years') y) end)
             as year_hi,
           public.dealer_json_number(b.f -> 'price_max') as price_max,
           case when jsonb_typeof(b.f -> 'currency') = 'string' and upper(b.f ->> 'currency') in ('ARS', 'USD')
                then upper(b.f ->> 'currency') end as s_currency,
           case when jsonb_typeof(b.f -> 'seller_types') = 'array'
                then (b.f -> 'seller_types' ? 'private') and not (b.f -> 'seller_types' ? 'dealer')
                else false end as private_only
      from base b
  ), zoned as (
    select p.*,
           coalesce(p.s_currency, case when p.price_max >= 1000000 then 'ARS' else 'USD' end) as cur,
           z.zones, z.hits
      from parsed p
     cross join lateral (
       select count(*) as zones,
              count(*) filter (where public.haversine_km(zz.lat, zz.lon, v_d.lat, v_d.lon) <= zz.radius) as hits
         from (select p.origin_lat as lat, p.origin_lon as lon, p.radius_km::double precision as radius
                where p.radius_km > 0 and p.origin_lat is not null and p.origin_lon is not null
               union all
               select public.dealer_json_number(e -> 'lat')::double precision,
                      public.dealer_json_number(e -> 'lon')::double precision,
                      public.dealer_json_number(e -> 'radius_km')::double precision
                 from jsonb_array_elements(case when jsonb_typeof(p.f -> 'extra_locations') = 'array'
                                                then p.f -> 'extra_locations' else '[]'::jsonb end) e
                where public.dealer_json_number(e -> 'lat') is not null
                  and public.dealer_json_number(e -> 'lon') is not null
                  and public.dealer_json_number(e -> 'radius_km') > 0) zz
     ) z
  ), kept as materialized (
    select k.*,
           case when k.price_max is null or k.price_max <= 0 then null
                when k.cur = 'USD' then k.price_max
                else k.price_max / nullif(v_blue, 0) end as max_usd,
           -- A range typed backwards (2020 to 2018) is 2018 to 2020.
           case when k.year_lo > k.year_hi then k.year_hi else k.year_lo end as s_lo,
           case when k.year_lo > k.year_hi then k.year_lo else k.year_hi end as s_hi
      from zoned k
     where (k.zones = 0 or k.hits > 0) and not k.private_only
  ), grouped as (
    select lower(k.s_model) as g_model,
           mode() within group (order by k.s_model) as d_model,
           mode() within group (order by k.s_make) as d_make,
           count(*)::integer as n_searches,
           count(distinct k.user_id)::integer as n_people,
           count(*) filter (where k.enabled)::integer as n_active,
           count(distinct k.user_id) filter (where k.enabled)::integer as p_active,
           count(distinct k.user_id) filter (where k.s_lo is not null) as p_lo,
           percentile_disc(0.5) within group (order by k.s_lo) as med_lo,
           count(distinct k.user_id) filter (where k.s_hi is not null) as p_hi,
           percentile_disc(0.5) within group (order by k.s_hi) as med_hi,
           count(distinct k.user_id) filter (where k.max_usd is not null) as p_budget,
           (percentile_cont(0.5) within group (order by k.max_usd))::numeric as med_usd,
           mode() within group (order by k.cur) filter (where k.max_usd is not null) as g_cur
      from kept k
     group by lower(k.s_model)
  ), shown as materialized (
    select g.*,
           -- Each median is taken on its own, so they can cross (searches «desde 2015»
           -- and others «hasta 2014»): then the range between them, never «2015 a 2014».
           case when g.p_lo >= v_min then
             case when g.p_hi >= v_min then least(g.med_lo, g.med_hi) else g.med_lo end end as y_from,
           case when g.p_hi >= v_min then
             case when g.p_lo >= v_min then greatest(g.med_lo, g.med_hi) else g.med_hi end end as y_to,
           case when g.p_budget >= v_min and g.med_usd is not null then
             case when g.g_cur = 'ARS' and v_blue is not null then round(g.med_usd * v_blue / 500000) * 500000
                  else round(g.med_usd / 500) * 500 end end as b_amount,
           case when g.p_budget >= v_min and g.med_usd is not null then
             case when g.g_cur = 'ARS' and v_blue is not null then 'ARS' else 'USD' end end as b_cur
      from grouped g
     where g.n_people >= v_min
       -- Not in my stock (available or reserved), by model.
       and not exists (select 1 from public.dealer_stock_items i
                        left join public.listings l on l.id = i.listing_id
                        where i.dealer_id = v_dealer and i.status in ('available', 'reserved')
                          and lower(btrim(coalesce(l.model, i.model))) = g.g_model)
  ), top as materialized (
    -- The 30 rows the page shows, plus any tied with the 30th on searches and
    -- people (the supply total decides among them below).
    select s.* from shown s
     order by s.n_searches desc, s.n_people desc
     fetch first 30 rows with ties
  ), sup as materialized (
    select t.g_model,
           count(*)::integer as total,
           -- The box (0,5° is 55 km) only spares haversine_km where it can't be <= 50.
           count(*) filter (where o.lat is not null and o.lon is not null
                              and abs(o.lat - v_d.lat) <= 0.5
                              and abs(o.lon - v_d.lon) <= 0.5 / greatest(cos(radians(v_d.lat)), 0.01)
                              and public.haversine_km(o.lat, o.lon, v_d.lat, v_d.lon) <= 50)::integer as near
      from top t
      join public.listings o on lower(o.model) = t.g_model
     where (t.d_make is null or lower(o.make) = lower(t.d_make))
       and (t.y_from is null or o.year >= t.y_from)
       and (t.y_to is null or o.year <= t.y_to)
       and o.status = 'active'
       and o.last_seen_at >= now() - interval '30 days'
       and o.source <> 'directo'
       and not (o.attributes ? '_not_vehicle')
     group by t.g_model
  )
  select s.d_make, s.d_model, s.n_searches,
         public.dealer_demand_level(jsonb_build_object('searches', s.n_active, 'people', s.p_active), v_min),
         s.y_from, s.y_to, s.b_amount, s.b_cur,
         coalesce(sup.total, 0), coalesce(sup.near, 0)
    from top s
    left join sup on sup.g_model = s.g_model
   order by s.n_searches desc, s.n_people desc, coalesce(sup.total, 0), s.d_model
   limit 30;
end $$;

notify pgrst, 'reload schema';
