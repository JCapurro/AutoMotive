-- Eventos del servidor a Meta/X/GA4 (migration 20270208120000_ad_conversions_outbox.sql).
-- Run with: supabase test db. Isolated local database; all fixtures roll back.
begin;
create extension if not exists pgtap with schema extensions;
select no_plan();

delete from public.ad_conversions_outbox;

-- A: account 10 days old. B: signed up an hour ago. C: rejected tracking.
insert into auth.users (instance_id, id, aud, role, email, created_at, updated_at) values
  ('00000000-0000-0000-0000-000000000000', 'adadadad-0000-0000-0000-00000000000a', 'authenticated', 'authenticated', 'a@ads.test', now(), now()),
  ('00000000-0000-0000-0000-000000000000', 'adadadad-0000-0000-0000-00000000000b', 'authenticated', 'authenticated', 'b@ads.test', now(), now()),
  ('00000000-0000-0000-0000-000000000000', 'adadadad-0000-0000-0000-00000000000c', 'authenticated', 'authenticated', 'c@ads.test', now(), now());
update public.profiles set created_at = now() - interval '10 days', phone = '+5491122334455'
 where id in ('adadadad-0000-0000-0000-00000000000a', 'adadadad-0000-0000-0000-00000000000c');
update public.profiles set created_at = now() - interval '1 hour' where id = 'adadadad-0000-0000-0000-00000000000b';

-- ---------------------------------------------------------------- the key
select is((select value from public.app_config where key = 'ads'), '{"send_hashed_contact": false}'::jsonb,
  'ads.send_hashed_contact ships off');

-- ---------------------------------------------------------------- Reengaged
-- A acts as herself, through RLS, like the web does.
set local role authenticated;
set local request.jwt.claims = '{"sub": "adadadad-0000-0000-0000-00000000000a", "role": "authenticated"}';
insert into public.events (user_id, name, props) values
  ('adadadad-0000-0000-0000-00000000000a', 'listing_detail_viewed', '{"listing_id": 5}'),
  ('adadadad-0000-0000-0000-00000000000a', 'search_results_viewed', '{}');
reset role;

select is((select count(*)::int from public.ad_conversions_outbox
            where user_id = 'adadadad-0000-0000-0000-00000000000a' and event_name = 'Reengaged'), 1,
  'two actions the same day: one Reengaged');
select is((select event_id from public.ad_conversions_outbox
            where user_id = 'adadadad-0000-0000-0000-00000000000a' and event_name = 'Reengaged'),
  'reengaged:adadadad-0000-0000-0000-00000000000a:' || to_char(now() at time zone 'America/Argentina/Buenos_Aires', 'YYYY-MM-DD'),
  'event_id is reengaged:<user>:<fecha ART>');
select is((select custom_data from public.ad_conversions_outbox
            where user_id = 'adadadad-0000-0000-0000-00000000000a' and event_name = 'Reengaged'),
  '{"trigger": "listing_detail_viewed", "days_since_signup": 10}'::jsonb, 'carries the action and days since signup');
select is((select action_source from public.ad_conversions_outbox
            where user_id = 'adadadad-0000-0000-0000-00000000000a' and event_name = 'Reengaged'), 'website', 'an action on the site is website');

-- B's account is under 24 h: no Reengaged, even for a search.
insert into public.events (user_id, name) values ('adadadad-0000-0000-0000-00000000000b', 'search_created'),
  ('adadadad-0000-0000-0000-00000000000b', 'listing_detail_viewed');
select is((select count(*)::int from public.ad_conversions_outbox where user_id = 'adadadad-0000-0000-0000-00000000000b'), 0,
  'no Reengaged in the first 24 h');

-- System events never count.
insert into public.events (user_id, name) values
  ('adadadad-0000-0000-0000-00000000000a', 'lifecycle_email_sent'), ('adadadad-0000-0000-0000-00000000000a', 'alert_sent'),
  ('adadadad-0000-0000-0000-00000000000a', 'search_paused_by_plan'), ('adadadad-0000-0000-0000-00000000000a', 'free_trial_started');
