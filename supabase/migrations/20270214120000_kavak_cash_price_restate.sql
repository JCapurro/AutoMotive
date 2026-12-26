-- Kavak: precio de contado y corte de historia (docs/KAVAK_PRECIO_CONTADO.md, decisión de Juan del 26/12/2026:
-- opción B).
--
-- Kavak publishes a cash price and a financed one (~3 % lower); the worker stored the financed one and from now on
-- stores the cash one. The first cash price of each listing is a 'restate', not a 'price' change
-- (pipeline/ingest.PRICE_BASIS): no price drop, no rise. Its snapshot starts the listing's price history over:
--
-- * listing_snapshots.change_kind admits 'restate'. The new check is added NOT VALID: it binds every row written
--   from now on, and the 570k rows already there (all of the six old kinds) are not scanned under the exclusive
--   lock the swap takes. `validate constraint` can run later, apart, if wanted.
-- * listing_price_tracks(ids) reads each listing's snapshots from its last 'restate' on: drops, rises and the
--   cumulative fall count only prices on the same basis. Same body otherwise (20261121120000_par03_price_tracks).
-- * price_check_listing(id, compare): its snapshots are 'new', 'price' and 'restate' from the last 'restate' on.
--   Same body otherwise (20270129120000_price_check_caps).
--
-- No listing has a 'restate' until the worker of this change runs: applied before it, nothing changes.
-- Apply this migration before deploying the worker (its 'restate' snapshot would fail the old check).
--
-- Rollback: re-apply listing_price_tracks of 20261121120000 and price_check_listing of 20270129120000; the check
-- can stay (or, with no 'restate' rows left, go back to the six kinds).

alter table public.listing_snapshots drop constraint listing_snapshots_change_kind_check;
alter table public.listing_snapshots add constraint listing_snapshots_change_kind_check
  check (change_kind in ('new', 'price', 'mileage', 'description', 'images', 'attrs', 'restate')) not valid;

create or replace function public.listing_price_tracks(p_listing_ids bigint[])
returns table (listing_id bigint, drops integer, rises integer, first_at timestamptz,
               first_price numeric, first_currency text, last_price numeric, last_currency text,
               cum_pct numeric, cum_usd numeric, last_drop_at timestamptz)
language sql stable security invoker set search_path = '' as $$
  -- materialized: read the setting once, not once per step.
  with cfg as materialized (
    select public.price_track_min_drop_pct() as min_pct
  ),
  ids as (
    select distinct x.id from unnest(p_listing_ids) as x (id) where x.id is not null
  ),
  raw as (
    select i.id as listing_id, s.id as snap_id, s.observed_at, s.price, s.currency, s.price_usd, s.fx_rate,
           lag(s.price)    over w as prev_price,
           lag(s.currency) over w as prev_currency
      from ids i
     -- The history starts at the listing's last 'restate' (a price stored on another basis before it).
     left join lateral (
       select r.observed_at as cut_at, r.id as cut_id
         from public.listing_snapshots r
        where r.listing_id = i.id and r.change_kind = 'restate'
        order by r.observed_at desc, r.id desc
        limit 1
     ) cut on true
     cross join lateral (
       select s.id, s.observed_at, s.price, coalesce(s.currency, 'USD') as currency, s.price_usd, s.fx_rate
         from public.listing_snapshots s
        where s.listing_id = i.id and s.price is not null
          and (cut.cut_at is null or (s.observed_at, s.id) >= (cut.cut_at, cut.cut_id))
     ) s
    window w as (partition by i.id order by s.observed_at, s.id)
  ),
  pts as (
    select r.*,
           lag(r.price)     over w as p_price,
           lag(r.currency)  over w as p_currency,
           lag(r.price_usd) over w as p_usd,
           row_number() over w                                           as n_asc,
           row_number() over (partition by r.listing_id order by r.observed_at desc, r.snap_id desc) as n_desc
      from raw r
     where r.prev_price is null or r.prev_price <> r.price or r.prev_currency <> r.currency
    window w as (partition by r.listing_id order by r.observed_at, r.snap_id)
  ),
  steps as (
    select p.listing_id, p.observed_at,
           case when p.p_currency = p.currency
                then case when p.p_price > 0 then (p.p_price - p.price) / p.p_price * 100 end
                else case when p.p_usd > 0 and p.price_usd is not null
                          then (p.p_usd - p.price_usd) / p.p_usd * 100 end
           end as fall_pct
      from pts p
     where p.n_asc > 1
  ),
  counted as (
    select st.listing_id,
           count(*) filter (where st.fall_pct >= cfg.min_pct)::integer        as drops,
           count(*) filter (where -st.fall_pct >= cfg.min_pct)::integer       as rises,
           max(st.observed_at) filter (where st.fall_pct >= cfg.min_pct)      as last_drop_at
      from steps st
     cross join cfg
     group by st.listing_id
  )
  select f.listing_id,
         coalesce(c.drops, 0),
         coalesce(c.rises, 0),
         f.observed_at,
         f.price,
         f.currency,
         l.price,
         l.currency,
         round(case when f.currency = l.currency
                    then case when f.price > 0 then (f.price - l.price) / f.price * 100 end
                    else case when f.price_usd > 0 and l.price_usd is not null
                              then (f.price_usd - l.price_usd) / f.price_usd * 100 end
               end, 1),
         round(case when f.currency = l.currency and l.currency = 'USD' then f.price - l.price
                    when f.currency = l.currency and l.fx_rate > 0 then (f.price - l.price) / l.fx_rate
                    when f.currency = l.currency and l.price_usd > 0 then (f.price - l.price) / (l.price / l.price_usd)
                    when f.currency <> l.currency and f.price_usd is not null and l.price_usd is not null
                    then f.price_usd - l.price_usd
               end, 0),
         c.last_drop_at
    from pts f
    join pts l on l.listing_id = f.listing_id and l.n_desc = 1
    left join counted c on c.listing_id = f.listing_id
   where f.n_asc = 1
   order by f.listing_id
