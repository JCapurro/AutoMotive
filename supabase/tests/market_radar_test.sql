-- TPA-10 (20270219120000_market_radar): the demand aggregate, who may read the
-- market report and what it answers. Only aggregates, never a count of one or two people.
-- Run with: supabase test db
begin;
create extension if not exists pgtap with schema extensions;
set local search_path = public, extensions;
select no_plan();

-- ---------------------------------------------------------------- the config it ships with
select is((select value -> 'pro' -> 'market_radar' from public.app_config where key = 'plan_limits'), 'false'::jsonb,
          'plan_limits: market_radar is born off in Pro');
select ok(not (select value -> 'pass' ? 'market_radar' or value -> 'free' ? 'market_radar' from public.app_config where key = 'plan_limits'),
          'plan_limits: and only Pro has the key');
select is((select jsonb_build_array(value -> 'min_demand_n', value -> 'demand_days', value -> 'min_n') from public.app_config where key = 'market_stats'),
          '[3, 90, {"price": 8, "days": 5}]'::jsonb, 'market_stats: 3 people, 90 days, the minimums untouched');

-- ---------------------------------------------------------------- who can call and read what
select ok(not has_function_privilege('anon', 'public.market_radar(text,text,text)', 'execute')
          and not has_function_privilege('anon', 'public.market_radar_models(text)', 'execute'), 'market_radar: not for anon');
select ok(has_function_privilege('authenticated', 'public.market_radar(text,text,text)', 'execute')
          and has_function_privilege('authenticated', 'public.market_radar_models(text)', 'execute'), 'market_radar: signed-in users, the plan decides');
select ok(not has_function_privilege('authenticated', 'public.refresh_market_demand(date)', 'execute')
          and has_function_privilege('service_role', 'public.refresh_market_demand(date)', 'execute'), 'refresh_market_demand: the worker only');
select ok(not has_table_privilege('anon', 'public.market_demand', 'select'), 'market_demand: not for anon');

-- ---------------------------------------------------------------- the zone map, as normalization/zone.py
select is((select jsonb_agg(public.market_zone_of(value, p, d) order by n)
             from public.app_config, (values (1, '02', 'Comuna 1'), (2, '06', 'San Isidro'), (3, '06', 'LANÚS'), (4, '06', 'La Plata'),
                                             (5, '82', 'Rosario'), (6, '99', 'Nada'), (7, null, null)) v(n, p, d)
            where key = 'market_zones'),
          '["amba", "amba", "amba", "buenos_aires_resto", "litoral", null, null]'::jsonb,
          'market_zone_of: the first rule that matches');

-- ---------------------------------------------------------------- fixtures: a market and the people who look
delete from public.market_stats;
delete from public.market_demand;
create temp table wk as
  select date_trunc('week', now() at time zone 'America/Argentina/Buenos_Aires')::date - 7 as last;
grant select on wk to authenticated;

insert into public.market_stats (week_start, group_kind, make, model, year_from, zone, active_count, new_count, gone_count,
                                 price_n, median_price_usd, p25_price_usd, p75_price_usd, days_n, median_days_to_gone)