select is((select count(*)::int from public.ad_conversions_outbox where user_id = 'adadadad-0000-0000-0000-00000000000a'), 1,
  'system events queue nothing');

-- ---------------------------------------------------------------- the other events
delete from public.ad_conversions_outbox;
insert into public.events (user_id, name, props) values
  ('adadadad-0000-0000-0000-00000000000a', 'alert_clicked', '{"listing_id": 777, "kind": "match", "channel": "email", "notification_id": 1}'),
  ('adadadad-0000-0000-0000-00000000000a', 'lifecycle_email_clicked', '{"email_id": 42, "kind": "trial_ended"}'),
  ('adadadad-0000-0000-0000-00000000000a', 'search_profile_updated', '{"profile_id": 9, "filters_changed": true}'),
  ('adadadad-0000-0000-0000-00000000000a', 'search_profile_updated', '{"profile_id": 9, "filters_changed": false}'),
  ('adadadad-0000-0000-0000-00000000000a', 'phone_added', '{"source": "datos"}'),
  ('adadadad-0000-0000-0000-00000000000a', 'contact_message_copied', '{"listing_id": 777, "via": "whatsapp"}'),
  ('adadadad-0000-0000-0000-00000000000b', 'trial_ended', '{}');

select is((select action_source || ' ' || (custom_data->'content_ids')::text from public.ad_conversions_outbox where event_name = 'AlertClicked'),
  'email ["777"]', 'AlertClicked: email, with the listing');
select is((select custom_data->>'email_kind' from public.ad_conversions_outbox where event_name = 'EmailClicked'),
  'trial_ended', 'EmailClicked says which email');
select is((select event_id from public.ad_conversions_outbox where event_name = 'EmailClicked'), 'email_clicked:42', 'one per email');
select is((select count(*)::int from public.ad_conversions_outbox where event_name = 'SearchEdited'), 1, 'SearchEdited: one per search and day');
select is((select count(*)::int from public.ad_conversions_outbox where event_name = 'PhoneAdded'), 1, 'PhoneAdded');
select is((select event_id from public.ad_conversions_outbox where event_name = 'Contact'),
  'contact:adadadad-0000-0000-0000-00000000000a:777', 'Contact, once per listing');
select is((select action_source || ' ' || event_id from public.ad_conversions_outbox where event_name = 'TrialEnded'),
  'system_generated trial_ended:adadadad-0000-0000-0000-00000000000b', 'TrialEnded is the system''s, even under 24 h');
select is((select custom_data->>'trigger' || ' ' || action_source from public.ad_conversions_outbox
            where event_name = 'Reengaged' and user_id = 'adadadad-0000-0000-0000-00000000000a'),
  'alert_clicked email', 'Reengaged from an alert click comes from the email');

-- ---------------------------------------------------------------- consent
select public.remember_ad_identity('adadadad-0000-0000-0000-00000000000c', 'granted', 'fb.1.1.2', null, null, '1.2', '190.0.0.1', 'UA');
select public.remember_ad_identity('adadadad-0000-0000-0000-00000000000c', 'granted', null, 'fb.1.1.click', null, null, '190.0.0.2', 'UA2');
select is((select fbp || ' ' || fbc || ' ' || ga_client_id || ' ' || ip from public.ad_identity where user_id = 'adadadad-0000-0000-0000-00000000000c'),
  'fb.1.1.2 fb.1.1.click 1.2 190.0.0.2', 'a request without a cookie keeps the stored one; IP is replaced');
select public.remember_ad_identity('adadadad-0000-0000-0000-00000000000c', 'denied');
select is((select consent || coalesce(fbp, '-') || coalesce(ip, '-') from public.ad_identity where user_id = 'adadadad-0000-0000-0000-00000000000c'),
  'denied--', '«Rechazar» wipes what was kept');
