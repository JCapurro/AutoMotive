-- Agencias: «Ver el mercado» with many listings (migration 20270122120000_dealer_market_listings_sample.sql).
-- One transaction, rolled back.
begin;
create extension if not exists pgtap with schema extensions;
select no_plan();

insert into auth.users (instance_id, id, aud, role, email, created_at, updated_at) values
  ('00000000-0000-0000-0000-000000000000', 'd9000000-0000-0000-0000-00000000000a', 'authenticated', 'authenticated', 'a@msm.test', now(), now());
update public.app_config set value = value || '{"enabled": true}' where key = 'dealer_program';
update public.app_config set value = value || '{"min_n": 5}' where key = 'comparables';

-- Pgsm Mucho 2017: 1.200 listings at USD 10.001 to 11.200. Pgsm Poco 2017: 10.
insert into public.listings (id, source, external_id, url, title, make, model, year, price, currency, price_usd,
                             status, price_partial, last_seen_at, attributes)
overriding system value
select 9900000 + g, 'mercadolibre', 'MSM-' || g, 'https://example.test/msm-' || g, 'Mucho', 'Pgsm', 'Mucho', 2017,
       10000 + g, 'USD', 10000 + g, 'active', false, now(), '{}'
  from generate_series(1, 1200) g;
insert into public.listings (id, source, external_id, url, title, make, model, year, price, currency, price_usd,
                             status, price_partial, last_seen_at, attributes)
overriding system value
select 9910000 + g, 'mercadolibre', 'MSP-' || g, 'https://example.test/msp-' || g, 'Poco', 'Pgsm', 'Poco', 2017,
       10000 + g, 'USD', 10000 + g, 'active', false, now(), '{}'
  from generate_series(1, 10) g;

-- Pgsm Ruta 2017: 800 listings; only every 40th (20 of them) near 100.000 km, the rest at 300.000.
insert into public.listings (id, source, external_id, url, title, make, model, year, mileage_km, price, currency, price_usd,
                             status, price_partial, last_seen_at, attributes)
overriding system value
select 9920000 + g, 'mercadolibre', 'MSR-' || g, 'https://example.test/msr-' || g, 'Ruta', 'Pgsm', 'Ruta', 2017,
       case when g % 40 = 0 then 100000 else 300000 end, 10000 + g, 'USD', 10000 + g, 'active', false, now(), '{}'
  from generate_series(1, 800) g;

set local role authenticated;
set local request.jwt.claims = '{"sub": "d9000000-0000-0000-0000-00000000000a", "role": "authenticated"}';
select lives_ok($$select public.create_dealer('Msm A', 'Quilmes', -34.72, -58.25)$$, 'dealer A');
select lives_ok($$select public.dealer_upsert_item(null, '{"make": "Pgsm", "model": "Mucho", "year": 2017, "price": 10600, "currency": "USD"}')$$, 'a car of a model with many listings');
select lives_ok($$select public.dealer_upsert_item(null, '{"make": "Pgsm", "model": "Poco", "year": 2017, "price": 10005, "currency": "USD"}')$$, 'and one with few');
select lives_ok($$select public.dealer_upsert_item(null, '{"make": "Pgsm", "model": "Ruta", "year": 2017, "mileage_km": 100000, "price": 10400, "currency": "USD"}')$$,
                'and one whose reference (similar km) is smaller than its model');
reset role;
update public.dealers set approved_at = now() where name = 'Msm A';   -- the market needs the plan (20270218120000)
select set_config('ms.km', (select id::text from public.dealer_stock_items where model = 'Ruta'), true);
select set_config('ms.many', (select id::text from public.dealer_stock_items where model = 'Mucho'), true);
select set_config('ms.few', (select id::text from public.dealer_stock_items where model = 'Poco'), true);

set local role authenticated;
set local request.jwt.claims = '{"sub": "d9000000-0000-0000-0000-00000000000a", "role": "authenticated"}';
select is((select count(*)::int from public.dealer_market_listings(current_setting('ms.many')::bigint)), 500,
          'more than 500 listings: a sample of 500');
select is((select array[min(market_n), max(market_n), min(ref_n), max(ref_n)] from public.dealer_market_listings(current_setting('ms.many')::bigint)),
          array[1200, 1200, 1200, 1200], '... each row says how many there are (a car without km: all are reference)');
-- rank r (0-based) is kept when r = floor((g + 0.5) * 1200 / 500): the first is rank 1, the last rank 1198.
select is((select array[min(price_usd), max(price_usd)] from public.dealer_market_listings(current_setting('ms.many')::bigint)),
          array[10002, 11199]::numeric[], '... spread over every price, not the cheapest 500');
select is((select percentile_cont(0.5) within group (order by price_usd) from public.dealer_market_listings(current_setting('ms.many')::bigint)),
          (select percentile_cont(0.5) within group (order by price_usd) from public.listings where model = 'Mucho' and make = 'Pgsm'),
          '... with the median of all of them');
select is((select array[count(*) filter (where model_sample)::int, count(*) filter (where ref_sample)::int]
             from public.dealer_market_listings(current_setting('ms.many')::bigint)),
          array[500, 500], '... the same 500 in the model''s sample and the reference''s (all are reference)');
select is((select count(distinct listing_id)::int from public.dealer_market_listings(current_setting('ms.many')::bigint)), 500, '... no listing twice');
select is((select array_agg(listing_id order by listing_id) from public.dealer_market_listings(current_setting('ms.many')::bigint)),
          (select array_agg(listing_id order by listing_id) from public.dealer_market_listings(current_setting('ms.many')::bigint)),
          '... the same rows every time');
select is((select array[count(*)::int, min(market_n), min(ref_n)] from public.dealer_market_listings(current_setting('ms.few')::bigint)),
          array[10, 10, 10], '500 or fewer: every one, with the same totals');
-- A reference by km, smaller than the model: the model is sampled, the reference comes whole.
select is((select array[min(market_n), min(ref_n), count(*) filter (where model_sample)::int, count(*) filter (where ref_sample)::int,
                        count(*) filter (where in_ref)::int]
             from public.dealer_market_listings(current_setting('ms.km')::bigint)),
          array[800, 20, 500, 20, 20], 'a reference of 20 in a model of 800: 500 of the model, all 20 of the reference');
select is((select array_agg(listing_id order by listing_id) from public.dealer_market_listings(current_setting('ms.km')::bigint) where ref_sample),
          (select array_agg((9920000 + g)::bigint order by g) from generate_series(40, 800, 40) g),
          '... the 20 near 100.000 km, every one');
select ok((select count(*) between 500 and 520 from public.dealer_market_listings(current_setting('ms.km')::bigint)),
          '... the rows are the two samples together');
select ok((select bool_and(in_ref) from public.dealer_market_listings(current_setting('ms.km')::bigint) where ref_sample),
          '... the reference sample holds only reference listings');
reset role;

select * from finish();
rollback;
