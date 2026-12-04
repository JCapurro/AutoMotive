-- «¿Está bien de precio?», fase 2 (docs/PLAN_ESTA_BIEN_DE_PRECIO.md §8):
-- /precio takes a pasted link or a car typed by hand. Needs 20270201120000
-- (comparables, price_pool) and 20270129120000 (price_check).
--
-- * app_config.price_lookup: its own switch, born off.
--   {"enabled": false, "per_ip_hour": 20, "per_day": 1000, "ml_per_day": 200}.
--   The page answers only with enabled AND price_check.enabled (it sends to
--   /precio/<code>). per_ip_hour / per_day cap the lookups (links and forms),
--   ml_per_day the Mercado Libre pages read on demand.
-- * public.price_lookup_requests: a link the base didn't have, waiting for the
--   worker to read it (pipeline/price_lookup.py). No user: llm_jobs needs one.
--   No foreign key to listings, so applying this doesn't need the worker
--   stopped. Rows older than 7 days are deleted on the next request.
-- * public.price_lookup_request(external_id, url): queues one (or returns the
--   one already waiting for the same ad); null past ml_per_day or while off.
-- * public.price_lookup_find(source, external_id, url_key): the listing of a
--   pasted link, only of an enabled source and never 'directo'.
-- * public.price_check_car(make, model, year, km, price, currency): the same
--   «parecidos» as public.comparables() for a car typed by hand, so the public
--   shows one definition (dealer_market_ref stays the agencies' panel's, not
--   changed). comparables() itself is NOT changed: alerts, matches and the
--   agencies read what they read before.
--
-- Rollback: drop the three functions and the table; delete the price_lookup row.

insert into public.app_config (key, value)
values ('price_lookup', '{"enabled": false, "per_ip_hour": 20, "per_day": 1000, "ml_per_day": 200}'::jsonb)
on conflict (key) do nothing;

create table public.price_lookup_requests (
  id          uuid primary key default gen_random_uuid(),
  external_id text not null check (external_id ~ '^MLA[0-9]{7,15}$'),
  url         text not null check (char_length(url) <= 500),
  status      text not null default 'queued'
              check (status in ('queued', 'running', 'done', 'gone', 'paused', 'not_car', 'failed')),
  listing_id  bigint,
  created_at  timestamptz not null default now(),
  started_at  timestamptz,
  finished_at timestamptz
);
create index price_lookup_requests_queue_idx on public.price_lookup_requests (created_at) where status = 'queued';
create index price_lookup_requests_external_idx on public.price_lookup_requests (external_id, created_at desc);

alter table public.price_lookup_requests enable row level security;
revoke all on public.price_lookup_requests from public, anon, authenticated;
grant all on public.price_lookup_requests to service_role;

comment on table public.price_lookup_requests is
  '«¿Está bien de precio?» fase 2: Mercado Libre links to read on demand. The web queues (price_lookup_request), '
  'the worker reads (pipeline/price_lookup.py), the web polls by id. No user, service_role only.';

create function public.price_lookup_request(p_external_id text, p_url text)
returns uuid
language plpgsql
set search_path = ''
as $$
declare
  v_cfg jsonb;
  v_id uuid;
begin
  select value into v_cfg from public.app_config where key = 'price_lookup';
  if coalesce((v_cfg ->> 'enabled')::boolean, false) is not true then
    return null;
  end if;
  perform pg_advisory_xact_lock(hashtext('public.price_lookup_request'));
  delete from public.price_lookup_requests where created_at < now() - interval '7 days';
  -- The same ad pasted again while it waits: one read.
  select r.id into v_id from public.price_lookup_requests r
   where r.external_id = p_external_id and r.status in ('queued', 'running')
     and r.created_at > now() - interval '90 seconds'
   order by r.created_at desc limit 1;
  if v_id is not null then
    return v_id;
  end if;
  if (select count(*) from public.price_lookup_requests r where r.created_at > now() - interval '1 day')
     >= coalesce((v_cfg ->> 'ml_per_day')::integer, 200) then
    return null;
  end if;
  insert into public.price_lookup_requests (external_id, url) values (p_external_id, p_url) returning id into v_id;
  return v_id;
end;
$$;
revoke all on function public.price_lookup_request(text, text) from public, anon, authenticated;
grant execute on function public.price_lookup_request(text, text) to service_role;

