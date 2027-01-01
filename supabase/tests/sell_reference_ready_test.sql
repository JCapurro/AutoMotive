-- TPA-14 (20270222120000_sell_reference_ready): one email to each account that asked to be
-- told when the reference of published prices existed. Ships off; only while the page answers;
-- once per account; re-checked before sending. Fixtures roll back.
begin;
select plan(20);

select is((select value #> '{kinds,sell_reference_ready}' from public.app_config where key = 'lifecycle_emails'), 'false'::jsonb, 'ships off');
select ok(not has_function_privilege('authenticated', 'public.claim_lifecycle_emails(text, interval, integer)', 'execute')
          and not has_function_privilege('anon', 'public.sell_reference_eligible(uuid)', 'execute')
          and not has_function_privilege('authenticated', 'public.sell_reference_eligible(uuid)', 'execute')
          and has_function_privilege('service_role', 'public.claim_lifecycle_emails(text, interval, integer)', 'execute')
          and has_function_privilege('service_role', 'public.lifecycle_email_eligible(bigint)', 'execute'), 'only the service role claims');

-- 1 and 2 asked (2 first) · 3 said «Sí» without asking · 4 said «No» · 5 asked and then unsubscribed · 6 asked, an admin
create function pg_temp.u(n int) returns uuid language sql immutable as $$ select ('00000000-0000-4000-8000-0000000014' || lpad(n::text, 2, '0'))::uuid $$;
insert into auth.users (instance_id, id, aud, role, email, created_at, updated_at)
select '00000000-0000-0000-0000-000000000000', pg_temp.u(n), 'authenticated', 'authenticated', 'sell' || n || '@example.com', now(), now()
  from generate_series(1, 6) n;
delete from public.sell_intent;
insert into public.sell_intent (user_id, answer, source, wants_notice)
select pg_temp.u(n), case when n = 4 then 'no' else 'yes' end, 'ficha', n not in (3, 4) from generate_series(1, 6) n;
alter table public.sell_intent disable trigger sell_intent_stamp;
update public.sell_intent set wants_notice_at = now() - interval '40 days' where user_id = pg_temp.u(2);
alter table public.sell_intent enable trigger sell_intent_stamp;
update public.profiles set default_channels = array_remove(default_channels, 'email') where id = pg_temp.u(5);
update public.profiles set role = 'admin' where id = pg_temp.u(6);

create function pg_temp.set_kind(p_on jsonb) returns void language sql as
  $$ update public.app_config set value = jsonb_set(value, '{kinds,sell_reference_ready}', p_on) where key = 'lifecycle_emails' $$;
create function pg_temp.claimed(p_limit int default 10) returns text language sql as
  $$ select coalesce(string_agg(right(user_id::text, 1), ',' order by id), '') from public.claim_lifecycle_emails('sell_reference_ready', interval '48 hours', p_limit) $$;
insert into public.app_config (key, value) values ('price_check', '{"enabled": true}'), ('price_lookup', '{"enabled": true}')
on conflict (key) do update set value = public.app_config.value || '{"enabled": true}';

select is(pg_temp.claimed(), '', 'off: nobody');
select pg_temp.set_kind('"true"');
select is(pg_temp.claimed(), '', 'only an explicit true turns it on');
select pg_temp.set_kind('true');
update public.app_config set value = value || '{"enabled": false}' where key = 'price_lookup';
select is(pg_temp.claimed(), '', 'the page is off (price_lookup): nobody');
update public.app_config set value = value || '{"enabled": true}' where key = 'price_lookup';
update public.app_config set value = value || '{"enabled": false}' where key = 'price_check';
select is(pg_temp.claimed(), '', 'the page is off (price_check): nobody');
update public.app_config set value = value || '{"enabled": true}' where key = 'price_check';
update public.app_config set value = value || '{"enabled": false}' where key = 'lifecycle_emails';
select is(pg_temp.claimed(), '', 'the plan emails are off: nobody');
update public.app_config set value = value || '{"enabled": true}' where key = 'lifecycle_emails';
select is(pg_temp.claimed(0), '', 'no room left today: nobody');

select is(pg_temp.claimed(1), '2', 'the one who asked first, even weeks ago');
select is(pg_temp.claimed(), '1', 'then the other: not who didn''t ask, said «No», unsubscribed or is an admin');
select is(pg_temp.claimed(), '', 'once per account');
select is((select jsonb_agg(distinct jsonb_build_array(status, event_key, target, payload)) from public.lifecycle_emails where kind = 'sell_reference_ready'),
          '[["pending", "reference", "/a-cuanto-publico-mi-auto", {}]]'::jsonb, 'the rows lead to the page');

create function pg_temp.ok(n int) returns boolean language sql as
  $$ select public.lifecycle_email_eligible(id) from public.lifecycle_emails where kind = 'sell_reference_ready' and user_id = pg_temp.u(n) $$;
select is(pg_temp.ok(1), true, 'before sending: still wanted');
update public.sell_intent set answer = 'no', wants_notice = false where user_id = pg_temp.u(1);
select is(pg_temp.ok(1), false, 'before sending: changed to «No»');
update public.profiles set default_channels = array_remove(default_channels, 'email') where id = pg_temp.u(2);
select is(pg_temp.ok(2), false, 'before sending: unsubscribed');
update public.profiles set default_channels = array_append(default_channels, 'email') where id = pg_temp.u(2);
select pg_temp.set_kind('false');
select is(pg_temp.ok(2), false, 'before sending: turned off, what is pending is skipped');

-- The other kinds go through as before.
select is((select count(*)::int from public.claim_lifecycle_emails('winback_found', interval '48 hours', 5)), 0, 'the other kinds still answer');
insert into public.lifecycle_emails (user_id, kind, event_key, payload, target) values (pg_temp.u(3), 'pass_expiring', 'x', '{}', '/app/pro');
select is((select public.lifecycle_email_eligible(id) from public.lifecycle_emails where user_id = pg_temp.u(3)),
          (select public.lifecycle_email_eligible_winback(id) from public.lifecycle_emails where user_id = pg_temp.u(3)), '... and are re-checked as before');
select throws_ok($$insert into public.lifecycle_emails (user_id, kind, event_key, target) values (pg_temp.u(3), 'other', 'x', '/app')$$, '23514', null, 'an unknown kind is refused');
select is(public.lifecycle_email_eligible(-1), null, 'a row that doesn''t exist: as before');

select * from finish();
rollback;
