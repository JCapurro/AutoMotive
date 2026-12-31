-- The paid plans' immediate alerts have no daily cap (migration
-- 20270217120000_paid_alerts_uncapped): null in plan_limits, the largest
-- integer for the worker. Anything else reads as before.
begin;
select no_plan();

select is((select jsonb_build_array(value #> '{pass,immediate_alerts_per_day}', value #> '{pro,immediate_alerts_per_day}')
             from public.app_config where key = 'plan_limits'), '[null, null]'::jsonb, 'Particular and Pro say it with null');
select is((select jsonb_build_array(value->'pass' ? 'immediate_alerts_per_day', value->'pro' ? 'immediate_alerts_per_day',
                                    jsonb_typeof(value #> '{free,immediate_alerts_per_day}'))
             from public.app_config where key = 'plan_limits'), '[true, true, "number"]'::jsonb,
          'the key is there (without it a plan has no immediate alerts), and the trial keeps its number');

select is(public.plan_alert_cap('{"limits": {"immediate_alerts_per_day": null}}'), 2147483647, 'null = no cap');
select is(public.plan_alert_cap('{"limits": {"immediate_alerts_per_day": 5}}'), 5, 'a number is the cap');
select is(public.plan_alert_cap('{"limits": {"immediate_alerts_per_day": 0}}'), 0, '0 = digest only');
select is(public.plan_alert_cap('{"limits": {"immediate_alerts_per_day": 7.5}}'), 0, 'junk counts as 0');
select is(public.plan_alert_cap('{"limits": {"immediate_alerts_per_day": "10"}}'), 0, 'a text counts as 0');
select is(public.plan_alert_cap('{"limits": {}}'), 0, 'without the key, none');
select is(public.plan_alert_cap('{"limits": {"immediate_alerts": true}}'),
          coalesce((select (value #>> '{}')::integer from public.app_config where key = 'alerts_max_per_user_day'), 10),
          'the legacy boolean is still the global cap');

select * from finish();
rollback;