insert into public.events (user_id, name) values ('adadadad-0000-0000-0000-00000000000c', 'listing_detail_viewed'),
  ('adadadad-0000-0000-0000-00000000000c', 'phone_added');
select is((select count(*)::int from public.ad_conversions_outbox where user_id = 'adadadad-0000-0000-0000-00000000000c'), 0,
  'nothing is queued for someone who rejected tracking');

-- ---------------------------------------------------------------- cancellation
insert into public.billing_checkouts (id, user_id, offer, offer_version, amount, billing_email, status) values
  ('adadadad-1111-0000-0000-000000000001', 'adadadad-0000-0000-0000-00000000000a', 'pro_monthly', 'v1', 100000, 'a@ads.test', 'pending'),
  ('adadadad-1111-0000-0000-000000000002', 'adadadad-0000-0000-0000-00000000000b', 'pro_monthly', 'v1', 100000, 'b@ads.test', 'authorized');
update public.billing_checkouts set status = 'cancelled' where id = 'adadadad-1111-0000-0000-000000000001';
update public.billing_checkouts set status = 'cancelled' where id = 'adadadad-1111-0000-0000-000000000002';
select is((select string_agg(event_id, ',') from public.ad_conversions_outbox where event_name = 'SubscriptionCanceled'),
  'subscription_canceled:adadadad-1111-0000-0000-000000000002', 'only a subscription that was authorized counts as cancelled');

-- ---------------------------------------------------------------- claim
select public.remember_ad_identity('adadadad-0000-0000-0000-00000000000a', 'granted', 'fb.a', null, 'tw-a', '9.9', '190.0.0.9', 'UA-A');
insert into public.ad_conversions_outbox (user_id, event_name, event_id, event_time, action_source) values
  ('adadadad-0000-0000-0000-00000000000a', 'Reengaged', 'old:1', now() - interval '7 days', 'website');

create temp table claimed on commit drop as select * from public.claim_ad_conversions(200);
select is((select count(*)::int from claimed where event_id = 'old:1'), 0, 'an event older than 6 days is not sent');
select ok((select done_at is not null and outcome ? 'expired' from public.ad_conversions_outbox where event_id = 'old:1'), 'it is closed as expired');
select is((select fbp || ' ' || twclid || ' ' || ga_client_id || ' ' || user_agent from claimed where event_name = 'AlertClicked'),
  'fb.a tw-a 9.9 UA-A', 'the claim joins the stored identity');
select ok((select bool_and(email is null and phone is null) from claimed), 'no email or phone while the key is off');
select is((select count(*)::int from public.claim_ad_conversions(200)), 0, 'claimed rows are leased: a second claim gets none');
select ok((select bool_and(attempts = 1) from public.ad_conversions_outbox where done_at is null), 'each claim counts an attempt');

update public.app_config set value = '{"send_hashed_contact": true}' where key = 'ads';
update public.ad_conversions_outbox set next_attempt_at = now() where event_name = 'PhoneAdded';
select is((select email || ' ' || phone from public.claim_ad_conversions(10)), 'a@ads.test +5491122334455',
  'with the key on, the claim adds email and phone');

-- ---------------------------------------------------------------- access
set local role authenticated;
set local request.jwt.claims = '{"sub": "adadadad-0000-0000-0000-00000000000a", "role": "authenticated"}';
select throws_ok('select count(*) from public.ad_conversions_outbox', '42501', null, 'users cannot read the queue');
select throws_ok('select count(*) from public.ad_identity', '42501', null, 'nor the identities');
select throws_ok($$select public.claim_ad_conversions(1)$$, '42501', null, 'nor claim');
select throws_ok($$select public.remember_ad_identity('adadadad-0000-0000-0000-00000000000a', 'granted')$$, '42501', null, 'nor write identities');
reset role;

select * from finish();
rollback;
