-- «Precios publicados» in the public model guides (/guias/<marca>/<modelo>).
--
-- The guides show no amounts: their LLM-written text keeps its no-money rule
-- (MONEY_WORDS in web/lib/guides.ts, _MONEY in the worker). This adds a table
-- computed from live listings, rendered next to the guide: per model year, what
-- the listings ask (median, p25-p75) and their median km.
--
-- 1. app_config.guide_prices: the switch (off), the listings a year needs to be
--    shown (min_n) and the years the table needs to be shown at all (min_years).
-- 2. guide_price_table(): the table. Service role only: the web reads it on the
--    server (an ISR page regenerated at most once an hour); nothing new is
--    exposed to anon.
-- 3. log_guide_event(): the closed list of names gains guide_prices_cta_clicked
--    (the block's link), with the same per-guide caps and grants.
--
-- Only comparables.confirm_sources count, on purpose (measured in production
-- on 2026-12-02): with every source, cloned Facebook ads (one repeated 87
-- times) pull the Peugeot 208 2019/2020 medians to about half of what the
-- confirmed sources ask.
--
-- Rollback without a deploy: guide_prices.enabled = false (the web stops
-- calling the function). No index: the largest guide reads ~2.400 index rows
-- in ~1,3 s cold, fine for a page regenerated at most once an hour.

insert into public.app_config (key, value)
values ('guide_prices', jsonb_build_object('enabled', false, 'min_n', 8, 'min_years', 2))
on conflict (key) do nothing;

-- The pool: active listings of the model and years from a confirm_source, with
-- a whole price in USD, a vehicle, not a repost, seen within
-- comparables.max_age_days and not «unconfirmed» (the same listing_unconfirmed()
-- test as comparable_listings()). Per year, prices under floor_of_p75 × that
-- year's p75 are dropped (as comparables() does for its pool), then the years
-- with at least min_n listings are kept. null with fewer than min_years years.
create or replace function public.guide_price_table(
  p_make      text,
  p_model     text,
  p_year_from integer,
  p_year_to   integer
) returns jsonb
language sql
stable
set search_path = ''
as $$
  with cfg as materialized (
    select coalesce((c.value->>'max_age_days')::integer, 30)                      as max_age_days,
           coalesce(c.value->'confirm_sources', '[]'::jsonb)                       as confirm_sources,
           coalesce((c.value->>'confirm_grace_hours')::numeric, 36) * interval '1 hour' as grace,
           coalesce((c.value->>'floor_of_p75')::numeric, 0.35)                     as floor_of_p75,
           greatest(coalesce((g.value->>'min_n')::integer, 8), 1)                  as min_n,
           greatest(coalesce((g.value->>'min_years')::integer, 2), 1)              as min_years
      from (select 1) as one
      left join public.app_config c on c.key = 'comparables'
      left join public.app_config g on g.key = 'guide_prices'
  ),
  pool as materialized (
    select l.year, l.price_usd, l.mileage_km
      from public.listings l
     cross join cfg
     -- (lower(make), lower(model), year): listings_make_model_year_idx.
     where lower(l.make) = lower(p_make)
       and lower(l.model) = lower(p_model)
       and l.year between coalesce(p_year_from, 0)
                      and coalesce(p_year_to, extract(year from now())::integer + 1)
       and l.status = 'active'
       and cfg.confirm_sources ? l.source
       and l.price_usd > 0
       and not l.price_partial
       and not coalesce(l.attributes ? '_not_vehicle', false)
       and l.probable_repost_of is null
       and l.last_seen_at >= now() - make_interval(days => cfg.max_age_days)
       and not exists (select 1 from public.listing_unconfirmed(
                         l.source, l.make, l.model, l.year, l.mileage_km,
                         greatest(l.last_seen_at, l.last_full_seen_at), cfg.confirm_sources, cfg.grace))
  ),
  floors as (
    select p.year, cfg.floor_of_p75 * percentile_cont(0.75) within group (order by p.price_usd) as min_usd
      from pool p cross join cfg
     group by p.year, cfg.floor_of_p75
  ),
  stats as (
    select p.year,
           count(*)                                                    as n,
           percentile_cont(0.5)  within group (order by p.price_usd)   as median,
           percentile_cont(0.25) within group (order by p.price_usd)   as p25,
           percentile_cont(0.75) within group (order by p.price_usd)   as p75,
           percentile_cont(0.5)  within group (order by p.mileage_km)  as median_km
      from pool p
      join floors f on f.year = p.year
     where p.price_usd >= f.min_usd
     group by p.year
  ),
  kept as (
    select s.* from stats s cross join cfg where s.n >= cfg.min_n
  )
  select case when (select count(*) from kept) >= (select min_years from cfg) then
    jsonb_build_object(
      'as_of', (now() at time zone 'America/Argentina/Buenos_Aires')::date,
      'n',     (select sum(n) from kept),
      'years', (select jsonb_agg(jsonb_build_object(
                         'year',      k.year,
                         'n',         k.n,
                         'median',    round(k.median::numeric),
                         'p25',       round(k.p25::numeric),
                         'p75',       round(k.p75::numeric),
                         'median_km', round(k.median_km::numeric)) order by k.year)
                  from kept k))
  end
$$;

comment on function public.guide_price_table(text, text, integer, integer) is
  'Guías: published prices per model year (median, p25, p75 of price_usd and median km) of the active '
  'listings from comparables.confirm_sources, with the comparables() price floor per year; years with '
  'guide_prices.min_n listings or more; null with fewer than guide_prices.min_years years. Read by the web '
  'on the server only.';

-- Supabase grants execute on new functions to everyone: only the web's service role reads it.
revoke execute on function public.guide_price_table(text, text, integer, integer) from public, anon, authenticated;
grant execute on function public.guide_price_table(text, text, integer, integer) to service_role;

-- log_guide_event: 20261205120300_par04_guide_review_fixes.sql's body, with
-- guide_prices_cta_clicked in the closed list and in the per-guide counter.
create or replace function public.log_guide_event(p_name text, p_slug_make text, p_slug_model text)
returns void
language plpgsql security definer set search_path = '' as $$
declare
  v_guide record;
  v_cfg jsonb;
  v_minute integer;
  v_hour integer;
begin
  if p_name is null or p_name not in ('guide_viewed', 'guide_cta_clicked', 'guide_questions_copied', 'guide_prices_cta_clicked') then
    raise exception 'invalid_guide_event' using errcode = '22023';
  end if;
  select g.id, g.make, g.model into v_guide
    from public.model_guides g
   where g.status = 'published' and g.slug_make = p_slug_make and g.slug_model = p_slug_model
   order by g.generation_label nulls first, g.id
   limit 1;
  if not found then
    raise exception 'guide_not_found' using errcode = 'P0002';
  end if;
  select value -> 'events' into v_cfg from public.app_config where key = 'model_guides';
  v_minute := coalesce((v_cfg ->> 'per_guide_minute')::integer, 30);
  v_hour := coalesce((v_cfg ->> 'per_guide_hour')::integer, 300);
  -- One counter per guide (any of its names): past the cap, nothing is written.
  perform pg_advisory_xact_lock(hashtext('public.log_guide_event'), v_guide.id::integer);
  if (select count(*) from public.events e
       where e.name in ('guide_viewed', 'guide_cta_clicked', 'guide_questions_copied', 'guide_prices_cta_clicked')
         and (e.props ->> 'guide_id') = v_guide.id::text
         and e.created_at > now() - interval '1 minute') >= v_minute
     or (select count(*) from public.events e
          where e.name in ('guide_viewed', 'guide_cta_clicked', 'guide_questions_copied', 'guide_prices_cta_clicked')
            and (e.props ->> 'guide_id') = v_guide.id::text
            and e.created_at > now() - interval '1 hour') >= v_hour then
    return;
  end if;
  insert into public.events (user_id, name, props)
  values ((select auth.uid()), p_name,
          jsonb_build_object('guide_id', v_guide.id, 'make', v_guide.make, 'model', v_guide.model));
end;
$$;
revoke all on function public.log_guide_event(text, text, text) from public;
grant execute on function public.log_guide_event(text, text, text) to anon, authenticated, service_role;

notify pgrst, 'reload schema';
