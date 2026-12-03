-- «Qué comprar» never shows the «desde» above the «hasta» (migration
-- 20270128120000_dealer_buy_opportunities_year_range.sql). On 2026-12-02 production showed
-- «Volkswagen Golf 2015 a 2014»: the medians of year_min and year_max are taken apart, so
-- searches whose ranges don't overlap cross them. Run on a cloned database. One
-- transaction, rolled back.
begin;
create extension if not exists pgtap with schema extensions;
select no_plan();

update public.app_config set value = '{"enabled": true, "demand_min_count": 3}' where key = 'dealer_program';

insert into auth.users (instance_id, id, aud, role, email, created_at, updated_at)
select '00000000-0000-0000-0000-000000000000', ('d6000000-0000-0000-0000-' || lpad(g::text, 12, '0'))::uuid,
       'authenticated', 'authenticated', 'u' || g || '@buyyears.test', now(), now()
  from generate_series(0, 12) g;

insert into public.dealers (name, locality_label, lat, lon, approved_at)
values ('Demo años', 'CABA', -34.6037, -58.3816, now());
insert into public.dealer_members (dealer_id, user_id, role)
select d.id, 'd6000000-0000-0000-0000-000000000000', 'owner' from public.dealers d where d.name = 'Demo años';

-- «Cruce»: three people look from 2015 or 2016 on, three up to 2013 or 2014. The
-- median «desde» (2015) is above the median «hasta» (2014).
insert into public.search_profiles (user_id, name, filters, enabled, origin_lat, origin_lon, radius_km)
select ('d6000000-0000-0000-0000-' || lpad(u::text, 12, '0'))::uuid, 'cruce', f, true, -34.60, -58.40, 50
  from (values (1, '{"make": "Marca", "model": "Cruce", "year_min": 2015}'::jsonb),
               (2, '{"make": "Marca", "model": "Cruce", "year_min": 2015}'),
               (3, '{"make": "Marca", "model": "Cruce", "year_min": "2016"}'),
               (4, '{"make": "Marca", "model": "Cruce", "year_max": 2013}'),
               (5, '{"make": "Marca", "model": "Cruce", "year_max": 2014}'),
               (6, '{"make": "Marca", "model": "Cruce", "years": [2010, 2014]}')) t(u, f);
-- «Reves»: three people typed the range backwards (2020 to 2018).
insert into public.search_profiles (user_id, name, filters, enabled, origin_lat, origin_lon, radius_km)
select ('d6000000-0000-0000-0000-' || lpad((7 + p)::text, 12, '0'))::uuid, 'reves',
       '{"make": "Marca", "model": "Reves", "year_min": 2020, "year_max": 2018}', true, -34.60, -58.40, 50
  from generate_series(0, 2) p;
-- «Justo»: all three want a 2016, and get one year.
insert into public.search_profiles (user_id, name, filters, enabled, origin_lat, origin_lon, radius_km)
select ('d6000000-0000-0000-0000-' || lpad((10 + p)::text, 12, '0'))::uuid, 'justo',
       '{"make": "Marca", "model": "Justo", "year_min": 2016, "year_max": 2016}', true, -34.60, -58.40, 50
  from generate_series(0, 2) p;

insert into public.listings (id, source, external_id, url, title, make, model, year, lat, lon, status, last_seen_at, attributes)
overriding system value
values
  (9960001, 'mercadolibre', 'by-1', 'https://x.test/y1', 't', 'Marca', 'Cruce', 2014, -34.61, -58.39, 'active', now(), '{}'),
  (9960002, 'mercadolibre', 'by-2', 'https://x.test/y2', 't', 'Marca', 'Cruce', 2015, -31.42, -64.18, 'active', now(), '{}'),
  (9960003, 'mercadolibre', 'by-3', 'https://x.test/y3', 't', 'Marca', 'Cruce', 2012, -34.61, -58.39, 'active', now(), '{}'),
  (9960004, 'mercadolibre', 'by-4', 'https://x.test/y4', 't', 'Marca', 'Reves', 2019, -34.61, -58.39, 'active', now(), '{}');

set local role authenticated;
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-000000000000", "role": "authenticated"}';

select is((select row(year_from, year_to)::text from public.dealer_buy_opportunities() where model = 'Cruce'),
          row(2014, 2015)::text,
          'medians that cross («desde» 2015, «hasta» 2014): the range between them, 2014 to 2015');
select is((select row(supply_total, supply_near)::text from public.dealer_buy_opportunities() where model = 'Cruce'),
          row(2, 1)::text, '... and the supply counts that range (2014 and 2015), not an empty one');
select is((select row(year_from, year_to, supply_total)::text from public.dealer_buy_opportunities() where model = 'Reves'),
          row(2018, 2020, 1)::text, 'a range typed backwards counts as 2018 to 2020');
select is((select row(year_from, year_to)::text from public.dealer_buy_opportunities() where model = 'Justo'),
          row(2016, 2016)::text, 'one year: «desde» and «hasta» are the same (the page shows «2016»)');
select is((select count(*)::integer from public.dealer_buy_opportunities() where year_from > year_to),
          0, 'no row has the «desde» above the «hasta»');
reset role;

select * from finish();
rollback;
