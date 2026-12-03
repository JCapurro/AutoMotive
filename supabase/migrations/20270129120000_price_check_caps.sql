-- «¿Está bien de precio?»: topes antes de prender la página pública
-- (docs/PLAN_ESTA_BIEN_DE_PRECIO.md; revisión del PR #209). Needs
-- 20270126120000_price_check.sql.
--
-- * log_price_check_event: besides the cap per listing, a global cap per
--   minute for the three names together (app_config.price_check.
--   events_per_minute_total, 300), like log_landing_event. Without it, a
--   script walking listing ids could fill public.events 30 rows per listing.
-- * price_check_listing(p_listing_id, p_compare): p_compare false leaves
--   comparables() out (null). The page passes false past its cap of reads per
--   IP (app_config.price_check.reads_per_ip_minute, 20, via
--   claim_auth_throttle), so a visitor past it gets the page without the
--   comparison and comparables() is not recomputed. The old one-argument
--   function is dropped: the web of main calls it with p_listing_id only,
--   which the default still serves.
--
-- Rollback: re-apply both functions of 20270126120000_price_check.sql (and
-- drop the two-argument price_check_listing).

update public.app_config
   set value = value || '{"events_per_minute_total": 300, "reads_per_ip_minute": 20}'::jsonb
 where key = 'price_check' and jsonb_typeof(value) = 'object'
   and not (value ? 'events_per_minute_total' or value ? 'reads_per_ip_minute');

drop function public.price_check_listing(bigint);

create function public.price_check_listing(p_listing_id bigint, p_compare boolean default true)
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
              where ls.listing_id = l.id and ls.change_kind in ('new', 'price')), '[]'::jsonb))
    from public.listings l
    join public.sources s on s.id = l.source
   where l.id = p_listing_id
     and s.enabled
     and l.source <> 'directo'
$$;

comment on function public.price_check_listing(bigint, boolean) is
  '«¿Está bien de precio?» (docs/PLAN_ESTA_BIEN_DE_PRECIO.md): the public page''s read of one listing. '
  'Allowed fields only, comparables() while active (and p_compare, default true), and its new/price '
  'snapshots. Null for an unknown listing, a source that is off or a ''directo'' car. service_role only.';
revoke all on function public.price_check_listing(bigint, boolean) from public, anon, authenticated;
grant execute on function public.price_check_listing(bigint, boolean) to service_role;

create or replace function public.log_price_check_event(p_name text, p_listing_id bigint)
returns void
language plpgsql security definer set search_path = '' as $$
declare
  v_cfg jsonb;
  v_minute integer;
  v_total integer;
begin
  if p_name is null or p_name not in ('price_check_viewed', 'price_check_cta_started', 'price_check_outbound_clicked') then
    raise exception 'invalid_price_check_event' using errcode = '22023';
  end if;
  select value into v_cfg from public.app_config where key = 'price_check';
  if coalesce((v_cfg ->> 'enabled')::boolean, false) is not true then
    return;
  end if;
  if not exists (select 1 from public.listings l join public.sources s on s.id = l.source
                  where l.id = p_listing_id and s.enabled and l.source <> 'directo') then
    return;
  end if;
  v_minute := coalesce((v_cfg ->> 'events_per_minute')::integer, 30);
  v_total := coalesce((v_cfg ->> 'events_per_minute_total')::integer, 300);
  -- One global counter (any listing, the three names): past either cap, nothing is written.
  perform pg_advisory_xact_lock(hashtext('public.log_price_check_event'));
  if (select count(*) from public.events e
       where e.name in ('price_check_viewed', 'price_check_cta_started', 'price_check_outbound_clicked')
         and e.created_at > now() - interval '1 minute') >= v_total
     or (select count(*) from public.events e
          where e.name in ('price_check_viewed', 'price_check_cta_started', 'price_check_outbound_clicked')
            and e.created_at > now() - interval '1 minute'
            and (e.props ->> 'listing_id') = p_listing_id::text) >= v_minute then
    return;
  end if;
  insert into public.events (user_id, name, props)
  values ((select auth.uid()), p_name, jsonb_build_object('listing_id', p_listing_id));
end;
$$;

comment on function public.log_price_check_event(text, bigint) is
  '«¿Está bien de precio?»: the public page''s events (price_check_viewed, price_check_cta_started, '
  'price_check_outbound_clicked), signed in or not; app_config.price_check.events_per_minute per listing '
  '(30) and events_per_minute_total for all listings (300). Nothing while price_check.enabled is not true.';
revoke all on function public.log_price_check_event(text, bigint) from public;
grant execute on function public.log_price_check_event(text, bigint) to anon, authenticated, service_role;

notify pgrst, 'reload schema';
