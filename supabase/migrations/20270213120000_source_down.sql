-- A source whose site is down (Autocosmos: autocosmos.com.ar expired on
-- 19/11/2026 and left the DNS on 19/12). Its listings' links don't open and
-- nobody can tell which ones were sold.
--
-- ops/sql/fuente_caida_ocultar.sql sets those listings 'gone' with
-- attributes._source_down, so everything that asks for status = 'active'
-- (previews, counts, new matches, comparables, emails) already skips them.
-- The three readers of 'gone' listings must not take them for ended ads:
--   * match_cards: not listed, instead of "Ya no está disponible";
--   * missed_car: not told as a car the person missed;
--   * dealer_model_days_to_sell: not counted as a sale.
-- A read that sees the listing again sets it 'active' (update_listing), and it
-- shows again: the three conditions ask for both, the status and the mark.
--
-- The three bodies are 20261228120000_dealer_program.sql's plus that condition.
-- Nothing changes until a listing carries the mark.

create or replace view public.match_cards with (security_invoker = true) as
select m.id                              as match_id,
       m.search_profile_id,
       sp.name                           as profile_name,
       sp.user_id,
       m.listing_id,
       m.score,
       m.level,
       m.is_backfill,
       m.generated_at,
       m.price_ref,
       m.red_flags,
       l.title,
       l.make,
       l.model,
       l.trim,
       l.year,
       l.price,
       l.currency,
       l.price_usd,
       l.mileage_km,
       l.transmission,
       l.fuel,
       l.location_text,
       l.source,
       l.images,
       l.published_at,
       l.first_seen_at,
       l.status                          as listing_status,
       l.probable_repost_of,
       coalesce(i.status, 'new')         as status,
       coalesce(i.saved, false)          as saved,
       i.rejection_reason,
       l.price_published,
       l.price_published_currency,
       l.price_source,
       l.description_facts -> 'price_check' ->> 'effective_kind' as price_kind,
       coalesce((l.description_facts -> 'financing' ->> 'offered')::boolean, false) as financing_offered,
       l.body_type,
       i.note,
       -- Only while the search has the strict filter: a seller type and the
       -- owner's seller_filter as last synced. Short-circuits for the rest.
       case when m.match_reasons -> 'seller' ->> 'result' = 'unknown'
                 and m.match_reasons -> 'seller' ->> 'kind' = 'hard'
                 and jsonb_typeof(sp.filters -> 'seller_types') = 'array'
                 and sp.filters -> 'seller_types' <> '[]'::jsonb
            then coalesce((select p.seller_filter_access from public.profiles p where p.id = sp.user_id), false)
            else false end               as seller_unknown,
       l.color,
       l.attributes -> '_color' ->> 'method' as color_method,
       case when l.dealer_id is not null and public.dealer_public_name(l.dealer_id) is not null
            then l.dealer_id end         as dealer_id,
       case when l.dealer_id is not null then public.dealer_public_name(l.dealer_id) end as dealer_name,
       case when l.dealer_id is not null and public.dealer_public_name(l.dealer_id) is not null
            then l.dealer_confirmed_at end as dealer_confirmed_at
  from public.matches m
  join public.search_profiles sp on sp.id = m.search_profile_id
  join public.listings l on l.id = m.listing_id
  left join public.user_listing_interactions i
    on i.user_id = sp.user_id and i.listing_id = m.listing_id
 where ((l.dealer_id is null and l.source <> 'directo')
        or public.dealer_listing_hidden(l.source, l.dealer_id, l.dealer_status, l.dealer_confirmed_at) is null)
   and not (l.status = 'gone' and l.attributes ? '_source_down');

create or replace function public.dealer_model_days_to_sell(p_make text, p_model text, p_year integer) returns jsonb
language sql stable security definer set search_path = '' as $$
  with days as (
    select greatest(0, extract(epoch from g.last_seen_at - coalesce(g.published_at, g.first_seen_at)) / 86400) as d
      from public.listings g
     where lower(g.make) = lower(p_make) and lower(g.model) = lower(p_model)
       and g.year between p_year - 1 and p_year + 1
       and g.status = 'gone'
       and not (g.attributes ? '_source_down')
       and g.source <> 'directo'
       and g.last_seen_at >= now() - interval '180 days'
  )
  select jsonb_build_object(
           'median', case when count(*) >= 5
                          then round(percentile_cont(0.5) within group (order by d.d)::numeric)::integer end,
           'n', count(*)::integer)
    from days d
