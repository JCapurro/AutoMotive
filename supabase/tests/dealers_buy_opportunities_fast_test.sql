-- «Qué comprar» rewritten for speed (migration 20270125120000_dealer_buy_opportunities_fast.sql):
-- an approved dealer in CABA with no stock gets the same rows as before; the supply count
-- of the 30 shown models, the tie at the 30th place decided by supply, and dealer_json_int()
-- reading exactly as dealer_json_number() does. Needs 20261231120000_dealer_phase3.sql.
-- Run on a cloned database. One transaction, rolled back.
begin;
create extension if not exists pgtap with schema extensions;
select no_plan();

update public.app_config set value = '{"enabled": true, "demand_min_count": 3}' where key = 'dealer_program';

-- ---------------------------------------------------------------- dealer_json_int
select is(public.dealer_json_int(v), e, 'dealer_json_int(' || v::text || ')')
  from (values ('2015'::jsonb, 2015), ('-4', -4), ('1.0', 1), ('1.5', null), ('"2015"', 2015),
               ('" 2015 "', 2015), ('"1.0"', 1), ('"x"', null), ('"20 15"', null), ('null', null),
               ('true', null), ('[2015]', null), ('{"a": 1}', null), ('3000000000', null),
               ('"9999999999999999"', null)) t(v, e);
select is(public.dealer_json_int(null), null, 'dealer_json_int(sql null): null');
select is((select count(*)::integer from (values ('1'::jsonb), ('1.25'), ('"7"'), ('"7.5"'), ('-0'), ('"abc"'), ('2147483646'),
                                                 ('2147483647'), ('"-12"'), ('[]')) t(v)
            where public.dealer_json_int(v) is distinct from
                  (select case when n is not null and n = trunc(n) and abs(n) < 2147483647 then n::integer end
                     from (select public.dealer_json_number(v) as n) x)),
          0, 'dealer_json_int agrees with dealer_json_number on every value');

-- ---------------------------------------------------------------- the dealer, no stock
insert into auth.users (instance_id, id, aud, role, email, created_at, updated_at)
select '00000000-0000-0000-0000-000000000000', ('d5000000-0000-0000-0000-' || lpad(g::text, 12, '0'))::uuid,
       'authenticated', 'authenticated', 'u' || g || '@buyfast.test', now(), now()
  from generate_series(0, 160) g;

insert into public.dealers (name, locality_label, lat, lon, approved_at)
values ('Demo CABA', 'CABA', -34.6037, -58.3816, now());
insert into public.dealer_members (dealer_id, user_id, role)
select d.id, 'd5000000-0000-0000-0000-000000000000', 'owner' from public.dealers d where d.name = 'Demo CABA';

-- 29 models with 5 people each (Top01..Top29, no listings), then two with 3 people:
-- «Tieb» has 2 listings that count, «Tiea» 3. Both tie on searches and people at
-- the 30th place: the one with less supply is shown.
insert into public.search_profiles (user_id, name, filters, enabled, origin_lat, origin_lon, radius_km)
select ('d5000000-0000-0000-0000-' || lpad((1 + (m - 1) * 5 + p)::text, 12, '0'))::uuid, 'top',
       jsonb_build_object('make', 'Marca', 'model', 'Top' || lpad(m::text, 2, '0')), true, -34.60, -58.40, 50
  from generate_series(1, 29) m, generate_series(0, 4) p;
insert into public.search_profiles (user_id, name, filters, enabled, origin_lat, origin_lon, radius_km)
select ('d5000000-0000-0000-0000-' || lpad((150 + p)::text, 12, '0'))::uuid, 'tie',
       jsonb_build_object('make', 'Marca', 'model', 'Tiea'), true, -34.60, -58.40, 50
  from generate_series(0, 2) p;
insert into public.search_profiles (user_id, name, filters, enabled, origin_lat, origin_lon, radius_km)
select ('d5000000-0000-0000-0000-' || lpad((155 + p)::text, 12, '0'))::uuid, 'tie',
       jsonb_build_object('make', 'Marca', 'model', 'Tieb', 'year_min', 2015, 'year_max', '2020'), true, -34.60, -58.40, 50
  from generate_series(0, 2) p;

