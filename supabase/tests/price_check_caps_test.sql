-- «¿Está bien de precio?»: the caps of 20270129120000_price_check_caps.sql.
-- The global cap of the page's events and the read without comparables().
-- Run with: supabase test db
begin;
create extension if not exists pgtap with schema extensions;
select plan(7);

select ok(not exists (select 1 from pg_proc where oid = to_regprocedure('public.price_check_listing(bigint)')),
          'the one-argument read is gone');
select ok(not has_function_privilege('anon', 'public.price_check_listing(bigint,boolean)', 'execute')
          and not has_function_privilege('authenticated', 'public.price_check_listing(bigint,boolean)', 'execute'),
          'anon and authenticated still cannot read');

insert into public.listings (id, source, external_id, url, title, make, model, trim, year, price, currency,
                             price_usd, mileage_km, transmission, last_seen_at) overriding system value
select 9850 + n, 'mercadolibre', 'pgtap-pcc-' || n, 'https://example.test/pcc' || n, 'Pgtap Tope 1.6',
       'Pgtap', 'Tope', '1.6', 2017, 10000 + n * 500, 'USD', 10000 + n * 500, 100000, 'manual', now()
  from generate_series(0, 6) n;

set local role service_role;
select is((public.price_check_listing(9850) -> 'comparables' ->> 'n')::int, 6, 'by default it compares');
select is(public.price_check_listing(9850, false) -> 'comparables', 'null'::jsonb, 'p_compare false: no comparables()');
select is(public.price_check_listing(9850, false) -> 'listing' ->> 'title', 'Pgtap Tope 1.6', 'but the listing is read');
reset role;

-- Global cap of 3 for all listings, 30 per listing: the fourth event of the minute is not written.
delete from public.events where name like 'price_check_%';
update public.app_config set value = '{"enabled": true, "share": false, "events_per_minute": 30, "events_per_minute_total": 3}'
 where key = 'price_check';
set local role anon;
select public.log_price_check_event('price_check_viewed', 9850 + n) from generate_series(0, 4) n;
reset role;
select is((select count(*)::int from public.events where name like 'price_check_%'), 3,
          'past events_per_minute_total nothing is written, whatever the listing');

-- Without the key: 300.
update public.app_config set value = '{"enabled": true, "share": false}' where key = 'price_check';
set local role anon;
select public.log_price_check_event('price_check_viewed', 9856);
reset role;
select is((select count(*)::int from public.events where name like 'price_check_%'), 4, 'without the key the cap is 300');

select * from finish();
rollback;
