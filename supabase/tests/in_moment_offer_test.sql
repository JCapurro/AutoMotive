-- Oferta en el momento (20270118120000_in_moment_offer): the three switches,
-- who gets each piece and the pass's price from pro_offer.
-- Run in an isolated local database; all fixtures roll back.
begin;
create extension if not exists pgtap with schema extensions;
set local search_path = public, extensions;
select plan(20);

-- 1. Ships off; nobody gets anything while it is.
select is((select value from public.app_config where key = 'in_moment_offer'),
          '{"email": false, "interstitial": false, "detail_card": false}'::jsonb,
          'in_moment_offer: the migration seeds the three switches off');

select ok(not has_function_privilege('anon', 'public.in_moment_offer(uuid,text)', 'execute'), 'not for anon');
select ok(not has_function_privilege('authenticated', 'public.in_moment_offer(uuid,text)', 'execute'), 'not for signed-in users');
select ok(has_function_privilege('service_role', 'public.in_moment_offer(uuid,text)', 'execute'), 'for the service role');

update public.app_config set value = jsonb_set(value, '{enforced}', 'true') where key = 'plan_limits';
update public.app_config set value = '{"pass_7": {"days": 7, "amount": 5000, "currency": "ARS"},
  "pass_30": {"days": 30, "amount": 15000, "currency": "ARS"}, "version": "t",
  "pro_monthly": {"days": 30, "amount": 100000, "currency": "ARS"}}' where key = 'pro_offer';

insert into auth.users(instance_id,id,aud,role,email,created_at,updated_at) values
('00000000-0000-0000-0000-000000000000','61616161-6161-6161-6161-616161616160','authenticated','authenticated','offer-trial@example.test',now(),now()),
('00000000-0000-0000-0000-000000000000','61616161-6161-6161-6161-616161616161','authenticated','authenticated','offer-paid@example.test',now(),now()),
('00000000-0000-0000-0000-000000000000','61616161-6161-6161-6161-616161616162','authenticated','authenticated','offer-admin@example.test',now(),now());
update public.profiles set free_trial_started_at = now() - interval '1 day'
 where id = '61616161-6161-6161-6161-616161616160';
update public.profiles set plan = 'pass', plan_expires_at = now() + interval '7 days'
 where id = '61616161-6161-6161-6161-616161616161';
update public.profiles set role = 'admin' where id = '61616161-6161-6161-6161-616161616162';

select is(public.in_moment_offer('61616161-6161-6161-6161-616161616160', 'interstitial'), null, 'switch off: nothing');

update public.app_config set value = '{"email": true, "interstitial": true, "detail_card": true}' where key = 'in_moment_offer';

-- 2. The interstitial: a trial account gets the 7-day pass at pro_offer's price.
select is(public.in_moment_offer('61616161-6161-6161-6161-616161616160', 'interstitial'),
          '{"plan": "pass_7", "amount": 5000, "currency": "ARS", "days": 7}'::jsonb, 'trial: the 7-day pass');
select is(public.in_moment_offer('61616161-6161-6161-6161-616161616161', 'interstitial'), null, 'a paid pass: nothing');
select is(public.in_moment_offer('61616161-6161-6161-6161-616161616162', 'interstitial'), null, 'an admin: nothing');
select is(public.in_moment_offer('61616161-6161-6161-6161-616161616160', 'popup'), null, 'an unknown piece: nothing');
select is(public.in_moment_offer(null, 'interstitial'), null, 'no account: nothing');

-- 3. The price follows pro_offer; an unusable one hides the offer rather than guess.
update public.app_config set value = jsonb_set(value, '{pass_7,amount}', '6500') where key = 'pro_offer';
select is(public.in_moment_offer('61616161-6161-6161-6161-616161616160', 'interstitial') ->> 'amount', '6500', 'price read from pro_offer.pass_7');
update public.app_config set value = jsonb_set(value, '{pass_7,currency}', '"USD"') where key = 'pro_offer';
select is(public.in_moment_offer('61616161-6161-6161-6161-616161616160', 'interstitial'), null, 'not in pesos: nothing');
update public.app_config set value = jsonb_set(jsonb_set(value, '{pass_7,currency}', '"ARS"'), '{pass_7,amount}', '5000') where key = 'pro_offer';

-- 4. The email: only from the account's 2nd alert (one already sent).
select is(public.in_moment_offer('61616161-6161-6161-6161-616161616160', 'email'), null, 'email: not with the first alert');
insert into public.notifications (user_id, kind, channel, status, dedupe_key, payload)
values ('61616161-6161-6161-6161-616161616160', 'new_match', 'web', 'sent', 'offer-web', '{}');
select is(public.in_moment_offer('61616161-6161-6161-6161-616161616160', 'email'), null, 'email: the inbox copy of the first alert does not count');
insert into public.notifications (user_id, kind, channel, status, dedupe_key, payload)
values ('61616161-6161-6161-6161-616161616160', 'new_match', 'email', 'queued', 'offer-q', '{}');
select is(public.in_moment_offer('61616161-6161-6161-6161-616161616160', 'email'), null, 'email: a queued alert is not a sent one');
update public.notifications set status = 'sent', sent_at = now() where dedupe_key = 'offer-q';
select is(public.in_moment_offer('61616161-6161-6161-6161-616161616160', 'email') ->> 'plan', 'pass_7', 'email: from the 2nd alert');

-- 5. The card: once per day and account.
select is(public.in_moment_offer('61616161-6161-6161-6161-616161616160', 'detail_card') ->> 'plan', 'pass_7', 'card: not seen today');
insert into public.events (user_id, name, props, created_at)
values ('61616161-6161-6161-6161-616161616160', 'in_moment_offer_viewed', '{"piece": "detail_card"}', now() - interval '2 days');
select is(public.in_moment_offer('61616161-6161-6161-6161-616161616160', 'detail_card') ->> 'plan', 'pass_7', 'card: seen days ago, shows again');
insert into public.events (user_id, name, props)
values ('61616161-6161-6161-6161-616161616160', 'in_moment_offer_viewed', '{"piece": "detail_card"}');
select is(public.in_moment_offer('61616161-6161-6161-6161-616161616160', 'detail_card'), null, 'card: seen today, not again');
select is(public.in_moment_offer('61616161-6161-6161-6161-616161616160', 'interstitial') ->> 'plan', 'pass_7', 'the card''s view does not hide the other pieces');

select * from finish();
rollback;
