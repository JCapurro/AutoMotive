-- «Precios publicados» in the guides (20270130120000_guide_prices): the switch,
-- who can read the table and which listings count.
begin;
create extension if not exists pgtap with schema extensions;
set local search_path = public, extensions;
select no_plan();

-- 1. The switch ships off.
select is(
  (select value from public.app_config where key = 'guide_prices'),
  '{"enabled": false, "min_n": 8, "min_years": 2}'::jsonb,
  'guide_prices: the migration seeds it off, 8 listings a year, 2 years'
);

-- 2. Service role only.
select ok(not has_function_privilege('anon', 'public.guide_price_table(text,text,integer,integer)', 'execute'), 'guide_price_table: not for anon');
select ok(not has_function_privilege('authenticated', 'public.guide_price_table(text,text,integer,integer)', 'execute'), 'guide_price_table: not for signed-in users');
select ok(has_function_privilege('service_role', 'public.guide_price_table(text,text,integer,integer)', 'execute'), 'guide_price_table: for the service role');

-- 3. An invented model. Every listing is active, seen now and from a confirm_source unless it says otherwise.
-- 2020: 9 good (10.000 to 18.000) plus a Facebook, a «directo» and a price_partial one, far above.
-- 2019: 8 good (8.000 to 15.000) plus one far too low (below 0,35 × the year's p75).
-- 2018: 7 good: under min_n.
-- 2026: 8 good (0 km) plus one gone, one «_not_vehicle», one repost and one unconfirmed.
insert into public.listings (source, external_id, url, title, make, model, year, price, currency, price_usd, mileage_km, status)
select 'mercadolibre', 'gp-2020-' || i, 'https://example.com/gp-2020-' || i, 'Pgtap Precios', 'Pgtap', 'Precios',
       2020, 9000 + 1000 * i, 'USD', 9000 + 1000 * i, 60000 + 1000 * i, 'active'
  from generate_series(1, 9) i;
insert into public.listings (source, external_id, url, title, make, model, year, price, currency, price_usd, mileage_km, status, price_partial)
values ('facebook',     'gp-2020-fb',      'https://example.com/gp-2020-fb',      'Pgtap Precios', 'Pgtap', 'Precios', 2020, 50000, 'USD', 50000, 60000, 'active', false),
       ('directo',      'gp-2020-directo', 'https://example.com/gp-2020-directo', 'Pgtap Precios', 'Pgtap', 'Precios', 2020, 50000, 'USD', 50000, 60000, 'active', false),
       ('mercadolibre', 'gp-2020-partial', 'https://example.com/gp-2020-partial', 'Pgtap Precios', 'Pgtap', 'Precios', 2020, 50000, 'USD', 50000, 60000, 'active', true);
insert into public.listings (source, external_id, url, title, make, model, year, price, currency, price_usd, mileage_km, status)
select 'rosariogarage', 'gp-2019-' || i, 'https://example.com/gp-2019-' || i, 'Pgtap Precios', 'pgtap', 'PRECIOS',
       2019, 7000 + 1000 * i, 'USD', 7000 + 1000 * i, 80000, 'active'
  from generate_series(1, 8) i;
insert into public.listings (source, external_id, url, title, make, model, year, price, currency, price_usd, mileage_km, status)
values ('rosariogarage', 'gp-2019-low', 'https://example.com/gp-2019-low', 'Pgtap Precios', 'Pgtap', 'Precios', 2019, 1000, 'USD', 1000, 80000, 'active');
insert into public.listings (source, external_id, url, title, make, model, year, price, currency, price_usd, mileage_km, status)
select 'mercadolibre', 'gp-2018-' || i, 'https://example.com/gp-2018-' || i, 'Pgtap Precios', 'Pgtap', 'Precios',
       2018, 6000 + 1000 * i, 'USD', 6000 + 1000 * i, 90000, 'active'
  from generate_series(1, 7) i;
insert into public.listings (source, external_id, url, title, make, model, year, price, currency, price_usd, mileage_km, status)
select 'mercadolibre', 'gp-2026-' || i, 'https://example.com/gp-2026-' || i, 'Pgtap Precios', 'Pgtap', 'Precios',
       2026, 28000 + 100 * i, 'USD', 28000 + 100 * i, 0, 'active'
  from generate_series(1, 8) i;
insert into public.listings (source, external_id, url, title, make, model, year, price, currency, price_usd, mileage_km, status, attributes, last_seen_at)
values ('mercadolibre', 'gp-2026-gone',  'https://example.com/gp-2026-gone',  'Pgtap Precios', 'Pgtap', 'Precios', 2026, 90000, 'USD', 90000, 0, 'gone', '{}', now()),
       ('mercadolibre', 'gp-2026-thing', 'https://example.com/gp-2026-thing', 'Pgtap Precios', 'Pgtap', 'Precios', 2026, 90000, 'USD', 90000, 0, 'active', '{"_not_vehicle": true}', now()),
       ('carone',       'gp-2026-old',   'https://example.com/gp-2026-old',   'Pgtap Precios', 'Pgtap', 'Precios', 2026, 90000, 'USD', 90000, 0, 'active', '{}', now() - interval '5 days');
insert into public.listings (source, external_id, url, title, make, model, year, price, currency, price_usd, mileage_km, status, probable_repost_of)
values ('mercadolibre', 'gp-2026-repost', 'https://example.com/gp-2026-repost', 'Pgtap Precios', 'Pgtap', 'Precios', 2026, 90000, 'USD', 90000, 0, 'active',
        (select id from public.listings where external_id = 'gp-2026-1'));
-- carone read its whole stock of the model after the old one was last seen: it is «unconfirmed».
insert into public.crawl_targets (source, make, model, query, last_run_at, last_full_read_at, first_run_done)
values ('carone', 'Pgtap', 'Precios', '{}', now(), now(), true);

create temp table t as select public.guide_price_table('Pgtap', 'Precios', 2018, 2020) as v;
create temp table y as select (e->>'year')::int as year, e from t, jsonb_array_elements(t.v->'years') e;

-- 4. The table.
select is((select array_agg(year order by year) from y), array[2019, 2020], 'min_n hides 2018 (7 listings); oldest first');
select is((select (v->>'n')::int from t), 17, 'n is the sum of the kept years');
select is((select v->>'as_of' from t), (now() at time zone 'America/Argentina/Buenos_Aires')::date::text, 'as_of is today');
select is((select e from y where year = 2020),
          '{"year": 2020, "n": 9, "median": 14000, "p25": 12000, "p75": 16000, "median_km": 65000}'::jsonb,
          '2020: the nine good ones, with median, p25, p75 and median km');
select is((select (e->>'n')::int from y where year = 2019), 8, 'the floor drops the far-too-low 2019 price');
select is((select (e->>'median')::int from y where year = 2019), 11500, '2019 median without it');

-- 5. Each excluded 2020 row is excluded by its own rule: fixing it brings it in.
create function pg_temp.n_of(p_year int) returns int language sql as $$
  select (e->>'n')::int from jsonb_array_elements(public.guide_price_table('Pgtap', 'Precios', 2018, 2026)->'years') e
   where (e->>'year')::int = p_year
$$;
update public.listings set source = 'mercadolibre', external_id = 'gp-2020-fb-ml' where external_id = 'gp-2020-fb';
select is(pg_temp.n_of(2020), 10, 'a Facebook listing does not count (the same one from Mercado Libre does)');
update public.listings set source = 'mercadolibre', external_id = 'gp-2020-directo-ml' where external_id = 'gp-2020-directo';
select is(pg_temp.n_of(2020), 11, 'a «directo» listing does not count');
update public.listings set price_partial = false where external_id = 'gp-2020-partial';
select is(pg_temp.n_of(2020), 12, 'a price_partial listing does not count');
update public.listings set price_usd = 8000 where external_id = 'gp-2019-low';
select is(pg_temp.n_of(2019), 9, 'the low 2019 price counted once it is above the floor');

-- 6. 2026: only the eight good ones (not gone, not «_not_vehicle», not a repost, not unconfirmed).
select is(pg_temp.n_of(2026), 8, 'gone, not a vehicle, reposts and unconfirmed listings do not count');
delete from public.crawl_targets where source = 'carone' and make = 'Pgtap';
select is(pg_temp.n_of(2026), 9, 'without the full read, the old carone listing counts');

-- 7. p_year_to null: up to next year.
select is((select array_agg((e->>'year')::int order by (e->>'year')::int)
             from jsonb_array_elements(public.guide_price_table('Pgtap', 'Precios', 2019, null)->'years') e),
          array[2019, 2020, 2026], 'p_year_to null reaches the newest years');

-- 8. Too few years: null.
select is(public.guide_price_table('Pgtap', 'Precios', 2020, 2020), null, 'one year under min_years 2: null');
update public.app_config set value = jsonb_set(value, '{min_years}', '4') where key = 'guide_prices';
select is(public.guide_price_table('Pgtap', 'Precios', 2018, null), null, 'three years under min_years 4: null');
update public.app_config set value = jsonb_set(value, '{min_years}', '2') || '{"min_n": 7}' where key = 'guide_prices';
select is((select jsonb_array_length(public.guide_price_table('Pgtap', 'Precios', 2018, 2020)->'years')), 3, 'min_n 7 shows 2018');
select is(public.guide_price_table('Nadie', 'Nada', 2010, null), null, 'a model without listings: null');

-- 9. The block's link is a guide event.
select ok(pg_get_functiondef('public.log_guide_event(text,text,text)'::regprocedure) like '%guide_prices_cta_clicked%',
          'log_guide_event accepts guide_prices_cta_clicked');

select * from finish();
rollback;