$$;

create or replace function public.missed_car(p_search bigint, p_ended timestamptz) returns jsonb
language sql stable security definer set search_path = '' as $$
  with sp as (
    select s.origin_lat, s.origin_lon, s.radius_km, coalesce(s.filters, '{}'::jsonb) as f
      from public.search_profiles s
     where s.id = p_search
  ),
  f as (
    select nullif(btrim(sp.f->>'make'), '')  as make,
           nullif(btrim(sp.f->>'model'), '') as model,
           case when sp.f->>'year_min' ~ '^\d+$' then (sp.f->>'year_min')::int end as year_min,
           case when sp.f->>'year_max' ~ '^\d+$' then (sp.f->>'year_max')::int end as year_max,
           case when jsonb_typeof(sp.f->'years') = 'array' and jsonb_array_length(sp.f->'years') > 0
                then array(select (y)::int from jsonb_array_elements_text(sp.f->'years') y where y ~ '^\d+$') end as years,
           case when sp.f->>'km_min' ~ '^\d+(\.\d+)?$' then (sp.f->>'km_min')::numeric end as km_min,
           case when sp.f->>'km_max' ~ '^\d+(\.\d+)?$' then (sp.f->>'km_max')::numeric end as km_max,
           case when sp.f->>'price_min' ~ '^\d+(\.\d+)?$' then (sp.f->>'price_min')::numeric end as price_min,
           case when sp.f->>'price_max' ~ '^\d+(\.\d+)?$' then (sp.f->>'price_max')::numeric end as price_max,
           upper(coalesce(nullif(sp.f->>'currency', ''),
                          case when coalesce(case when sp.f->>'price_max' ~ '^\d+(\.\d+)?$' then (sp.f->>'price_max')::numeric end,
                                             case when sp.f->>'price_min' ~ '^\d+(\.\d+)?$' then (sp.f->>'price_min')::numeric end,
                                             0) >= 1000000
                               then 'ARS' else 'USD' end)) as currency,
           nullif(sp.f->>'transmission', '') as transmission,
           nullif(sp.f->>'fuel', '')         as fuel,
           public.search_body_types(sp.f)    as body_types,
           public.search_colors(sp.f)        as colors,
           case when jsonb_typeof(sp.f->'trims') = 'array'
                then array(select lower(btrim(t)) from jsonb_array_elements_text(sp.f->'trims') t
                            where btrim(t) <> '') end as trims
      from sp
  ),
  fx as (
    select rate from public.fx_rates order by date desc, (kind = 'blue') desc limit 1
  ),
  -- The search's own place and the ones it adds, as matching's search_zones.
  zones as (
    select sp.origin_lat as lat, sp.origin_lon as lon, sp.radius_km::double precision as radius
      from sp
     where sp.radius_km > 0 and sp.origin_lat is not null and sp.origin_lon is not null
    union all
    select (e->>'lat')::double precision, (e->>'lon')::double precision, (e->>'radius_km')::double precision
      from sp, jsonb_array_elements(case when jsonb_typeof(sp.f->'extra_locations') = 'array'
                                         then sp.f->'extra_locations' else '[]'::jsonb end) e
     where e->>'lat' ~ '^\s*[-+]?\d+(\.\d+)?\s*$' and e->>'lon' ~ '^\s*[-+]?\d+(\.\d+)?\s*$'
       and e->>'radius_km' ~ '^\s*[-+]?\d+(\.\d+)?\s*$' and (e->>'radius_km')::double precision > 0
  ),
  cand as (
    select m.level, m.diff_pct, m.score, m.created_at, l.*,
           case
             when l.price is null or l.price <= 0 then null
             when upper(coalesce(l.currency, f.currency)) = f.currency then l.price
             when f.currency = 'USD' then coalesce(l.price_usd, l.price / nullif(fx.rate, 0))
             else l.price * fx.rate
           end as price_in_filter
      from public.expired_search_matches m
      join public.listings l on l.id = m.listing_id
     cross join f
      left join fx on true
     where m.search_profile_id = p_search and m.access_ended_at = p_ended
       and l.price is not null and not l.price_partial
       -- Its site is down: nobody knows whether it was sold.
       and not (l.status = 'gone' and l.attributes ? '_source_down')
       -- A car hidden from buyers (agencias §2) is not shown, even if it was
       -- counted while it was visible.
       and ((l.dealer_id is null and l.source <> 'directo')
            or public.dealer_listing_hidden(l.source, l.dealer_id, l.dealer_status, l.dealer_confirmed_at) is null)
  )
  select jsonb_strip_nulls(jsonb_build_object(
           'listing_id', c.id, 'title', c.title, 'make', c.make, 'model', c.model, 'trim', c.trim,
           'year', c.year, 'price', c.price, 'currency', c.currency, 'km', c.mileage_km,
           'location', c.location_text,
           'images', case when jsonb_typeof(c.images) = 'array'
                          then (select coalesce(jsonb_agg(i.value order by i.ord), '[]'::jsonb)
                                  from jsonb_array_elements(c.images) with ordinality i (value, ord)
                                 where i.ord <= 3) end,
           'below', c.level = 'high',
           'diff_pct', c.diff_pct,
           'gone', c.status = 'gone',
           'days_listed', case when c.status = 'gone' then greatest(1, ceil(extract(epoch from
                            c.last_seen_at - coalesce(c.published_at, c.first_seen_at)) / 86400)::int) end,
           'dealer_name', case when c.dealer_id is not null then public.dealer_public_name(c.dealer_id) end))
    from cand c
   cross join f
   where (f.make is null or lower(c.make) = lower(f.make))
     and (f.model is null or lower(c.model) = lower(f.model))
     -- A bound the search set needs the listing's value, inside it.
     and ((f.year_min is null and f.year_max is null and f.years is null)
          or (c.year is not null
              and (f.year_min is null or c.year >= f.year_min)
              and (f.year_max is null or c.year <= f.year_max)
              and (f.years is null or cardinality(f.years) = 0 or c.year = any (f.years))))
     and ((f.km_min is null and f.km_max is null)
          or (c.mileage_km is not null
              and (f.km_min is null or c.mileage_km >= f.km_min)
              and (f.km_max is null or c.mileage_km <= f.km_max)))
     and ((f.price_min is null and f.price_max is null)
          or (c.price_in_filter is not null
              and (f.price_min is null or c.price_in_filter >= f.price_min)
              and (f.price_max is null or c.price_in_filter <= f.price_max)))
     -- A car without a year can't be told apart from an older one.
     and c.year is not null
     -- Every word of one of the wanted trims, as matching.trim_matches; with no
     -- trim in the listing, the words of its title.
     and (f.trims is null or cardinality(f.trims) = 0
          or exists (select 1 from unnest(f.trims) t
                      where not exists (select 1 from regexp_split_to_table(replace(t, '!', ''), '\s+') w
                                         where w <> ''
                                           and not (w = any (regexp_split_to_array(
                                                     replace(lower(coalesce(c.trim, c.title, '')), '!', ''), '\s+'))))))
     and (f.transmission is null or c.transmission is null or c.transmission = f.transmission)
     and (f.fuel is null or c.fuel is null or position(lower(f.fuel) in lower(c.fuel)) > 0)
     and (f.body_types is null or c.body_type is null or c.body_type = any (f.body_types))
     -- Color, strict: the listing's own color, never a candidate from the photo.
     and (f.colors is null or c.color is null or c.color = any (f.colors))
     and (not exists (select 1 from zones)
          or (c.lat is not null and c.lon is not null
              and exists (select 1 from zones z where public.haversine_km(z.lat, z.lon, c.lat, c.lon) <= z.radius)))
     -- A believable opportunity: 5 % to 35 % under comparables, or level high without a number.
     and (c.diff_pct between 5 and 35 or (c.diff_pct is null and c.level = 'high'))
   order by c.level = 'high' desc, c.diff_pct desc nulls last, c.score desc nulls last,
            c.created_at desc, c.id desc
   limit 1
$$;