select last - 7 * k, 'model', make, model, yf, zone, a, n, g, pn, med, p25, p75, dn, d
  from wk, (values
    -- the last week: AMBA has prices for one band, too few for the other
    (0, 'volkswagen', 'golf', 2016, 'todas', 40, 6, 3, 38, 15500, 14000, 17000, 3, null),
    (0, 'volkswagen', 'golf', 2016, 'amba',  20, 4, 2, 19, 15000, 13500, 16500, 2, null),
    (0, 'volkswagen', 'golf', 2010, 'todas', 9, 1, 0, 9, 8000, 7000, 9000, 0, null),
    (0, 'volkswagen', 'golf', 2010, 'amba',  5, 0, 0, 5, 7900, 7000, 9000, 0, null),
    (0, 'volkswagen', 'golf', 1998, 'todas', 0, 0, 1, 0, null, null, null, 1, null),
    -- two weeks ago: enough listings ended to say how long they stay
    (2, 'volkswagen', 'golf', 2016, 'todas', 42, 8, 9, 40, 15600, 14000, 17000, 9, 31),
    (2, 'volkswagen', 'golf', 2016, 'amba',  21, 5, 6, 20, 15100, 13500, 16500, 6, 28),
    -- out of the 8 weeks
    (9, 'volkswagen', 'golf', 2016, 'todas', 99, 9, 9, 40, 15600, 14000, 17000, 9, 31),
    -- few listings, and nobody looks
    (0, 'fiat', 'coupe', 1998, 'todas', 2, 0, 0, 2, null, null, null, 0, null),
    -- few listings, but people look
    (0, 'honda', 's2000', 2000, 'todas', 1, 0, 0, 1, null, null, null, 0, null)
  ) v(k, make, model, yf, zone, a, n, g, pn, med, p25, p75, dn, d);

insert into auth.users (instance_id, id, aud, role, email, created_at, updated_at)
select '00000000-0000-0000-0000-000000000000', ('ed000000-0000-4000-8000-0000000000' || lpad(n::text, 2, '0'))::uuid,
       'authenticated', 'authenticated', 'radar' || n || '@example.test', now(), now()
  from generate_series(1, 12) n;
create function pg_temp.u(n int) returns uuid language sql immutable as
  $$ select ('ed000000-0000-4000-8000-0000000000' || lpad(n::text, 2, '0'))::uuid $$;
update public.profiles set plan = 'pro', plan_expires_at = now() + interval '30 days' where id = pg_temp.u(10);
update public.profiles set plan = 'pass', plan_expires_at = now() + interval '30 days' where id = pg_temp.u(11);
update public.profiles set role = 'admin' where id = pg_temp.u(12);

-- Known places of two regions.
insert into public.listings (id, source, external_id, url, title, make, model, year, lat, lon) overriding system value values
  (980401, 'mercadolibre', 'tpa-1', 'https://example.test/tpa-1', 'VW Golf', 'Volkswagen', 'Golf', 2016, -34.4708, -58.5286),
  (980402, 'mercadolibre', 'tpa-2', 'https://example.test/tpa-2', 'VW Golf', 'Volkswagen', 'Golf', 2016, -32.9442, -60.6505);
insert into public.listing_zones (listing_id, province_id, department, precision, lat, lon) values
  (980401, '06', 'San Isidro', 'locality', -34.4708, -58.5286),
  (980402, '82', 'Rosario', 'locality', -32.9442, -60.6505);

set local session_replication_role = replica;  -- the plan's limits are not what is tested here
insert into public.search_profiles (user_id, name, filters, origin_lat, origin_lon, radius_km, enabled, created_at)
select pg_temp.u(n), 'S' || n, f::jsonb, lat, lon, r, en, now() - make_interval(days => d)
  from (values
    -- Golf: two people around San Isidro, one of them twice, one in the whole country, one in Rosario
    (1, '{"make": "Volkswagen", "model": "Golf"}', -34.47, -58.52, 30, true, 200),
    (1, '{"make": "Volkswagen", "model": "Golf"}', -34.47, -58.52, 30, false, 5),
    (2, '{"make": "Volkswagen", "model": " golf "}', -34.47, -58.52, 30, false, 80),
    (3, '{"make": "Volkswagen", "model": "Golf"}', null, null, null, false, 10),
    (4, '{"make": "Volkswagen", "model": "Golf"}', -32.94, -60.65, 30, false, 10),
    -- these don't count: paused and old, a Pro account, an admin, another make
    (5, '{"make": "Volkswagen", "model": "Golf"}', -34.47, -58.52, 30, false, 120),
    (10, '{"make": "Volkswagen", "model": "Golf"}', -34.47, -58.52, 30, true, 1),
    (12, '{"make": "Volkswagen", "model": "Golf"}', -34.47, -58.52, 30, true, 1),
    (6, '{"make": "Otra", "model": "Golf"}', -34.47, -58.52, 30, true, 1),
    -- S2000: three people, one of them in Rosario with San Isidro added
    (7, '{"make": "Honda", "model": "S2000"}', -34.47, -58.52, 30, true, 1),
    (8, '{"make": "Honda", "model": "S2000"}', -34.47, -58.52, 30, true, 1),
    (9, '{"make": "Honda", "model": "S2000", "extra_locations": [{"lat": -34.47, "lon": -58.52, "radius_km": 20}, {"lat": "x"}]}', -32.94, -60.65, 30, true, 1),
    -- Fiat Coupé: only two
    (7, '{"make": "Fiat", "model": "Coupe"}', null, null, null, true, 1),
    (8, '{"make": "Fiat", "model": "Coupe"}', null, null, null, true, 1)
  ) v(n, f, lat, lon, r, en, d);
