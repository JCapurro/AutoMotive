-- «Ver el mercado» and «Lo que declaran los avisos»: dealer_market_listings() cut at 500 rows ordered
-- by price, so a model with more listings showed only its cheapest 500 (110 model-years on
-- 2026-11-30; their median about 6.7 % low, the Peugeot 208 2023 at USD 5.341 against 13.947).
-- The largest window is 1.365 listings today: the cap goes to 2.000, so every figure is over all
-- of them. Same signature and rows; only the limit changes (web/lib/dealer-condition.ts
-- MARKET_ROWS_CAP follows it).

create or replace function public.dealer_market_listings(p_item_id bigint)
returns table (listing_id bigint, source text, url text, title text, "trim" text, year integer,
               mileage_km integer, price numeric, currency text, price_usd numeric,
               location_text text, seller_type text, first_seen_at timestamptz, in_ref boolean)
language plpgsql stable security definer set search_path = '' as $$
#variable_conflict use_column
declare
  v_dealer bigint := public.dealer_require_member();
  v_make text; v_model text; v_year integer; v_listing bigint; v_km integer; v_trim text;
  v_basis text; v_tol integer;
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
  select o.id, o.source, o.url, o.title, o.trim, o.year, o.mileage_km, o.price, o.currency, o.price_usd,
         o.location_text, o.seller_type, o.first_seen_at,
         v_basis = 'model'
         or (coalesce(o.mileage_km is not null and abs(o.mileage_km - v_km) <= v_tol, false)
             and (v_basis = 'km' or coalesce(lower(btrim(o.trim)) = v_trim, false)))
    from public.listings o
   where lower(o.make) = lower(v_make) and lower(o.model) = lower(v_model)
     and o.year between v_year - 1 and v_year + 1
     and o.status = 'active'
     and o.last_seen_at >= now() - interval '30 days'
     and o.price_usd > 0 and not o.price_partial
     and o.source <> 'directo'
     and o.id is distinct from v_listing
     and not (o.attributes ? '_not_vehicle')
   order by o.price_usd, o.id
   limit 2000;
end $$;

revoke all on function public.dealer_market_listings(bigint) from public, anon;
grant execute on function public.dealer_market_listings(bigint) to authenticated, service_role;
