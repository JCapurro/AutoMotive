-- Reactivación, campaigns 1 and 5 (20270215120000_winback.sql,
-- docs/MAILS_DE_PLAN.md «Reactivación»): shipped off, the window of
-- app_config.winback, the two audiences, one of the two per account, the
-- re-check before sending, «Ya compré» and /app/bonus. Run in an isolated
-- local database; all fixtures roll back.
begin;
select plan(33);

-- ---------------------------------------------------------------------------
-- Shipped off
-- ---------------------------------------------------------------------------
select is((select value #> '{kinds,winback_seen_car}' from public.app_config where key = 'lifecycle_emails'),
          'false'::jsonb, 'winback_seen_car ships off');
select is((select value #> '{kinds,winback_found}' from public.app_config where key = 'lifecycle_emails'),
          'false'::jsonb, 'winback_found ships off');
select is((select value from public.app_config where key = 'winback'), '{"send_at": null, "hours": 24}'::jsonb,
          'app_config.winback ships without send_at');
select is(public.winback_window_open(), false, 'no send_at: the window is closed');
select ok(not has_function_privilege('authenticated', 'public.claim_lifecycle_emails(text, interval, integer)', 'execute')
          and not has_function_privilege('anon', 'public.winback_car(uuid)', 'execute')
          and has_function_privilege('service_role', 'public.claim_lifecycle_emails(text, interval, integer)', 'execute'),
          'only the service role claims');
select ok(has_function_privilege('authenticated', 'public.my_bonus_trial()', 'execute')
          and has_function_privilege('authenticated', 'public.start_my_bonus_trial()', 'execute'),
          '/app/bonus keeps its grants');

-- ---------------------------------------------------------------------------
-- The window
-- ---------------------------------------------------------------------------
update public.app_config set value = jsonb_build_object('send_at', to_char(now() - interval '1 hour', 'YYYY-MM-DD"T"HH24:MI:SSOF'), 'hours', 24)
 where key = 'winback';
select is(public.winback_window_open(), true, 'send_at an hour ago, 24 hours: open');
update public.app_config set value = jsonb_set(value, '{hours}', '0.5') where key = 'winback';
select is(public.winback_window_open(), false, 'past send_at + hours: closed');
update public.app_config set value = jsonb_build_object('send_at', to_char(now() + interval '1 hour', 'YYYY-MM-DD"T"HH24:MI:SSOF'), 'hours', 24)
 where key = 'winback';
select is(public.winback_window_open(), false, 'send_at ahead: closed');
update public.app_config set value = '{"send_at": "now", "hours": 24}' where key = 'winback';
select is(public.winback_window_open(), false, '"now" is no timestamp');
update public.app_config set value = '{"send_at": "2026-12-27 11:30", "hours": 24}' where key = 'winback';
select is(public.winback_window_open(), false, 'a timestamp without its offset is refused');
update public.app_config set value = jsonb_build_object('send_at', to_char(now() - interval '1 hour', 'YYYY-MM-DD"T"HH24:MI:SSOF'), 'hours', 500)
 where key = 'winback';
select is(public.winback_window_open(), false, 'more than 168 hours is refused');
update public.app_config set value = jsonb_build_object('send_at', to_char(now() - interval '1 hour', 'YYYY-MM-DD"T"HH24:MI:SSOF'), 'hours', '24')
 where key = 'winback';
select is(public.winback_window_open(), false, 'hours as text is refused');
update public.app_config set value = jsonb_build_object('send_at', to_char(now() - interval '1 hour', 'YYYY-MM-DD"T"HH24:MI:SSOF'), 'hours', 24)
 where key = 'winback';
select is(public.winback_ready('winback_seen_car'), false, 'the window alone is not enough: the kind is off');

-- ---------------------------------------------------------------------------
-- Fixtures
-- A: viewed a car that dropped · B: went out to a listing, no car · C: both ·
-- D: trial ended 10 days ago · E: paid · F: viewed a gone car only
-- ---------------------------------------------------------------------------
update public.app_config set value = jsonb_set(value, '{enforced}', 'true') where key = 'plan_limits';
update public.app_config set value = '{"enabled": true}' where key = 'commercial_pilot';
insert into auth.users(instance_id,id,aud,role,email,created_at,updated_at)
select '00000000-0000-0000-0000-000000000000', ('71717171-7171-7171-7171-7171717171' || n)::uuid,
       'authenticated','authenticated','winback-'||n||'@example.test',now(),now()
  from unnest(array['0a','0b','0c','0d','0e','0f']) n;
update public.profiles set free_trial_started_at = now() - interval '30 days'
 where id::text like '71717171-%';
update public.profiles set free_trial_started_at = now() - interval '13 days'
 where id = '71717171-7171-7171-7171-71717171710d';
insert into public.commercial_payments (user_id, offer, offer_version, amount, currency, provider, reference, paid_at,
                                        period_start, period_end)
values ('71717171-7171-7171-7171-71717171710e', 'pass_30', 'test', 15000, 'ARS', 'Mercado Pago', 'winback-tx', now() - interval '20 days',
        now() - interval '20 days', now() - interval '1 day');

set local session_replication_role = replica;
insert into public.listings(id,source,external_id,url,title,make,model,trim,year,price,currency,status,last_seen_at,first_seen_at)
overriding system value values
(991001,'mercadolibre','winback-1','https://example.test/w1','VW Golf','Volkswagen','Golf','Comfortline',2018,17800,'USD','active',now() - interval '2 hours',now() - interval '40 days'),
(991002,'mercadolibre','winback-2','https://example.test/w2','VW Vento','Volkswagen','Vento',null,2015,12000,'USD','gone',now() - interval '9 days',now() - interval '40 days');
insert into public.listing_snapshots(listing_id,observed_at,price,currency,attrs_hash,change_kind) values
(991001, now() - interval '10 days', 19500, 'USD', 'h', 'price');
insert into public.events(user_id,name,props,created_at) values
('71717171-7171-7171-7171-71717171710a','listing_detail_viewed','{"listing_id": 991001}',now() - interval '3 days'),
('71717171-7171-7171-7171-71717171710b','listing_outbound_clicked','{"listing_id": 991002}',now() - interval '3 days'),
('71717171-7171-7171-7171-71717171710c','listing_outbound_clicked','{"listing_id": 991001}',now() - interval '3 days'),
('71717171-7171-7171-7171-71717171710d','listing_detail_viewed','{"listing_id": 991001}',now() - interval '3 days'),
('71717171-7171-7171-7171-71717171710e','listing_detail_viewed','{"listing_id": 991001}',now() - interval '3 days'),
('71717171-7171-7171-7171-71717171710f','listing_detail_viewed','{"listing_id": "991002"}',now() - interval '3 days');
insert into public.search_profiles(id,user_id,name,filters,enabled) overriding system value values
(991101,'71717171-7171-7171-7171-71717171710b','Vento','{"make":"Volkswagen","model":"Vento"}',false),
(991102,'71717171-7171-7171-7171-71717171710c','Golf','{"make":"Volkswagen","model":"Golf"}',false);
insert into public.matches(search_profile_id,listing_id,score,level,score_breakdown,match_reasons,scoring_version,is_backfill)
values (991101,991002,80,'good','{}','{}','test',false), (991102,991001,80,'good','{}','{}','test',false);
set local session_replication_role = origin;

select is(public.winback_car('71717171-7171-7171-7171-71717171710a') - 'images',
          '{"listing_id": 991001, "make": "Volkswagen", "model": "Golf", "trim": "Comfortline", "year": 2018,
            "title": "VW Golf", "price": 17800, "currency": "USD", "old_price": 19500}'::jsonb,
          'the car, with the price it had when they looked');
select is(public.winback_car('71717171-7171-7171-7171-71717171710f'), null, 'a gone car is no car');
select ok(public.winback_base_eligible('71717171-7171-7171-7171-71717171710a', null), 'A: an old trial, never paid');
select ok(not public.winback_base_eligible('71717171-7171-7171-7171-71717171710d', null), 'D: ended 10 days ago');
select ok(not public.winback_base_eligible('71717171-7171-7171-7171-71717171710e', null), 'E: paid');
select ok(public.winback_found_eligible('71717171-7171-7171-7171-71717171710b', null), 'B: went out, could take the 7 days');

-- ---------------------------------------------------------------------------
-- Claims: car first, one of the two per account, once
-- ---------------------------------------------------------------------------
-- Accounts the database already had are left out: an earlier campaign row
-- keeps them away from both kinds, so only the fixture accounts compete.
insert into public.lifecycle_emails (user_id, kind, event_key, target, status)
select p.id, 'winback_found', 'winback-earlier', '/app/bonus', 'skipped'
  from public.profiles p
 where p.id::text not like '71717171-%';
update public.app_config set value = jsonb_set(value, '{kinds}', value->'kinds' || '{"winback_seen_car": true, "winback_found": true}')
 where key = 'lifecycle_emails';
select is((select array_agg(user_id::text order by user_id) from public.claim_lifecycle_emails('winback_seen_car', '48 hours', 10)),
          array['71717171-7171-7171-7171-71717171710a', '71717171-7171-7171-7171-71717171710c'],
          'the car goes to A and C');
select is((select array_agg(user_id::text || ' ' || target || ' ' || (payload->>'model') order by user_id)
             from public.claim_lifecycle_emails('winback_found', '48 hours', 10)),
          array['71717171-7171-7171-7171-71717171710b /app/bonus Vento'],
          'the question goes to B only: C has a car');
select is((select count(*)::int from public.claim_lifecycle_emails('winback_seen_car', '48 hours', 10))
          + (select count(*)::int from public.claim_lifecycle_emails('winback_found', '48 hours', 10)), 0,
          'a second claim finds nobody');
delete from public.lifecycle_emails where event_key = 'winback-earlier';
select is((select array_agg(distinct event_key || ' ' || target) from public.lifecycle_emails where kind = 'winback_seen_car'),
          array['winback-2026-12 /precio'], 'the car waits for the worker to sign its page');

-- ---------------------------------------------------------------------------
-- The re-check before sending
-- ---------------------------------------------------------------------------
select ok(public.lifecycle_email_eligible((select id from public.lifecycle_emails
           where user_id = '71717171-7171-7171-7171-71717171710a' and kind = 'winback_seen_car')), 'A is still due');
update public.listings set price = 17700 where id = 991001;
select ok(not public.lifecycle_email_eligible((select id from public.lifecycle_emails
           where user_id = '71717171-7171-7171-7171-71717171710a' and kind = 'winback_seen_car')),
          'the price changed since the claim: not due');
update public.listings set price = 17800 where id = 991001;
update public.app_config set value = jsonb_set(value, '{send_at}', 'null') where key = 'winback';
select ok(not public.lifecycle_email_eligible((select id from public.lifecycle_emails
           where user_id = '71717171-7171-7171-7171-71717171710b' and kind = 'winback_found')),
          'send_at back to null stops what is pending');
update public.app_config set value = jsonb_build_object('send_at', to_char(now() - interval '1 hour', 'YYYY-MM-DD"T"HH24:MI:SSOF'), 'hours', 24)
 where key = 'winback';
update public.profiles set default_channels = '{web}' where id = '71717171-7171-7171-7171-71717171710c';
select ok(not public.lifecycle_email_eligible((select id from public.lifecycle_emails
           where user_id = '71717171-7171-7171-7171-71717171710c' and kind = 'winback_seen_car')),
          'unsubscribed since the claim: not due');

-- ---------------------------------------------------------------------------
-- What the buttons lead to
-- ---------------------------------------------------------------------------
update public.lifecycle_emails set status = 'sent', sent_at = now() where kind = 'winback_found';
select isnt(public.record_email_feedback((select id from public.lifecycle_emails where kind = 'winback_found'), 'bought', null),
            null, '«Ya compré» is recorded for winback_found');
select is(public.record_email_feedback((select id from public.lifecycle_emails
            where user_id = '71717171-7171-7171-7171-71717171710a' and kind = 'winback_seen_car'), 'bought', null),
          null, 'but not for the car email');
set local role authenticated;
set local request.jwt.claim.sub = '71717171-7171-7171-7171-71717171710b';
select is(public.my_bonus_trial()->>'state', 'available', '/app/bonus offers the 7 days after «¿Encontraste tu …?»');
select is(public.start_my_bonus_trial()->>'started', 'true', 'and starts them');
reset role;
select is((select (props->>'email_id')::bigint from public.events
            where user_id = '71717171-7171-7171-7171-71717171710b' and name = 'bonus_trial_started'),
          (select id from public.lifecycle_emails where kind = 'winback_found'),
          'bonus_trial_started names the winback email');

select * from finish();
rollback;
