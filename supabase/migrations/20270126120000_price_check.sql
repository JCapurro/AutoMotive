-- «¿Está bien de precio?», fase 1 (docs/PLAN_ESTA_BIEN_DE_PRECIO.md §8): the
-- public page /precio/<code> of a listing already in the base.
--
-- * app_config.price_check: {"enabled": false, "share": false, "max_gap_pct": 40}.
--   enabled: the page answers (off: 404); share: «Mandar por WhatsApp» in the
--   listing page; max_gap_pct: past that gap, above or below, the public page
--   doesn't compare (comparables() dominated by one cloned Facebook listing
--   said «+155 %»). events_per_minute caps the page's anonymous events per
--   listing (30).
-- * public.price_check_listing(p_listing_id): service_role only. The allowed
--   fields of the listing (no description, photos, seller or contact), the
--   result of public.comparables() while it is active and not a down payment,
--   and its price snapshots ('new' gives the starting price, 'price' each
--   change). Null when the listing doesn't exist, its source is off (we can't
--   confirm it) or it is 'directo' (an agency's car with no other publication).
-- * public.log_price_check_event(p_name, p_listing_id): the page's events,
--   signed in or not, with a closed list of names and a cap per listing per
--   minute, like log_guide_event. Does nothing while the page is off.
--
-- Rollback: drop both functions and delete the price_check row.

insert into public.app_config (key, value)
values ('price_check', '{"enabled": false, "share": false, "max_gap_pct": 40}'::jsonb)
on conflict (key) do nothing;

create function public.price_check_listing(p_listing_id bigint)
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
           'comparables', case when l.status = 'active' then public.comparables(l.id) end,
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

comment on function public.price_check_listing(bigint) is
  '«¿Está bien de precio?» (docs/PLAN_ESTA_BIEN_DE_PRECIO.md): the public page''s read of one listing. '
  'Allowed fields only, comparables() while active, and its new/price snapshots. Null for an unknown '
  'listing, a source that is off or a ''directo'' car. service_role only.';
revoke all on function public.price_check_listing(bigint) from public, anon, authenticated;
grant execute on function public.price_check_listing(bigint) to service_role;

create function public.log_price_check_event(p_name text, p_listing_id bigint)
returns void
language plpgsql security definer set search_path = '' as $$
declare
  v_cfg jsonb;
  v_minute integer;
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
  -- One counter per listing (any of the three names): past the cap, nothing is written.
  perform pg_advisory_xact_lock(hashtext('public.log_price_check_event'), (p_listing_id % 2147483647)::integer);
  if (select count(*) from public.events e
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
  '(30). Nothing while price_check.enabled is not true.';
revoke all on function public.log_price_check_event(text, bigint) from public;
grant execute on function public.log_price_check_event(text, bigint) to anon, authenticated, service_role;

notify pgrst, 'reload schema';
