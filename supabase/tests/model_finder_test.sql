-- Asistente /elegir (20270206120000_model_finder, 20270206120100_model_traits_data):
-- the switch, the traits, the market read and the anonymous events.
begin;
create extension if not exists pgtap with schema extensions;
set local search_path = public, extensions;
select no_plan();

-- 1. The switch ships off.
select is(
  (select value from public.app_config where key = 'model_finder'),
  '{"enabled": false, "min_supply": 5, "events_per_minute": 300}'::jsonb,
  'model_finder: the migration seeds the page off'
);

-- 2. Who can call and read what.
select ok(not has_function_privilege('anon', 'public.model_finder_market(text)', 'execute'), 'model_finder_market: not for anon');
select ok(not has_function_privilege('authenticated', 'public.model_finder_market(text)', 'execute'), 'model_finder_market: not for signed-in users');
select ok(has_function_privilege('service_role', 'public.model_finder_market(text)', 'execute'), 'model_finder_market: for the service role');
select ok(has_function_privilege('anon', 'public.log_model_finder_event(text,jsonb)', 'execute'), 'log_model_finder_event: for anon');
select ok(not has_table_privilege('anon', 'public.model_traits', 'select'), 'model_traits: not for anon');

-- 3. The traits are loaded, not yet reviewed.
select ok((select count(*) from public.model_traits) >= 170, 'model_traits: the AI rows are there');
select is((select count(*) from public.model_traits where reviewed_at is not null), 0::bigint, 'model_traits: nobody reviewed them yet');

-- 4. model_finder_market: the latest week of each band, in the zone and in 'todas', within 3 weeks.
delete from public.market_stats;
insert into public.market_stats (week_start, group_kind, make, model, year_from, zone, active_count, median_price_usd, median_days_to_gone) values
  ('2026-11-30', 'model', 'fiat', 'cronos', 2022, 'todas', 100, 14000, 20),
  ('2026-11-23', 'model', 'fiat', 'cronos', 2022, 'todas', 90, 14500, null),
  ('2026-11-30', 'model', 'fiat', 'cronos', 2022, 'cordoba', 12, 13800, null),
  ('2026-11-30', 'model', 'fiat', 'cronos', 2022, 'amba', 50, 14200, null),
  ('2026-10-05', 'model', 'fiat', 'cronos', 2018, 'todas', 80, 9000, null);

select is(jsonb_array_length(public.model_finder_market('cordoba')), 1, 'model_finder_market: one model');
select is(
  public.model_finder_market('cordoba') -> 0 -> 'bands',
  '[{"year_from": 2022, "zone": "cordoba", "active": 12, "median_usd": 13800, "days": null},
    {"year_from": 2022, "zone": "todas", "active": 100, "median_usd": 14000, "days": 20}]'::jsonb,
  'model_finder_market: the zone and the country, the latest week, nothing older than 3 weeks'
);
select is(public.model_finder_market('cordoba') -> 0 ->> 'model', 'Cronos', 'model_finder_market: the catalog''s spelling');
select is((public.model_finder_market('cordoba') -> 0 ->> 'seats')::int, 5, 'model_finder_market: with its traits');

-- 5. Events: nothing while off, a closed list of names once on.
select lives_ok($$select public.log_model_finder_event('model_finder_started', '{}')$$, 'log_model_finder_event: off, says nothing');
select is((select count(*) from public.events where name like 'model_finder_%'), 0::bigint, 'log_model_finder_event: off, writes nothing');
update public.app_config set value = value || '{"enabled": true}' where key = 'model_finder';
select lives_ok($$select public.log_model_finder_event('model_finder_answered', '{"step": "budget"}')$$, 'log_model_finder_event: on, logs');
select is((select count(*) from public.events where name = 'model_finder_answered'), 1::bigint, 'log_model_finder_event: one row');
select throws_ok($$select public.log_model_finder_event('model_finder_whatever', '{}')$$, '22023', null, 'log_model_finder_event: unknown names refused');
select throws_ok($$select public.log_model_finder_event('model_finder_started', '[]')$$, '22023', null, 'log_model_finder_event: props must be an object');

select * from finish();
rollback;
