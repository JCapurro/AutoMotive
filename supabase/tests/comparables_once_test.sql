-- Facebook clones count once in comparables() (20270130120000_comparables_once_per_family.sql).
-- Invented data with the shape of the 2026-12 case: a 2020 208-like car at USD 13.897 with 91.000 km,
-- seven real cars around USD 12.000 and one Facebook ad copied ten times at ARS 9.000.000 (USD 5.438),
-- another year in front of each title, no km. Run with: supabase test db
begin;
create extension if not exists pgtap with schema extensions;
select plan(8);

insert into public.listings (id, source, external_id, url, title, make, model, trim, year, price, currency,
                             price_usd, mileage_km, transmission, last_seen_at) overriding system value values
  (9950, 'mercadolibre', 'pgtap-once-t', 'https://example.test/once/t', 'Pgtap Once Feline AT',
   'Pgtap', 'Once', 'Feline', 2020, 13897, 'USD', 13897, 91000, 'automatic', now()),
  (9951, 'mercadolibre', 'pgtap-once-r1', 'https://example.test/once/r1', 'Pgtap Once Feline AT 1',
   'Pgtap', 'Once', 'Feline', 2020, 11000, 'USD', 11000, 80000, 'automatic', now()),
  (9952, 'mercadolibre', 'pgtap-once-r2', 'https://example.test/once/r2', 'Pgtap Once Feline AT 2',
   'Pgtap', 'Once', 'Feline', 2020, 11500, 'USD', 11500, 83000, 'automatic', now()),
  (9953, 'mercadolibre', 'pgtap-once-r3', 'https://example.test/once/r3', 'Pgtap Once Feline AT 3',
   'Pgtap', 'Once', 'Feline', 2020, 12000, 'USD', 12000, 86000, 'automatic', now()),
  (9954, 'mercadolibre', 'pgtap-once-r4', 'https://example.test/once/r4', 'Pgtap Once Feline AT 4',
   'Pgtap', 'Once', 'Feline', 2020, 12200, 'USD', 12200, 89000, 'automatic', now()),
  (9955, 'mercadolibre', 'pgtap-once-r5', 'https://example.test/once/r5', 'Pgtap Once Feline AT 5',
   'Pgtap', 'Once', 'Feline', 2020, 12500, 'USD', 12500, 92000, 'automatic', now()),
  (9956, 'mercadolibre', 'pgtap-once-r6', 'https://example.test/once/r6', 'Pgtap Once Feline AT 6',
   'Pgtap', 'Once', 'Feline', 2020, 13000, 'USD', 13000, 95000, 'automatic', now()),
  (9957, 'mercadolibre', 'pgtap-once-r7', 'https://example.test/once/r7', 'Pgtap Once Feline AT 7',
   'Pgtap', 'Once', 'Feline', 2020, 14000, 'USD', 14000, 98000, 'automatic', now());
-- The clones: 9960 first, then nine more with 2019, 2020 or 2021 in front and the title's spacing and case changed.
insert into public.listings (id, source, external_id, url, title, make, model, trim, year, price, currency,
                             price_usd, mileage_km, transmission, last_seen_at) overriding system value
select 9960 + i, 'facebook', 'pgtap-once-c' || i, 'https://example.test/once/c' || i,
       (2019 + i % 3) || case when i % 2 = 0 then ' Vendo Pgtap Once 1.6 Feline Tiptronic impecable'
                              else '  VENDO pgtap once 1.6 feline  tiptronic IMPECABLE' end,
       'Pgtap', 'Once', 'Feline', 2019 + i % 3, 9000000, 'ARS', 5438.07, null, 'automatic', now()
  from generate_series(0, 9) as i;

-- ---------------------------------------------------------------- off: today's reference
select is((select (public.comparables(9950)->>'n')::int), 17, 'off: the ten copies count as ten cars');
select is((select (public.comparables(9950)->>'median')::numeric), 5438.07, 'off: and they are the median');

-- ---------------------------------------------------------------- on
update public.app_config set value = value || '{"once_sources": ["facebook"]}' where key = 'comparables';
select is((select (public.comparables(9950)->>'n')::int), 8, 'on: the family counts once');
select is((select (public.comparables(9950)->>'median')::numeric), 12100.00, 'on: the median is the real cars''');

-- Same title and price with a stated km each: two more cars.
insert into public.listings (id, source, external_id, url, title, make, model, trim, year, price, currency,
                             price_usd, mileage_km, transmission, last_seen_at) overriding system value values
  (9975, 'facebook', 'pgtap-once-k1', 'https://example.test/once/k1', '2020 Vendo Pgtap Once 1.6 Feline Tiptronic impecable',
   'Pgtap', 'Once', 'Feline', 2020, 9000000, 'ARS', 5438.07, 80000, 'automatic', now()),
  (9976, 'facebook', 'pgtap-once-k2', 'https://example.test/once/k2', '2020 Vendo Pgtap Once 1.6 Feline Tiptronic impecable',
   'Pgtap', 'Once', 'Feline', 2020, 9000000, 'ARS', 5438.07, 100000, 'automatic', now());
select is((select (public.comparables(9950)->>'n')::int), 10, 'on: a different stated km is another car');

-- The same title and price on another source is not a family.
insert into public.listings (id, source, external_id, url, title, make, model, trim, year, price, currency,
                             price_usd, mileage_km, transmission, last_seen_at) overriding system value values
  (9977, 'mercadolibre', 'pgtap-once-m1', 'https://example.test/once/m1', 'Pgtap Once Feline AT', 'Pgtap', 'Once',
   'Feline', 2020, 12300, 'USD', 12300, 90000, 'automatic', now()),
  (9978, 'mercadolibre', 'pgtap-once-m2', 'https://example.test/once/m2', 'Pgtap Once Feline AT', 'Pgtap', 'Once',
   'Feline', 2020, 12300, 'USD', 12300, 90000, 'automatic', now());
select is((select (public.comparables(9950)->>'n')::int), 12, 'on: only the sources in once_sources collapse');

-- A clone's own family is out of its reference, as the listing itself is.
select is((select (public.comparables(9963)->>'n')::int), 12,
          'on: a copy is compared with every car but its own copies (7 real, 2 with km, 2 more and 9950)');

update public.app_config set value = value || '{"once_sources": []}' where key = 'comparables';
select is((select (public.comparables(9950)->>'n')::int), 21, 'once_sources [] is off again');

select * from finish();
rollback;
