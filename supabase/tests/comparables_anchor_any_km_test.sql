-- The trusted anchor at any km in comparables() (20270201120000_comparables_trusted_anchor_any_km.sql).
-- Invented data with the shape of the 2026-12 case: a 2024 208-like car with 11 km at USD 17.000. Within
-- ±25 % of its km nothing has km, so its pool is the listings without km: one Mercado Libre car at
-- USD 16.000, six Facebook cars at USD 15.000–17.500 and twenty Facebook down payments at USD 5.000–5.570,
-- each its own title and price. Eight Mercado Libre cars of its year with 40.000+ km (USD 15.000–16.750)
-- sit outside the km window; ten Mercado Libre cars of 2020 at USD 5.000 sit outside the year window.
-- Run with: supabase test db
begin;
create extension if not exists pgtap with schema extensions;
select plan(8);

insert into public.listings (id, source, external_id, url, title, make, model, trim, year, price, currency,
                             price_usd, mileage_km, transmission, last_seen_at) overriding system value values
  (9900, 'mercadolibre', 'pgtap-ak-t', 'https://example.test/ak/t', 'Pgtap Kmrara Allure AT 0 km',
   'Pgtap', 'Kmrara', 'Allure', 2024, 17000, 'USD', 17000, 11, 'automatic', now()),
  (9909, 'mercadolibre', 'pgtap-ak-nk', 'https://example.test/ak/nk', 'Pgtap Kmrara Allure AT sin km',
   'Pgtap', 'Kmrara', 'Allure', 2024, 16000, 'USD', 16000, null, 'automatic', now());
-- Trusted, same year, km far from 11: out of the pool, in the wide anchor.
insert into public.listings (id, source, external_id, url, title, make, model, trim, year, price, currency,
                             price_usd, mileage_km, transmission, last_seen_at) overriding system value
select 9901 + i, 'mercadolibre', 'pgtap-ak-r' || i, 'https://example.test/ak/r' || i, 'Pgtap Kmrara Allure AT ' || i,
       'Pgtap', 'Kmrara', 'Allure', 2024, 15000 + i * 250, 'USD', 15000 + i * 250, 40000 + i * 2000, 'automatic', now()
  from generate_series(0, 7) as i;
-- Trusted, cheap, 2020: outside the year window, in neither.
insert into public.listings (id, source, external_id, url, title, make, model, trim, year, price, currency,
                             price_usd, mileage_km, transmission, last_seen_at) overriding system value
select 9940 + i, 'mercadolibre', 'pgtap-ak-o' || i, 'https://example.test/ak/o' || i, 'Pgtap Kmrara Allure 2020 ' || i,
       'Pgtap', 'Kmrara', 'Allure', 2020, 5000, 'USD', 5000, 40000 + i * 2000, 'automatic', now()
  from generate_series(0, 9) as i;
-- Facebook without km: twenty down payments and six real cars.
insert into public.listings (id, source, external_id, url, title, make, model, trim, year, price, currency,
                             price_usd, mileage_km, transmission, last_seen_at) overriding system value
select 9910 + i, 'facebook', 'pgtap-ak-a' || i, 'https://example.test/ak/a' || i,
       'Anticipo Pgtap Kmrara Allure numero ' || i, 'Pgtap', 'Kmrara', 'Allure', 2024,
       (5000 + i * 30) * 1655, 'ARS', 5000 + i * 30, null, 'automatic', now()
  from generate_series(0, 19) as i;
insert into public.listings (id, source, external_id, url, title, make, model, trim, year, price, currency,
                             price_usd, mileage_km, transmission, last_seen_at) overriding system value
select 9930 + i, 'facebook', 'pgtap-ak-f' || i, 'https://example.test/ak/f' || i,
       'Pgtap Kmrara Allure impecable ' || i, 'Pgtap', 'Kmrara', 'Allure', 2024,
       15000 + i * 500, 'USD', 15000 + i * 500, null, 'automatic', now()
  from generate_series(0, 5) as i;

-- ---------------------------------------------------------------- trusted floor on, the key absent
update public.app_config set value = (value - 'trusted_anchor_any_km') || '{"trusted_floor": {"ratio": 0.5, "min_n": 5}}'
 where key = 'comparables';
select is((select (public.comparables(9900)->>'n')::int), 27,
          'key absent: one trusted comparable in the pool, the floor has no anchor');
select is((select (public.comparables(9900)->>'median')::numeric), 5390.00, 'key absent: the down payments are the median');

-- ---------------------------------------------------------------- on
update public.app_config set value = value || '{"trusted_anchor_any_km": true}' where key = 'comparables';
-- Anchor: the nine trusted cars of 2023–2025 at any km (median USD 16.000, not the 2020 ones), floor USD 8.000.
select is((select (public.comparables(9900)->>'n')::int), 7,
          'on: the down payments are out, the real cars without km stay');
select is((select (public.comparables(9900)->>'median')::numeric), 16000.00, 'on: the median is the real cars''');
select is((select array_agg(k order by k) from jsonb_object_keys(public.comparables(9900)) as k),
          array['dealer_median', 'dealer_n', 'diff_pct', 'level_used', 'median', 'median_km', 'n', 'p25', 'p75',
                'private_median', 'private_n'],
          'on: the same keys as before');

-- Only the JSON boolean true turns it on.
update public.app_config set value = value || '{"trusted_anchor_any_km": "true"}' where key = 'comparables';
select is((select (public.comparables(9900)->>'median')::numeric), 5390.00, 'the key as text is off');

-- It reads trusted_floor's ratio and min_n: without trusted_floor it does nothing.
update public.app_config set value = (value - 'trusted_floor') || '{"trusted_anchor_any_km": true}' where key = 'comparables';
select is((select (public.comparables(9900)->>'median')::numeric), 5390.00, 'without trusted_floor it is off');

-- Too few trusted cars at any km (9 in the year window, 10 asked): no anchor.
update public.app_config set value = value || '{"trusted_floor": {"ratio": 0.5, "min_n": 10}}' where key = 'comparables';
select is((select (public.comparables(9900)->>'median')::numeric), 5390.00, 'too few trusted at any km: off');

select * from finish();
rollback;
