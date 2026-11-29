-- Dólar de hoy (migration 20270117120100_fx_restate.sql). Run with: supabase test db
-- app_config.fx_restate exists, off, with Juan's defaults; fx_restate_state is one server-only row.
begin;
create extension if not exists pgtap with schema extensions;
select no_plan();

select is((select value from public.app_config where key = 'fx_restate'),
          '{"enabled": false, "refresh_minutes": 60, "min_change_pct": 0.5, "min_hours": 20, "urgent_change_pct": 2, "window_days": 45}'::jsonb,
          'fx_restate: off, hourly, 0.5 % after 20 h or 2 % at once, 45 days');
select is((select jsonb_typeof(value -> 'enabled') from public.app_config where key = 'fx_restate'), 'boolean',
          'fx_restate.enabled is a real boolean');
select ok((select relrowsecurity from pg_class where oid = 'public.fx_restate_state'::regclass),
          'fx_restate_state: row level security on');
select throws_ok($$insert into public.fx_restate_state (id, rate) values (2, 1700)$$, '23514',
                 null, 'fx_restate_state keeps a single row');

select * from finish();
rollback;
