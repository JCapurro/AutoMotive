-- «¿Está bien de precio?», fase 1 (migration 20270126120000_price_check.sql):
-- the switch, the public page's read and its events. Run with: supabase test db
begin;
create extension if not exists pgtap with schema extensions;
select plan(22);

-- ---------------------------------------------------------------- the switch
select is((select value from public.app_config where key = 'price_check'),
          '{"enabled": false, "share": false, "max_gap_pct": 40, "events_per_minute_total": 300, "reads_per_ip_minute": 20}'::jsonb, 'price_check is born off, with its caps (20270129120000)');

-- ---------------------------------------------------------------- grants
select ok(not has_function_privilege('anon', 'public.price_check_listing(bigint,boolean)', 'execute'),
          'anon cannot execute price_check_listing');
select ok(not has_function_privilege('authenticated', 'public.price_check_listing(bigint,boolean)', 'execute'),
          'authenticated cannot execute price_check_listing');
select ok(has_function_privilege('service_role', 'public.price_check_listing(bigint,boolean)', 'execute'),
          'the service role (the page) can');
select ok(has_function_privilege('anon', 'public.log_price_check_event(text,bigint)', 'execute'),
          'anon can log the page''s events');
select is((select prosecdef from pg_proc where oid = 'public.price_check_listing(bigint,boolean)'::regprocedure),
          false, 'price_check_listing is not security definer');

-- ---------------------------------------------------------------- fixtures
insert into public.sources (id, name, enabled, crawl_interval_seconds) values ('pgtap_off', 'Pgtap apagada', false, 3600)
on conflict (id) do nothing;
insert into public.listings (id, source, external_id, url, title, description, make, model, trim, year, price, currency,
                             price_usd, mileage_km, transmission, location_text, last_seen_at) overriding system value
select 9800 + n, 'mercadolibre', 'pgtap-pc-' || n, 'https://example.test/pc' || n, 'Pgtap Precio 1.6',
       'Llamar al 11 5555-5555', 'Pgtap', 'Precio', '1.6', 2017, 10000 + n * 500, 'USD', 10000 + n * 500, 100000,
       'manual', 'Quilmes', now()
  from generate_series(0, 6) n;
insert into public.listings (id, source, external_id, url, title, make, model, year, price, currency, price_usd,
                             mileage_km, transmission, last_seen_at) overriding system value values
  (9810, 'pgtap_off', 'pgtap-pc-off', 'https://example.test/off', 'Pgtap Precio', 'Pgtap', 'Precio', 2017,
   12000, 'USD', 12000, 100000, 'manual', now());
update public.listings set status = 'gone' where id = 9806;
insert into public.listing_snapshots (listing_id, observed_at, price, currency, price_usd, attrs_hash, change_kind) values
  (9800, now() - interval '10 days', 11000, 'USD', 11000, 'a', 'new'),
  (9800, now() - interval '5 days', 10500, 'USD', 10500, 'b', 'images'),
  (9800, now() - interval '2 days', 10000, 'USD', 10000, 'c', 'price');

-- ---------------------------------------------------------------- the read
set local role service_role;
select is((public.price_check_listing(9800) -> 'listing' ->> 'title'), 'Pgtap Precio 1.6', 'the listing''s title');
select is((public.price_check_listing(9800) -> 'listing' ->> 'source_name'), 'MercadoLibre', 'the source''s name');
select ok(not (public.price_check_listing(9800) -> 'listing') ? 'description', 'no description (seller''s phone)');
select ok(not (public.price_check_listing(9800) -> 'listing') ? 'images', 'no photos');
select ok(not (public.price_check_listing(9800) -> 'listing') ? 'dealer_id', 'no dealer');
select is((public.price_check_listing(9800) -> 'comparables' ->> 'n')::int, 6,
          'comparables() of an active listing, as matches.price_ref (the source that is off stays out)');
select is(jsonb_array_length(public.price_check_listing(9800) -> 'snapshots'), 2, 'the new and price snapshots only');
select is((public.price_check_listing(9800) -> 'snapshots' -> 0 ->> 'price')::numeric, 11000::numeric, 'oldest first');
select is(public.price_check_listing(9806) -> 'comparables', 'null'::jsonb, 'a gone listing is not compared');
select is(public.price_check_listing(9806) -> 'listing' ->> 'status', 'gone', 'but it has its page');
select is(public.price_check_listing(9810), null, 'a source that is off: no page');
select is(public.price_check_listing(-1), null, 'an unknown listing: null');
reset role;

-- ---------------------------------------------------------------- events
set local role anon;
select lives_ok($$ select public.log_price_check_event('price_check_viewed', 9800) $$, 'off: says nothing');
reset role;
select is((select count(*)::int from public.events where name like 'price_check_%' and props->>'listing_id' in ('9800', '9810')), 0, 'off: writes nothing');
update public.app_config set value = '{"enabled": true, "share": false, "events_per_minute": 2}' where key = 'price_check';
set local role anon;
select public.log_price_check_event('price_check_viewed', 9800);
select public.log_price_check_event('price_check_cta_started', 9800);
select public.log_price_check_event('price_check_outbound_clicked', 9800);
select public.log_price_check_event('price_check_viewed', 9810);
reset role;
select is((select array_agg(name order by id) from public.events where name like 'price_check_%' and props->>'listing_id' in ('9800', '9810')),
          array['price_check_viewed', 'price_check_cta_started'],
          'on: written up to the cap per listing, never for a source that is off');
set local role anon;
select throws_ok($$ select public.log_price_check_event('listing_saved', 9800) $$, '22023', 'invalid_price_check_event',
                 'a name outside the list is refused');
reset role;

select * from finish();
rollback;
