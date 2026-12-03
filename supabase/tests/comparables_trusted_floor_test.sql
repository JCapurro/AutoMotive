-- The trusted-source floor in comparables() (20270131120000_comparables_trusted_floor.sql).
-- Invented data with the shape of the 2026-12 case: a 2022 208-like car at USD 14.715 with 60.000 km,
-- twelve Mercado Libre cars around USD 14.000 (one real cheap one at USD 9.000), one Facebook car with
-- km at USD 8.000, and thirty Facebook down payments at USD 5.000–5.870, each its own title and price,
-- no km. Run with: supabase test db
begin;
create extension if not exists pgtap with schema extensions;
select plan(10);

insert into public.listings (id, source, external_id, url, title, make, model, trim, year, price, currency,
                             price_usd, mileage_km, transmission, last_seen_at) overriding system value
select 9800 + i, 'mercadolibre', 'pgtap-tf-r' || i, 'https://example.test/tf/r' || i, 'Pgtap Ancla Feline AT ' || i,
       'Pgtap', 'Ancla', 'Feline', 2022, p, 'USD', p, 50000 + i * 1500, 'automatic', now()
  from unnest(array[14715, 9000, 12500, 13000, 13500, 14000, 14200, 14500, 14800, 15000, 15500, 16000, 17000])
       with ordinality as u(p, i0), lateral (select (i0 - 1)::int as i) as x;
-- 9800 is the target (USD 14.715, 50.000 km); 9801 is the real cheap one at USD 9.000.
update public.listings set mileage_km = 60000 where id = 9800;

insert into public.listings (id, source, external_id, url, title, make, model, trim, year, price, currency,
                             price_usd, mileage_km, transmission, last_seen_at) overriding system value values
  (9820, 'facebook', 'pgtap-tf-fk', 'https://example.test/tf/fk', '2022 Pgtap Ancla Feline con km',
   'Pgtap', 'Ancla', 'Feline', 2022, 8000, 'USD', 8000, 61000, 'automatic', now());
insert into public.listings (id, source, external_id, url, title, make, model, trim, year, price, currency,
                             price_usd, mileage_km, transmission, last_seen_at) overriding system value
select 9830 + i, 'facebook', 'pgtap-tf-a' || i, 'https://example.test/tf/a' || i,
       'Anticipo Pgtap Ancla Feline numero ' || i, 'Pgtap', 'Ancla', 'Feline', 2022,
       (5000 + i * 30) * 1655, 'ARS', 5000 + i * 30, null, 'automatic', now()
  from generate_series(0, 29) as i;

-- ---------------------------------------------------------------- off: today's reference
select is((select (public.comparables(9800)->>'n')::int), 43, 'off: the thirty down payments count');
select is((select (public.comparables(9800)->>'median')::numeric), 5630.00, 'off: and they are the median');

-- ---------------------------------------------------------------- on
update public.app_config set value = value || '{"trusted_floor": {"ratio": 0.5, "min_n": 10}}' where key = 'comparables';
select is((select (public.comparables(9800)->>'n')::int), 13,
          'on: below half the trusted median is out; the cheap real cars (USD 8.000 and 9.000) stay');
select is((select (public.comparables(9800)->>'median')::numeric), 14200.00, 'on: the median is the real cars''');
select is((select array_agg(k order by k) from jsonb_object_keys(public.comparables(9800)) as k),
          array['dealer_median', 'dealer_n', 'diff_pct', 'level_used', 'median', 'median_km', 'n', 'p25', 'p75',
                'private_median', 'private_n'],
          'on: the same keys as before');

-- A target without a year (its pool spans every year) keeps today's reference.
insert into public.listings (id, source, external_id, url, title, make, model, trim, year, price, currency,
                             price_usd, mileage_km, transmission, last_seen_at) overriding system value values
  (9850, 'mercadolibre', 'pgtap-tf-ny', 'https://example.test/tf/ny', 'Pgtap Ancla Feline AT sin año',
   'Pgtap', 'Ancla', 'Feline', null, 14000, 'USD', 14000, 60000, 'automatic', now());
select is((select (public.comparables(9850)->>'median')::numeric), 5645.00, 'on: a target without a year is off');

-- Not enough trusted comparables (12 Mercado Libre in the pool, 13 asked): today's result.
update public.app_config set value = value || '{"trusted_floor": {"ratio": 0.5, "min_n": 13}}' where key = 'comparables';
select is((select (public.comparables(9800)->>'median')::numeric), 5630.00, 'too few trusted comparables: off');

-- min_n left out defaults to 10.
update public.app_config set value = value || '{"trusted_floor": {"ratio": 0.5}}' where key = 'comparables';
select is((select (public.comparables(9800)->>'median')::numeric), 14200.00, 'min_n defaults to 10');

-- A ratio that is not a fraction, or not a number, is off.
update public.app_config set value = value || '{"trusted_floor": {"ratio": 1.5}}' where key = 'comparables';
select is((select (public.comparables(9800)->>'median')::numeric), 5630.00, 'ratio 1.5 is off');
update public.app_config set value = value || '{"trusted_floor": {"ratio": "0.5"}}' where key = 'comparables';
select is((select (public.comparables(9800)->>'median')::numeric), 5630.00, 'a ratio as text is off');

select * from finish();
rollback;
