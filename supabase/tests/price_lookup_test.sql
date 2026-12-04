-- «¿Está bien de precio?», fase 2 (migration 20270203120000_price_lookup.sql):
-- the switch, the queue, finding a pasted link and comparables for a car typed
-- by hand. Run with: supabase test db
begin;
create extension if not exists pgtap with schema extensions;
select plan(24);

select is((select value from public.app_config where key = 'price_lookup'),
          '{"enabled": false, "per_ip_hour": 20, "per_day": 1000, "ml_per_day": 200}'::jsonb, 'price_lookup is born off');
select ok(not has_table_privilege('anon', 'public.price_lookup_requests', 'select')
          and not has_table_privilege('authenticated', 'public.price_lookup_requests', 'select'),
          'the queue is closed to anon and authenticated');
select ok(not has_function_privilege('anon', 'public.price_lookup_request(text,text)', 'execute')
          and not has_function_privilege('authenticated', 'public.price_lookup_request(text,text)', 'execute'),
          'nor can they queue');
select ok(not has_function_privilege('anon', 'public.price_check_car(text,text,integer,integer,numeric,text)', 'execute')
          and not has_function_privilege('anon', 'public.price_lookup_find(text,text,text)', 'execute'),
          'anon reads neither the comparison nor the finder');
select ok(has_function_privilege('service_role', 'public.price_check_car(text,text,integer,integer,numeric,text)', 'execute'),
          'the service role (the page) does');

-- ---------------------------------------------------------------- the queue
set local role service_role;
select is(public.price_lookup_request('MLA1000000001', 'https://auto.mercadolibre.com.ar/MLA-1000000001-_JM'), null,
          'off: nothing is queued');
reset role;
delete from public.price_lookup_requests;
update public.app_config set value = '{"enabled": true, "ml_per_day": 2}' where key = 'price_lookup';
set local role service_role;
select isnt(public.price_lookup_request('MLA1000000001', 'https://auto.mercadolibre.com.ar/MLA-1000000001-_JM'), null,
            'on: queued');
select is(public.price_lookup_request('MLA1000000001', 'https://auto.mercadolibre.com.ar/MLA-1000000001-_JM'),
          (select id from public.price_lookup_requests), 'the same ad again: the same request');
select isnt(public.price_lookup_request('MLA1000000002', 'https://auto.mercadolibre.com.ar/MLA-1000000002-_JM'), null,
            'a second ad');
select is(public.price_lookup_request('MLA1000000003', 'https://auto.mercadolibre.com.ar/MLA-1000000003-_JM'), null,
          'past ml_per_day: null');
reset role;

-- ---------------------------------------------------------------- comparables of a car typed by hand
insert into public.sources (id, name, enabled, crawl_interval_seconds) values ('pgtap_off', 'Pgtap apagada', false, 3600)
on conflict (id) do nothing;
insert into public.listings (id, source, external_id, url, title, make, model, trim, year, price, currency, price_usd,
                             mileage_km, transmission, last_seen_at) overriding system value
select 9900 + n, 'kavak', 'pgtap-pl-' || n, 'https://www.kavak.com/ar/venta/pgtap-' || n, 'Pgtap Lookup ' || n,
       'Pgtap', 'Lookup', '1.6', 2017, 10000 + n * 500, 'USD', 10000 + n * 500, 100000, 'manual', now()
  from generate_series(0, 6) n;
insert into public.listings (id, source, external_id, url, title, make, model, year, price, currency, price_usd,
                             mileage_km, last_seen_at, price_partial) overriding system value values
  -- A cheap part that the p75 floor leaves out, a far year, far km, and the
  -- target (a down payment: out of every pool) comparables() is asked about.
  (9910, 'kavak', 'pgtap-pl-cheap', 'https://www.kavak.com/ar/venta/pgtap-cheap', 'Pgtap Lookup', 'Pgtap', 'Lookup',
   2017, 1000, 'USD', 1000, 100000, now(), false),
  (9911, 'kavak', 'pgtap-pl-old', 'https://www.kavak.com/ar/venta/pgtap-old', 'Pgtap Lookup', 'Pgtap', 'Lookup',
   2010, 30000, 'USD', 30000, 100000, now(), false),
  (9912, 'kavak', 'pgtap-pl-km', 'https://www.kavak.com/ar/venta/pgtap-km', 'Pgtap Lookup', 'Pgtap', 'Lookup',
   2017, 30000, 'USD', 30000, 300000, now(), false),
  (9913, 'kavak', 'pgtap-pl-target', 'https://www.kavak.com/ar/venta/pgtap-target', 'Pgtap Target', 'Pgtap', 'Lookup',
   2017, 12000, 'USD', 12000, 100000, now(), true);

create temp table car as
  select public.price_check_car('pgtap', 'LOOKUP', 2017, 100000, 12000, 'USD') as j;
select is((select (j -> 'comparables' ->> 'n')::int from car), 7, 'the seven that look like it (make and model in any case)');
select is((select (j -> 'comparables' ->> 'median')::numeric from car), 11500.00, 'their median');
select results_eq(
  $$ select (j->'comparables'->>'n')::int, (j->'comparables'->>'median')::numeric, (j->'comparables'->>'p25')::numeric,
            (j->'comparables'->>'p75')::numeric, (j->'comparables'->>'diff_pct')::numeric from car $$,
  $$ select (c->>'n')::int, (c->>'median')::numeric, (c->>'p25')::numeric, (c->>'p75')::numeric, (c->>'diff_pct')::numeric
       from (select public.comparables(9913) as c) q $$,
  'the same numbers comparables() gives a listing of that car (one definition)');
