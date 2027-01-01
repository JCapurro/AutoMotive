-- TPA-13: plan_limits.<plan>.compare_saved, 2 to 4 saved cars side by side
-- (migration 20270221120000_compare_saved).
begin;
select plan(7);

select is((select jsonb_build_array(value #> '{pass,compare_saved}', value #> '{pro,compare_saved}') from public.app_config where key = 'plan_limits'),
          '[true, true]'::jsonb, 'Particular and Pro have the comparison');
select ok((select not (value->'free') ? 'compare_saved' from public.app_config where key = 'plan_limits'), 'the trial doesn''t have the key');

-- The re-run repeats the migration's statements over a value edited from /admin/config.
update public.app_config set value = jsonb_set(value #- '{pass,compare_saved}', '{pro,compare_saved}', 'false') where key = 'plan_limits';
update public.app_config
   set value = jsonb_set(value, '{pass,compare_saved}', 'true'::jsonb, true)
 where key = 'plan_limits' and jsonb_typeof(value -> 'pass') = 'object' and not (value -> 'pass') ? 'compare_saved';
update public.app_config
   set value = jsonb_set(value, '{pro,compare_saved}', 'true'::jsonb, true)
 where key = 'plan_limits' and jsonb_typeof(value -> 'pro') = 'object' and not (value -> 'pro') ? 'compare_saved';
select is((select jsonb_build_array(value #> '{pass,compare_saved}', value #> '{pro,compare_saved}') from public.app_config where key = 'plan_limits'),
          '[true, false]'::jsonb, 'what an admin set stays');

-- What the web asks.
update public.app_config set value = jsonb_set(value, '{pro,compare_saved}', 'true') where key = 'plan_limits';
create function pg_temp.u(n int) returns uuid language sql immutable as $$ select ('00000000-0000-4000-8000-0000000013' || lpad(n::text, 2, '0'))::uuid $$;
insert into auth.users (instance_id, id, aud, role, email, created_at, updated_at)
select '00000000-0000-0000-0000-000000000000', pg_temp.u(n), 'authenticated', 'authenticated', 'compare' || n || '@example.com', now(), now()
  from generate_series(1, 4) n;
update public.profiles set plan = 'pass', plan_expires_at = now() + interval '30 days' where id = pg_temp.u(2);
update public.profiles set plan = 'pro', plan_expires_at = now() + interval '30 days' where id = pg_temp.u(3);
update public.profiles set plan = 'pass', plan_expires_at = now() - interval '1 day' where id = pg_temp.u(4);
create function pg_temp.can(n int) returns boolean language plpgsql as $$
begin
  perform set_config('request.jwt.claim.sub', pg_temp.u(n)::text, true);
  perform set_config('request.jwt.claims', json_build_object('sub', pg_temp.u(n), 'role', 'authenticated')::text, true);
  return public.my_plan_feature('compare_saved');
end $$;
select is(pg_temp.can(1), false, 'my_plan_feature: not in the trial');
select is(pg_temp.can(2), true, 'my_plan_feature: Particular has it');
select is(pg_temp.can(3), true, 'my_plan_feature: Pro has it');
select is(pg_temp.can(4), false, 'my_plan_feature: an expired Particular is back to the trial');

select * from finish();
rollback;