set local session_replication_role = origin;

-- ---------------------------------------------------------------- the aggregate
select throws_ok($$select public.refresh_market_demand('2026-12-23')$$, '22023', 'week_start_must_be_monday', 'refresh: a week starts on Monday');
select is(public.refresh_market_demand(), 4, 'refresh: a row per model and zone with three people');
select is((select jsonb_agg(jsonb_build_array(model, zone, people, searches) order by model, zone) from public.market_demand),
          '[["golf", "amba", 3, 4], ["golf", "todas", 4, 5], ["s2000", "amba", 3, 3], ["s2000", "todas", 3, 3]]'::jsonb,
          'refresh: people once each, the zone by the search''s places or the whole country, no Pro account, admin or old search');
select is((select distinct week_start from public.market_demand), (select last from wk), 'refresh: the last closed week');
select is(public.refresh_market_demand((select last from wk)), 4, 'refresh: repeating a week replaces it');
select is((select count(*)::int from public.market_demand), 4, 'refresh: ... without duplicates');
insert into public.market_demand (week_start, make, model, zone, people, searches)
select last - 7 * k, 'honda', 'fit', 'todas', 3, 3 from wk, unnest(array[26, 27]) k;
select is(public.refresh_market_demand(), 4, 'refresh: ... and drops what market_stats no longer keeps');
select is((select jsonb_agg((last - week_start) / 7) from public.market_demand, wk where model = 'fit'), '[26]'::jsonb, 'refresh: 26 weeks stay');
select throws_ok($$insert into public.market_demand (week_start, make, model, zone, people, searches) values ('2026-12-21', 'a', 'b', 'todas', 2, 2)$$,
                 '23514', null, 'market_demand: never a count of one or two people');

-- ---------------------------------------------------------------- the plan decides
create function pg_temp.act_as(n int) returns void language plpgsql as $$
begin
  perform set_config('request.jwt.claim.sub', pg_temp.u(n)::text, true);
  perform set_config('request.jwt.claims', json_build_object('sub', pg_temp.u(n), 'role', 'authenticated')::text, true);
end $$;

select pg_temp.act_as(10); set local role authenticated;
select throws_ok($$select public.market_radar('Volkswagen', 'Golf', 'amba')$$, '42501', 'plan_feature_unavailable', 'Pro with the key off: refused');
select throws_ok($$select public.market_radar_models()$$, '42501', 'plan_feature_unavailable', '... the list too');
select is((select count(*)::int from public.market_demand), 0, 'a user reads no market_demand');
reset role;
update public.app_config set value = jsonb_set(value, '{pro,market_radar}', 'true') where key = 'plan_limits';
select pg_temp.act_as(11); set local role authenticated;
select throws_ok($$select public.market_radar('Volkswagen', 'Golf', 'amba')$$, '42501', 'plan_feature_unavailable', 'Particular: refused');
reset role;
select pg_temp.act_as(1); set local role authenticated;
select throws_ok($$select public.market_radar_models('amba')$$, '42501', 'plan_feature_unavailable', 'the trial: refused');
reset role;