insert into public.listings (id, source, external_id, url, title, make, model, year, lat, lon, status, last_seen_at, attributes)
overriding system value
values
  -- Tieb: these two count (one in CABA, one in Córdoba).
  (9950001, 'mercadolibre', 'bf-1', 'https://x.test/1', 't', 'Marca', 'Tieb', 2018, -34.61, -58.39, 'active', now(), '{}'),
  (9950002, 'mercadolibre', 'bf-2', 'https://x.test/2', 't', 'marca', 'TIEB', 2019, -31.42, -64.18, 'active', now(), '{}'),
  -- Tieb: none of these count.
  (9950003, 'mercadolibre', 'bf-3', 'https://x.test/3', 't', 'Marca', 'Tieb', 2010, -34.61, -58.39, 'active', now(), '{}'),
  (9950004, 'mercadolibre', 'bf-4', 'https://x.test/4', 't', 'Otra', 'Tieb', 2018, -34.61, -58.39, 'active', now(), '{}'),
  (9950005, 'mercadolibre', 'bf-5', 'https://x.test/5', 't', 'Marca', 'Tieb', 2018, -34.61, -58.39, 'gone', now(), '{}'),
  (9950006, 'directo', 'bf-6', 'https://x.test/6', 't', 'Marca', 'Tieb', 2018, -34.61, -58.39, 'active', now(), '{}'),
  (9950007, 'mercadolibre', 'bf-7', 'https://x.test/7', 't', 'Marca', 'Tieb', 2018, -34.61, -58.39, 'active', now() - interval '40 days', '{}'),
  (9950008, 'mercadolibre', 'bf-8', 'https://x.test/8', 't', 'Marca', 'Tieb', 2018, -34.61, -58.39, 'active', now(), '{"_not_vehicle": true}'),
  -- Tiea: three, one with no place.
  (9950011, 'mercadolibre', 'bf-11', 'https://x.test/11', 't', 'Marca', 'Tiea', 2012, -34.61, -58.39, 'active', now(), '{}'),
  (9950012, 'mercadolibre', 'bf-12', 'https://x.test/12', 't', 'Marca', 'Tiea', 2013, null, null, 'active', now(), '{}'),
  (9950013, 'mercadolibre', 'bf-13', 'https://x.test/13', 't', 'Marca', 'Tiea', 2014, -34.70, -58.50, 'active', now(), '{}');

-- ---------------------------------------------------------------- «Qué comprar»
set local role authenticated;
set local request.jwt.claims = '{"sub": "d5000000-0000-0000-0000-000000000000", "role": "authenticated"}';

select is((select count(*)::integer from public.dealer_buy_opportunities()), 30, 'a dealer with no stock: 30 rows');
select is((select array_agg(model) from public.dealer_buy_opportunities()),
          (select array_agg('Top' || lpad(m::text, 2, '0') order by m) from generate_series(1, 29) m) || array['Tieb'],
          '... the 29 most searched, then the tie at the 30th won by the one with less supply');
select is((select row(supply_total, supply_near, year_from, year_to)::text from public.dealer_buy_opportunities() where model = 'Tieb'),
          row(2, 1, 2015, 2020)::text,
          '... supply: same model (any case), make and years, active, seen in 30 days, not directo, a vehicle; near = within 50 km');
select is((select count(*)::integer from public.dealer_buy_opportunities() where model like 'Top%' and supply_total = 0 and supply_near = 0),
          29, '... a model with no listings: 0 and 0, never null');
reset role;

-- With Tieb in stock, Tiea takes the 30th place and its supply is counted.
insert into public.dealer_stock_items (dealer_id, origin, make, model, year, price, currency, status, confirmed_at)
select d.id, 'manual', 'Marca', 'Tieb', 2018, 10000, 'USD', 'available', now() from public.dealers d where d.name = 'Demo CABA';
set local role authenticated;
set local request.jwt.claims = '{"sub": "d5000000-0000-0000-0000-000000000000", "role": "authenticated"}';
select is((select row(supply_total, supply_near)::text from public.dealer_buy_opportunities() where model = 'Tiea'),
          row(3, 2)::text, 'Tieb in stock: Tiea shows, 3 listings, 2 near (one has no place)');
select is((select count(*)::integer from public.dealer_buy_opportunities() where model = 'Tieb'), 0, '... and Tieb does not');
reset role;

-- ---------------------------------------------------------------- the index
select is((select indexdef from pg_indexes where schemaname = 'public' and indexname = 'listings_active_model_supply_idx'),
          'CREATE INDEX listings_active_model_supply_idx ON public.listings USING btree (lower(model), year) INCLUDE (make, last_seen_at, source, lat, lon) WHERE ((status = ''active''::listing_status) AND (NOT (attributes ? ''_not_vehicle''::text)))',
          'listings_active_model_supply_idx: lower(model), year; partial on active vehicles');

select * from finish();
rollback;
