-- Agencias: the stock against the market is part of the agencies' plan (Pro).
--
-- Juan, 31/12: «el stock contra el mercado es solo del plan de agencia». Since
-- 20270104120000 an agency without Pro active (dealers.approved_at null) kept its
-- prices against the market and lost only the demand and the sending to buyers.
-- Now it keeps its own stock (loading, photos, status, days, cost and margin) and
-- everything measured against other listings needs the plan:
--
--   dealer_stock_insights()    market and model_days_to_sell are {"approved": false},
--                              like demand (market keeps the blue rate, for the
--                              agency's own margin); the rest of the row is the same
--   dealer_price_context()     raises not_approved (public.dealer_require_plan())
--   dealer_market_listings()   raises not_approved
--   dealer_alert_scan()        no rows: every alert compares with the market or the demand
--
-- The condition is the one demand already has, approved_at: a paused agency
-- (dealers.status) with its plan active still sees its panel. The bodies are the
-- live ones (20270102120000, 20270101120000, 20270122120000) otherwise unchanged.
-- The web asks for none of this without the plan, with or without this migration:
-- deploy it first, so the panel never says «Sin comparables» to an agency without Pro.
--
-- Rollback: re-create the four functions from those migrations;
-- drop function public.dealer_require_plan().

create function public.dealer_require_plan() returns bigint
language plpgsql stable security definer set search_path = '' as $$
declare
  v_id bigint := public.dealer_require_member();
begin
  if not exists (select 1 from public.dealers d where d.id = v_id and d.approved_at is not null) then
    raise exception 'not_approved' using errcode = 'P0001';
  end if;
  return v_id;
end $$;

revoke all on function public.dealer_require_plan() from public, anon, authenticated;

comment on function public.dealer_require_plan() is
  'The agency of the signed-in member, only while its plan is active (dealers.approved_at); not_approved otherwise.';

create or replace function public.dealer_stock_insights()
returns table (item_id bigint, listing_id bigint, origin text, status text, sync_state text,
               make text, model text, "trim" text, year integer, mileage_km integer,
               price numeric, currency text, price_usd numeric,
               confirmed_at timestamptz, confirm_due_at timestamptz,
               hidden_reason text,
               market jsonb, days_in_stock integer, model_days_to_sell jsonb, demand jsonb)
language plpgsql stable security definer set search_path = '' as $$
#variable_conflict use_column
declare
  v_dealer   bigint := public.dealer_require_member();
  v_prog     jsonb := public.dealer_program();
  v_days     integer := (v_prog ->> 'manual_confirm_days')::integer;
  v_min      integer := (v_prog ->> 'demand_min_count')::integer;
  v_blue     numeric := public.dealer_blue_rate();
  v_d        public.dealers;
  v_members  uuid[];
begin
  select d.* into v_d from public.dealers d where d.id = v_dealer;
  select coalesce(array_agg(m.user_id), '{}'::uuid[]) into v_members
    from public.dealer_members m where m.dealer_id = v_dealer;

  return query
  with base as (
    select i.id as b_item_id, l.id as b_listing_id, i.origin as b_origin, i.status as b_status,
           i.sync_state as b_sync_state, i.created_at as b_created_at,
           case when l.id is not null then l.make else i.make end as b_make,
           case when l.id is not null then l.model else i.model end as b_model,
           case when l.id is not null then l.trim else i.trim end as b_trim,
           case when l.id is not null then l.year else i.year end as b_year,
           case when l.id is not null then l.mileage_km else i.mileage_km end as b_km,
           case when l.id is not null then l.price else i.price end as b_price,
           case when l.id is not null then l.currency else i.currency end as b_currency,
           case when i.origin = 'sync' then l.dealer_confirmed_at else i.confirmed_at end as b_confirmed_at,
           -- No listing yet, or its listing ended (the worker makes it again):
           -- not sent, whatever the gate would say of the ended row.
           case when l.id is null or l.status <> 'active' then 'pending_sync'
                else public.dealer_listing_hidden(l.source, l.dealer_id, l.dealer_status, l.dealer_confirmed_at)
           end as b_hidden,
           coalesce(l.source, 'directo') as b_source,
           coalesce(i.in_stock_since,
                    (l.published_at at time zone 'America/Argentina/Buenos_Aires')::date,
                    (i.created_at at time zone 'America/Argentina/Buenos_Aires')::date) as b_since
      from public.dealer_stock_items i
      left join public.listings l on l.id = i.listing_id
     where i.dealer_id = v_dealer and i.status <> 'archived'
  ), priced as (
    select b.*,
           case when b.b_price is null or b.b_price <= 0 then null
                when b.b_currency = 'USD' then b.b_price
                when b.b_currency = 'ARS' then round(b.b_price / nullif(v_blue, 0), 2)
           end as b_price_usd
      from base b
  )
  select p.b_item_id, p.b_listing_id, p.b_origin, p.b_status, p.b_sync_state,
         p.b_make, p.b_model, p.b_trim, p.b_year, p.b_km,
         p.b_price, p.b_currency, p.b_price_usd,
         p.b_confirmed_at,
         case when p.b_origin in ('manual', 'sheet') and p.b_confirmed_at is not null
              then p.b_confirmed_at + make_interval(days => v_days) end,
         p.b_hidden,
         -- the blue rate stays: the agency's own margin converts its cost with it
         case when v_d.approved_at is null then jsonb_build_object('approved', false, 'blue', v_blue)
              else public.dealer_market_ref(p.b_make, p.b_model, p.b_year, p.b_price_usd, p.b_listing_id, p.b_km, p.b_trim) end,
         ((now() at time zone 'America/Argentina/Buenos_Aires')::date - p.b_since)::integer,
         case when v_d.approved_at is null then '{"approved": false}'::jsonb
              else public.dealer_model_days_to_sell(p.b_make, p.b_model, p.b_year) end,
         case when v_d.approved_at is null then '{"approved": false}'::jsonb
              else (select jsonb_build_object(
                             'approved', true, 'window_days', 90, 'min_count', v_min,
                             'levels', jsonb_build_object(
                                         'model', public.dealer_demand_level(r.raw -> 'model', v_min),
                                         'fits', public.dealer_demand_level(r.raw -> 'fits', v_min),
                                         'zone', public.dealer_demand_level(r.raw -> 'zone', v_min),
                                         'active_zone', public.dealer_demand_level(r.raw -> 'active_zone', v_min)))
                      from (select public.dealer_demand(p.b_make, p.b_model, p.b_year, p.b_price, p.b_currency,
                                                        p.b_km, v_d.lat, v_d.lon, v_members, p.b_source) as raw) r)
         end
    from priced p
   order by p.b_created_at, p.b_item_id;
end $$;

create or replace function public.dealer_price_context()
returns table (item_id bigint, context jsonb)
language plpgsql stable security definer set search_path = '' as $$
#variable_conflict use_column
declare
  v_dealer bigint := public.dealer_require_plan();
begin
  return query
  with base as (
    select i.id as b_item_id, l.id as b_listing_id,
           case when l.id is not null then l.make else i.make end as b_make,
           case when l.id is not null then l.model else i.model end as b_model,
           nullif(lower(btrim(case when l.id is not null then l.trim else i.trim end)), '') as b_trim,
           case when l.id is not null then l.year else i.year end as b_year,
           case when l.id is not null then l.mileage_km else i.mileage_km end as b_km
      from public.dealer_stock_items i
      left join public.listings l on l.id = i.listing_id
     where i.dealer_id = v_dealer and i.status in ('available', 'reserved')
  )
  select b.b_item_id,
         (select jsonb_build_object(
                   'km', b.b_km,
                   'km_n', count(o.mileage_km)::integer,
                   'km_median', round(percentile_cont(0.5) within group (order by o.mileage_km)
                                        filter (where o.mileage_km is not null)::numeric)::integer,
                   'same_year', jsonb_build_object(
                     'n', (count(*) filter (where o.year = b.b_year))::integer,
                     'median', round(percentile_cont(0.5) within group (order by o.price_usd)
                                       filter (where o.year = b.b_year)::numeric, 2)),
                   -- Same use: within 20 % of the car's km, or 15.000 km for a car with few.
                   'similar_km', jsonb_build_object(
                     'n', (count(*) filter (where k.near))::integer,
                     'median', round(percentile_cont(0.5) within group (order by o.price_usd)
                                       filter (where k.near)::numeric, 2)),
                   'closest', jsonb_build_object(
                     'n', (count(*) filter (where k.near and o.year = b.b_year))::integer,
                     'median', round(percentile_cont(0.5) within group (order by o.price_usd)
                                       filter (where k.near and o.year = b.b_year)::numeric, 2)),
                   'same_trim', jsonb_build_object(
                     'n', (count(*) filter (where k.same_trim))::integer,
                     'median', round(percentile_cont(0.5) within group (order by o.price_usd)
                                       filter (where k.same_trim)::numeric, 2)),
                   'dealers', jsonb_build_object(
                     'n', (count(*) filter (where o.seller_type = 'dealer'))::integer,
                     'median', round(percentile_cont(0.5) within group (order by o.price_usd)
                                       filter (where o.seller_type = 'dealer')::numeric, 2)))
            from public.listings o
           cross join lateral (
                  select coalesce(b.b_km is not null and o.mileage_km is not null
                                  and abs(o.mileage_km - b.b_km) <= greatest(15000, b.b_km * 0.2), false) as near,
                         coalesce(b.b_trim is not null and lower(btrim(o.trim)) = b.b_trim, false) as same_trim) k
           where lower(o.make) = lower(b.b_make) and lower(o.model) = lower(b.b_model)
             and o.year between b.b_year - 1 and b.b_year + 1
             and o.status = 'active'
             and o.last_seen_at >= now() - interval '30 days'
             and o.price_usd > 0 and not o.price_partial
             and o.source <> 'directo'
             and o.id is distinct from b.b_listing_id
             and not (o.attributes ? '_not_vehicle'))
    from base b
   order by b.b_item_id;
end $$;

create or replace function public.dealer_market_listings(p_item_id bigint)
returns table (listing_id bigint, source text, url text, title text, "trim" text, year integer,
               mileage_km integer, price numeric, currency text, price_usd numeric,
               location_text text, seller_type text, first_seen_at timestamptz, in_ref boolean,
               market_n integer, ref_n integer, model_sample boolean, ref_sample boolean)
language plpgsql stable security definer set search_path = '' as $$
#variable_conflict use_column
declare
  v_dealer bigint := public.dealer_require_plan();
  v_make text; v_model text; v_year integer; v_listing bigint; v_km integer; v_trim text;
  v_basis text; v_tol integer;
  c_sample constant integer := 500;
begin
  select case when l.id is not null then l.make else i.make end,
         case when l.id is not null then l.model else i.model end,
         case when l.id is not null then l.year else i.year end,
         l.id,
         case when l.id is not null then l.mileage_km else i.mileage_km end,
         nullif(lower(btrim(case when l.id is not null then l.trim else i.trim end)), '')
    into v_make, v_model, v_year, v_listing, v_km, v_trim
    from public.dealer_stock_items i
    left join public.listings l on l.id = i.listing_id
   where i.id = p_item_id and i.dealer_id = v_dealer;
  if not found then
    raise exception 'not_found' using errcode = 'P0001';
  end if;
  select r.ref ->> 'basis', (r.ref ->> 'km_tol')::integer into v_basis, v_tol
    from (select public.dealer_market_ref(v_make, v_model, v_year, null, v_listing, v_km, v_trim) as ref) r;

  return query
  with pool as (
    select o.id, o.source, o.url, o.title, o.trim, o.year, o.mileage_km, o.price, o.currency, o.price_usd,
           o.location_text, o.seller_type, o.first_seen_at,
           v_basis = 'model'
             or (coalesce(o.mileage_km is not null and abs(o.mileage_km - v_km) <= v_tol, false)
                 and (v_basis = 'km' or coalesce(lower(btrim(o.trim)) = v_trim, false))) as in_ref
      from public.listings o
     where lower(o.make) = lower(v_make) and lower(o.model) = lower(v_model)
       and o.year between v_year - 1 and v_year + 1
       and o.status = 'active'
       and o.last_seen_at >= now() - interval '30 days'
       and o.price_usd > 0 and not o.price_partial
       and o.source <> 'directo'
       and o.id is distinct from v_listing
       and not (o.attributes ? '_not_vehicle')),
  ranked as (
    select p.*,
           (row_number() over (order by p.price_usd, p.id) - 1)::integer as rn,
           (count(*) over ())::integer as n,
           -- the web counts a null in_ref as reference
           (row_number() over (partition by p.in_ref is not false order by p.price_usd, p.id) - 1)::integer as rr,
           (count(*) filter (where p.in_ref is not false) over ())::integer as nr
      from pool p),
  -- rank r of t is kept when some g in 0..499 has floor((g + 0.5) * t / 500) = r, i.e. an integer g with
  -- 2·r·500 - t <= 2·t·g < 2·(r + 1)·500 - t: the smallest such g, tested in exact numerics (checked
  -- equal to the generate_series form for every t from 501 to 3.000). The nullif keeps a model or a
  -- reference without listings from dividing by zero: or/and need not evaluate left to right.
  picked as (
    select x.*,
           x.n <= c_sample
             or 2 * x.n * ceil((2 * c_sample * x.rn - x.n)::numeric / nullif(2 * x.n, 0)) < 2 * c_sample * (x.rn + 1) - x.n as model_sample,
           x.in_ref is not false
             and (x.nr <= c_sample
                  or 2 * x.nr * ceil((2 * c_sample * x.rr - x.nr)::numeric / nullif(2 * x.nr, 0)) < 2 * c_sample * (x.rr + 1) - x.nr) as ref_sample
      from ranked x)
  select y.id, y.source, y.url, y.title, y.trim, y.year, y.mileage_km, y.price, y.currency, y.price_usd,
         y.location_text, y.seller_type, y.first_seen_at, y.in_ref, y.n, y.nr, y.model_sample, y.ref_sample
    from picked y
   where y.model_sample or y.ref_sample
   order by y.price_usd, y.id;
end $$;

create or replace function public.dealer_alert_scan(p_dealer_id bigint, p_cheaper_pct numeric default 8,
                                         p_radius_km numeric default 30)
returns table (item_id bigint, listing_id bigint, make text, model text, "trim" text, year integer,
               mileage_km integer, price numeric, currency text, price_usd numeric,
               market jsonb, model_days jsonb, days_in_stock integer, demand jsonb, cheaper jsonb, state jsonb)
language plpgsql stable security definer set search_path = '' as $$
#variable_conflict use_column
declare
  v_d       public.dealers;
  v_blue    numeric := public.dealer_blue_rate();
  v_members uuid[];
begin
  select d.* into v_d from public.dealers d where d.id = p_dealer_id;
  if v_d.id is null or v_d.approved_at is null then   -- every alert compares with the market or the demand
    return;
  end if;
  select coalesce(array_agg(m.user_id), '{}'::uuid[]) into v_members
    from public.dealer_members m where m.dealer_id = p_dealer_id;

  return query
  with base as (
    select i.id as b_item_id, l.id as b_listing_id, i.created_at as b_created_at,
           case when l.id is not null then l.make else i.make end as b_make,
           case when l.id is not null then l.model else i.model end as b_model,
           case when l.id is not null then l.trim else i.trim end as b_trim,
           case when l.id is not null then l.year else i.year end as b_year,
           case when l.id is not null then l.mileage_km else i.mileage_km end as b_km,
           case when l.id is not null then l.price else i.price end as b_price,
           case when l.id is not null then l.currency else i.currency end as b_currency,
           coalesce(l.source, 'directo') as b_source,
           coalesce(i.in_stock_since,
                    (l.published_at at time zone 'America/Argentina/Buenos_Aires')::date,
                    (i.created_at at time zone 'America/Argentina/Buenos_Aires')::date) as b_since
      from public.dealer_stock_items i
      left join public.listings l on l.id = i.listing_id
     where i.dealer_id = p_dealer_id and i.status = 'available'
  ), priced as (
    select b.*,
           case when b.b_price is null or b.b_price <= 0 then null
                when b.b_currency = 'USD' then b.b_price
                when b.b_currency = 'ARS' then round(b.b_price / nullif(v_blue, 0), 2)
           end as b_price_usd,
           (select to_jsonb(s) from public.dealer_alert_state s where s.item_id = b.b_item_id) as b_state
      from base b
  )
  select p.b_item_id, p.b_listing_id, p.b_make, p.b_model, p.b_trim, p.b_year, p.b_km,
         p.b_price, p.b_currency, p.b_price_usd,
         public.dealer_market_ref(p.b_make, p.b_model, p.b_year, p.b_price_usd, p.b_listing_id, p.b_km, p.b_trim),
         public.dealer_model_days_to_sell(p.b_make, p.b_model, p.b_year),
         ((now() at time zone 'America/Argentina/Buenos_Aires')::date - p.b_since)::integer,
         public.dealer_demand(p.b_make, p.b_model, p.b_year, p.b_price, p.b_currency, p.b_km,
                              v_d.lat, v_d.lon, v_members, p.b_source) -> 'zone',
         (select jsonb_build_object('listing_id', o.id, 'price_usd', o.price_usd, 'year', o.year,
                                    'mileage_km', o.mileage_km, 'source', o.source, 'source_name', s.name,
                                    'distance_km', round(public.haversine_km(v_d.lat, v_d.lon, o.lat, o.lon)::numeric))
            from public.listings o
            left join public.sources s on s.id = o.source
           where p.b_price_usd > 0
             and lower(o.make) = lower(p.b_make) and lower(o.model) = lower(p.b_model)
             and o.year between p.b_year - 1 and p.b_year + 1
             and o.status = 'active'
             and o.last_seen_at >= now() - interval '30 days'
             and o.price_usd > 0 and not o.price_partial
             and o.source <> 'directo'
             and o.id is distinct from p.b_listing_id
             and o.dealer_id is distinct from p_dealer_id
             and not (o.attributes ? '_not_vehicle')
             and o.first_seen_at > coalesce((p.b_state ->> 'cheaper_since')::timestamptz, now())
             and o.price_usd <= p.b_price_usd * (1 - greatest(coalesce(p_cheaper_pct, 8), 1) / 100)
             and (o.mileage_km is null or p.b_km is null or o.mileage_km <= p.b_km * 1.3 + 5000)
             and o.lat is not null and o.lon is not null
             and public.haversine_km(v_d.lat, v_d.lon, o.lat, o.lon) <= coalesce(p_radius_km, 30)
           order by o.price_usd, o.id
           limit 1),
         p.b_state
    from priced p
   order by p.b_created_at, p.b_item_id;
end $$;
