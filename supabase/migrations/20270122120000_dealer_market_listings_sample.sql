-- «Ver el mercado» and «Lo que declaran los avisos»: dealer_market_listings() cut at 500 rows ordered
-- by price, so a model with more listings showed only its cheapest 500 (110 model-years on
-- 2026-11-30; the median about 5 to 7 % low, the Peugeot 208 2023 at USD 5.341 against 13.947).
-- Raising the limit is no fix (20270121120000 took it to 2.000, never applied): the API returns at most
-- 1.000 rows, the cheapest first again, and the largest window held 1.365.
--
-- Now two samples, each spread evenly over its own price ranking (the row at the middle of each of
-- 500 equal slices: rank floor((g + 0.5) * total / 500)), so their quantiles stay where the market's
-- are, the same rows every time: one of the whole model (model_sample) and one of the reference
-- (ref_sample, every reference listing when they are 500 or fewer, so a small reference is never
-- thinned). A row comes back when it is in either: at most 1.000, the API's limit. Each row carries the
-- totals before sampling: market_n (every listing) and ref_n (the reference ones).
-- The return type changes: drop and create, as in 20270102120000.

drop function if exists public.dealer_market_listings(bigint);

create function public.dealer_market_listings(p_item_id bigint)
returns table (listing_id bigint, source text, url text, title text, "trim" text, year integer,
               mileage_km integer, price numeric, currency text, price_usd numeric,
               location_text text, seller_type text, first_seen_at timestamptz, in_ref boolean,
               market_n integer, ref_n integer, model_sample boolean, ref_sample boolean)
language plpgsql stable security definer set search_path = '' as $$
#variable_conflict use_column
declare
  v_dealer bigint := public.dealer_require_member();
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

revoke all on function public.dealer_market_listings(bigint) from public, anon;
grant execute on function public.dealer_market_listings(bigint) to authenticated, service_role;