-- ---------------------------------------------------------------- what Pro reads
select pg_temp.act_as(10); set local role authenticated;
create temp table r as select public.market_radar('Volkswagen', ' GOLF ', 'amba') as j;
select is((select j - 'weeks' - 'bands' - 'people_as_of' from r),
          jsonb_build_object('make', 'Volkswagen', 'model', 'Golf', 'zone', 'amba', 'week_start', (select last from wk),
                             'min_n', '{"price": 8, "days": 5, "people": 3}'::jsonb, 'people', 3, 'people_days', 90),
          'the report: the catalog''s spelling, the week, the minimums and the people looking');
select is((select j -> 'weeks' from r),
          (select jsonb_build_array(jsonb_build_object('week_start', last - 14, 'active', 21, 'new', 5, 'gone', 6),
                                    jsonb_build_object('week_start', last, 'active', 25, 'new', 4, 'gone', 2)) from wk),
          'the weeks: every band summed, a week without stats left out, 8 weeks at most');
select is((select j -> 'bands' from r),
          jsonb_build_array(
            jsonb_build_object('year_from', 2016, 'year_to', 2017, 'active', 20, 'price_n', 19, 'median', 15000, 'p25', 13500, 'p75', 16500,
                               'country_median', 15500, 'days', jsonb_build_object('median', 28, 'n', 6, 'week_start', (select last - 14 from wk))),
            jsonb_build_object('year_from', 2010, 'year_to', 2011, 'active', 5, 'price_n', 5, 'median', null, 'p25', null, 'p75', null,
                               'country_median', null, 'days', null)),
          'the bands: newest first, no price under the minimum, the days of the last week with enough of them');
select is((select b ->> 'country_median' from jsonb_array_elements(public.market_radar('Volkswagen', 'Golf', 'todas') -> 'bands') b limit 1), null,
          'in the whole country there is nothing to compare against');
select is(public.market_radar('Volkswagen', 'Golf', 'marte') ->> 'zone', 'todas', 'an unknown zone is the whole country');
select is(public.market_radar('Volkswagen', 'Golf', 'cordoba') -> 'people', 'null'::jsonb, 'fewer than three people: no number');
select is(public.market_radar('Fiat', 'Coupe') -> 'people', 'null'::jsonb, '... in the country too');
select is(public.market_radar('Nada', 'Nadie'), null, 'a model without stats: nothing');

select is(public.market_radar_models('amba') -> 'zones' -> 0, '{"id": "amba", "label": "AMBA"}'::jsonb, 'the zones: in the map''s order');
select is(jsonb_array_length(public.market_radar_models() -> 'zones'), 8, '... the eight of them');
select is(public.market_radar_models('amba') -> 'models',
          '[{"make": "Honda", "model": "S2000", "active": 0, "people": 3},
            {"make": "Volkswagen", "model": "Golf", "active": 25, "people": 3}]'::jsonb,
          'the models: enough listings or enough people, with the zone''s counts');
select is(public.market_radar_models('litoral') -> 'models' -> 1 -> 'people', 'null'::jsonb, 'the list never says one or two people either');
reset role;

-- The minimums may go up in /admin/config; under three they stay three.
update public.app_config set value = value || '{"min_demand_n": 1}' where key = 'market_stats';
select is(public.refresh_market_demand(), 4, 'min_demand_n under three counts as three');
update public.app_config set value = value || '{"min_demand_n": 4}' where key = 'market_stats';
select pg_temp.act_as(10); set local role authenticated;
select is(public.market_radar('Volkswagen', 'Golf', 'amba') -> 'people', 'null'::jsonb, 'a higher minimum applies to what was already stored');
select is((public.market_radar('Volkswagen', 'Golf') ->> 'people')::int, 4, '... and what reaches it stays');
reset role;

select * from finish();
rollback;