-- A link's listing: by (source, external_id) when the link carries the id the
-- source's collector stores; else by the URL without scheme, www, query,
-- fragment and final slash (only within that source's rows).
create function public.price_lookup_find(p_source text, p_external_id text, p_url_key text)
returns bigint
language sql
stable
set search_path = ''
as $$
  select l.id
    from public.listings l
    join public.sources s on s.id = l.source
   where l.source = p_source
     and s.enabled
     and l.source <> 'directo'
     and case
           when p_external_id is not null then l.external_id = p_external_id
           else lower(regexp_replace(split_part(split_part(l.url, '#', 1), '?', 1),
                                     '^https?://(www\.)?|/+$', '', 'gi')) = lower(p_url_key)
         end
   order by (l.status = 'active') desc, l.last_seen_at desc
   limit 1
$$;
revoke all on function public.price_lookup_find(text, text, text) from public, anon, authenticated;
grant execute on function public.price_lookup_find(text, text, text) to service_role;

-- comparables() for a car that is not a listing. The pool is price_pool()
-- (comparable_listings()'s rules that don't depend on a target) with the
-- year and km windows; then, as comparables(): once_sources families count
-- once, the trusted floor (and its any-km anchor), the p75 floor. With no
-- version nor transmission, the level is 'model'. The pgTAP test holds the two
-- to the same numbers: change them together.
create function public.price_check_car(
  p_make     text,
  p_model    text,
  p_year     integer,
  p_km       integer,
  p_price    numeric,
  p_currency text
) returns jsonb
language sql
stable
set search_path = ''
as $$
  with cfg as (
    select coalesce((c.value->>'min_n')::integer, 5) as min_n,
           coalesce((c.value->>'year_tol')::integer, 1) as year_tol,
           coalesce((c.value->>'km_tol_pct')::numeric, 25) as km_tol_pct,
           coalesce((c.value->>'floor_of_p75')::numeric, 0.35) as floor_of_p75,
           case when jsonb_typeof(c.value->'once_sources') = 'array'
                then c.value->'once_sources' else '[]'::jsonb end as once_sources,
           case when jsonb_typeof(c.value->'confirm_sources') = 'array'
                then c.value->'confirm_sources' else '[]'::jsonb end as confirm_sources,
           case when jsonb_typeof(c.value->'trusted_floor'->'ratio') = 'number'
                 and (c.value->'trusted_floor'->>'ratio')::numeric > 0
                 and (c.value->'trusted_floor'->>'ratio')::numeric < 1
                then (c.value->'trusted_floor'->>'ratio')::numeric end as trusted_ratio,
           case when jsonb_typeof(c.value->'trusted_floor'->'min_n') = 'number'
                then greatest((c.value->'trusted_floor'->>'min_n')::numeric, 1) else 10 end as trusted_min_n,
           coalesce(jsonb_typeof(c.value->'trusted_anchor_any_km') = 'boolean'
                    and (c.value->>'trusted_anchor_any_km')::boolean, false) as anchor_any_km
      from (select 1) as one
      left join public.app_config c on c.key = 'comparables'
  ),
  car as (
    select case when p_currency = 'USD' then p_price
                when p_currency = 'ARS' then round(p_price / nullif(public.dealer_blue_rate(), 0), 2) end as price_usd
  ),
  -- The model's whole pool, read once.
  wide as materialized (
    select w.id, w.year, w.mileage_km, w.price_usd, s.source, s.price, s.currency,
           case when cfg.once_sources ? s.source then
             btrim(regexp_replace(lower(regexp_replace(btrim(s.title), '\s+', ' ', 'g')), '^(19|20)\d\d\s+', ''))
           end as title_key,
           s.dealer_inferred, s.seller_type
      from public.price_pool(p_make, p_model) w
      join public.listings s on s.id = w.id
     cross join cfg
     where w.year between p_year - cfg.year_tol and p_year + cfg.year_tol
  ),
  raw0 as (
    select wide.* from wide cross join cfg
     where p_km is null or wide.mileage_km is null
        or wide.mileage_km between p_km * (1 - cfg.km_tol_pct / 100) and p_km * (1 + cfg.km_tol_pct / 100)
  ),
  raw1 as (
    select raw0.*,
           case when raw0.title_key <> '' then concat_ws('|', raw0.source, raw0.title_key, raw0.price::text,
                                                         raw0.currency, raw0.mileage_km::text) end as family
      from raw0
  ),
  raw as (
    select r.* from (
      select raw1.*, row_number() over (partition by raw1.family order by raw1.id) as copy
        from raw1) r
     where r.family is null or r.copy = 1
  ),
  trusted_pool as materialized (
    select count(*) as n, percentile_cont(0.5) within group (order by raw.price_usd) as median
      from raw cross join cfg
     where cfg.confirm_sources ? raw.source
  ),
  trusted_floor as materialized (
    select cfg.trusted_ratio * case
             when tp.n >= cfg.trusted_min_n then tp.median
             when cfg.anchor_any_km and p_km is not null then (
               select case when count(*) >= cfg.trusted_min_n
                           then percentile_cont(0.5) within group (order by wide.price_usd) end
                 from wide
                where cfg.confirm_sources ? wide.source)
           end as min_usd
      from trusted_pool tp cross join cfg
     where cfg.trusted_ratio is not null
  ),
  anchored as (
    select raw.* from raw
      left join trusted_floor on true
     where trusted_floor.min_usd is null or raw.price_usd >= trusted_floor.min_usd
  ),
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
  stats as (
    select count(pool.price_usd) as n,
           percentile_cont(0.5)  within group (order by pool.price_usd) as median,
           percentile_cont(0.25) within group (order by pool.price_usd) as p25,
           percentile_cont(0.75) within group (order by pool.price_usd) as p75
      from pool
  )
  select jsonb_build_object(
           'price_usd', car.price_usd,
           'comparables', jsonb_build_object(
             'median',     round(st.median::numeric, 2),
             'p25',        round(st.p25::numeric, 2),
             'p75',        round(st.p75::numeric, 2),
             'n',          st.n,
             'diff_pct',   case when st.median > 0 and car.price_usd > 0
                                then round((1 - car.price_usd / st.median::numeric) * 100, 2) end,
             'level_used', 'model'))
    from stats st cross join car
$$;
comment on function public.price_check_car(text, text, integer, integer, numeric, text) is
  '«¿Está bien de precio?» fase 2: comparables() for a car typed by hand (price_pool() within year ± year_tol and '
  'km ± km_tol_pct, once_sources families once, the trusted and p75 floors; level ''model''). ARS at the latest blue.';
revoke all on function public.price_check_car(text, text, integer, integer, numeric, text) from public, anon, authenticated;
grant execute on function public.price_check_car(text, text, integer, integer, numeric, text) to service_role;

notify pgrst, 'reload schema';
