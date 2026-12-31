-- plan_limits: no zone cap in any plan and the total cost in the three
-- (migration 20270216120000_plans_zones_total_cost). The re-run below repeats
-- the migration's statements over values edited from /admin/config.
begin;
select no_plan();

select is((select coalesce(jsonb_agg(tier), '[]') from public.app_config c, unnest(array['free', 'pass', 'pro']) as tier
            where c.key = 'plan_limits' and jsonb_typeof(c.value #> array[tier, 'max_locations']) = 'number'),
          '[]'::jsonb, 'no plan has a cap on the zones of a search');
select is((select value->'free' ? 'max_locations' from public.app_config where key = 'plan_limits'), true,
          'the trial says it with null, so a web with the old default reads no cap');
select is((select jsonb_build_array(value #> '{free,total_cost}', value #> '{pass,total_cost}', value #> '{pro,total_cost}')
             from public.app_config where key = 'plan_limits'), '[true, true, true]'::jsonb, 'the three plans have the total cost');

update public.app_config set value = jsonb_set(jsonb_set(value, '{free,max_locations}', '5'), '{pro,total_cost}', 'false')
 where key = 'plan_limits';

update public.app_config
   set value = jsonb_set(value, '{free,max_locations}', 'null'::jsonb)
 where key = 'plan_limits' and value #> '{free,max_locations}' = '3'::jsonb;
update public.app_config
   set value = jsonb_set(value, '{pro,total_cost}', 'true'::jsonb)
 where key = 'plan_limits' and jsonb_typeof(value->'pro') = 'object' and not (value->'pro' ? 'total_cost');

select is((select jsonb_build_array(value #> '{free,max_locations}', value #> '{pro,total_cost}')
             from public.app_config where key = 'plan_limits'), '[5, false]'::jsonb, 'what an admin set stays');

select * from finish();
rollback;