select is((select (j ->> 'price_usd')::numeric from car), 12000::numeric, 'the typed price in dollars');

insert into public.fx_rates (date, kind, rate) values ((current_date + 1), 'blue', 1000);
select is((public.price_check_car('Pgtap', 'Lookup', 2017, null, 12000000, 'ARS') ->> 'price_usd')::numeric, 12000.00,
          'pesos at the latest blue');
select is((public.price_check_car('Pgtap', 'Lookup', 2017, null, 12000, 'USD') -> 'comparables' ->> 'n')::int, 8,
          'without km, any km');
select is((public.price_check_car('Pgtap', 'Nada', 2017, null, 12000, 'USD') -> 'comparables' ->> 'n')::int, 0,
          'a model we don''t have');

-- ---------------------------------------------------------------- finding a link
select is(public.price_lookup_find('kavak', null, 'kavak.com/ar/venta/pgtap-3'), 9903::bigint, 'by URL');
select is(public.price_lookup_find('kavak', 'pgtap-pl-4', null), 9904::bigint, 'by external id');
update public.listings set source = 'pgtap_off' where id = 9904;
select is(public.price_lookup_find('pgtap_off', 'pgtap-pl-4', null), null, 'never a source that is off');
select is(public.price_lookup_find('kavak', null, 'kavak.com/ar/venta/pgtap'), null, 'not a prefix');

-- ---------------------------------------------------------------- the same, with production's comparables rules
-- (PR #214–#216): Facebook clones count once, and its down payments fall under
-- the trusted floor, also when only the any-km anchor can say so.
update public.app_config set value = value || '{"once_sources": ["facebook"], "confirm_sources": ["mercadolibre"],
  "trusted_floor": {"ratio": 0.5, "min_n": 5}, "trusted_anchor_any_km": true}' where key = 'comparables';
insert into public.listings (id, source, external_id, url, title, make, model, year, price, currency, price_usd,
                             mileage_km, last_seen_at, price_partial) overriding system value
-- Trusted (ML) at ordinary km, and Facebook: five clones of one ad plus seven
-- down payments, none with km.
select 9920 + n, 'mercadolibre', 'MLA99200000' || n, 'https://auto.mercadolibre.com.ar/MLA-99200000' || n,
       'Pgtap Piso', 'Pgtap', 'Piso', 2020, 15000 + n * 100, 'USD', 15000 + n * 100, 60000, now(), false
  from generate_series(0, 5) n
union all
select 9930 + n, 'facebook', 'pgtap-fb-' || n, 'https://www.facebook.com/marketplace/item/' || n,
       '2020 Pgtap Piso', 'Pgtap', 'Piso', 2020, 9000, 'USD', 9000, null, now(), false
  from generate_series(0, 4) n
union all
select 9940 + n, 'facebook', 'pgtap-fb-a' || n, 'https://www.facebook.com/marketplace/item/a' || n,
       'Pgtap Piso ' || n, 'Pgtap', 'Piso', 2020, 4000 + n * 50, 'USD', 4000 + n * 50, null, now(), false
  from generate_series(0, 6) n
union all
-- Targets: ordinary km (anchor from the pool) and unusual km (anchor at any km).
select 9950, 'kavak', 'pgtap-t1', 'https://www.kavak.com/ar/venta/t1', 'T', 'Pgtap', 'Piso', 2020, 14000, 'USD', 14000, 60000, now(), true
union all
select 9951, 'kavak', 'pgtap-t2', 'https://www.kavak.com/ar/venta/t2', 'T', 'Pgtap', 'Piso', 2020, 14000, 'USD', 14000, 5, now(), true;
update public.listings set last_full_seen_at = now() where id between 9920 and 9925;

select results_eq(
  $$ select (c->>'n')::int, (c->>'median')::numeric, (c->>'p25')::numeric, (c->>'p75')::numeric
       from (select public.price_check_car('Pgtap', 'Piso', 2020, 60000, 14000, 'USD') -> 'comparables' as c) q $$,
  $$ select (c->>'n')::int, (c->>'median')::numeric, (c->>'p25')::numeric, (c->>'p75')::numeric
       from (select public.comparables(9950) as c) q $$,
  'clones and floor: the same numbers as comparables()');
select results_eq(
  $$ select (c->>'n')::int, (c->>'median')::numeric
       from (select public.price_check_car('Pgtap', 'Piso', 2020, 5, 14000, 'USD') -> 'comparables' as c) q $$,
  $$ select (c->>'n')::int, (c->>'median')::numeric from (select public.comparables(9951) as c) q $$,
  'unusual km (any-km anchor): the same numbers too');
select cmp_ok((public.price_check_car('Pgtap', 'Piso', 2020, 60000, 14000, 'USD') -> 'comparables' ->> 'median')::numeric,
              '>', 14000::numeric, 'the down payments are out of the reference');

select * from finish();
rollback;