$$;


create or replace function public.price_check_listing(p_listing_id bigint, p_compare boolean default true)
returns jsonb
language sql
stable
set search_path = ''
as $$
  select jsonb_build_object(
           'listing', jsonb_build_object(
             'id',            l.id,
             'title',         l.title,
             'make',          l.make,
             'model',         l.model,
             'trim',          l.trim,
             'year',          l.year,
             'mileage_km',    l.mileage_km,
             'transmission',  l.transmission,
             'price',         l.price,
             'currency',      l.currency,
             'price_usd',     l.price_usd,
             'price_partial', l.price_partial,
             -- Only what decides whether the price is a down payment or an installment.
             'description_facts', jsonb_build_object('price_check', l.description_facts -> 'price_check'),
             'location_text', l.location_text,
             'source',        l.source,
             'source_name',   s.name,
             'url',           l.url,
             'status',        l.status,
             'published_at',  l.published_at,
             'first_seen_at', l.first_seen_at),
           'comparables', case when l.status = 'active' and coalesce(p_compare, true) then public.comparables(l.id) end,
           'snapshots', coalesce((
             select jsonb_agg(jsonb_build_object(
                      'observed_at', ls.observed_at,
                      'price',       ls.price,
                      'currency',    ls.currency,
                      'price_usd',   ls.price_usd) order by ls.observed_at)
               from public.listing_snapshots ls
              where ls.listing_id = l.id and ls.change_kind in ('new', 'price', 'restate')
                -- From the last 'restate' on: the prices before it are on another basis.
                and not exists (select 1 from public.listing_snapshots r
                                 where r.listing_id = l.id and r.change_kind = 'restate'
                                   and (r.observed_at, r.id) > (ls.observed_at, ls.id))), '[]'::jsonb))
    from public.listings l
    join public.sources s on s.id = l.source
   where l.id = p_listing_id
     and s.enabled
     and l.source <> 'directo'
$$;


comment on function public.listing_price_tracks(bigint[]) is
  'PAR-03: per listing, drops and rises between consecutive distinct prices (>= app_config.price_track.min_drop_pct) '
  'and the cumulative fall (cum_pct, cum_usd; positive = it fell) since the first snapshot, or since the last '
  '''restate'' one (a price on another basis before it: docs/KAVAK_PRECIO_CONTADO.md). Caller''s rights.';

comment on function public.price_check_listing(bigint, boolean) is
  '«¿Está bien de precio?» (docs/PLAN_ESTA_BIEN_DE_PRECIO.md): the public page''s read of one listing. '
  'Allowed fields only, comparables() while active (and p_compare, default true), and its new/price/restate '
  'snapshots from the last restate on. Null for an unknown listing, a source that is off or a ''directo'' car. '
  'service_role only.';

notify pgrst, 'reload schema';
