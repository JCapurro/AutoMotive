-- A source whose site is down (migration 20270213120000_source_down.sql).
-- Run in an isolated local database; all fixtures roll back.
begin;
create extension if not exists pgtap with schema extensions;
select no_plan();

insert into auth.users (instance_id, id, aud, role, email, created_at, updated_at) values
  ('00000000-0000-0000-0000-000000000000', '71717171-7171-7171-7171-717171717171', 'authenticated', 'authenticated', 'a@down.test', now(), now());
insert into public.search_profiles (id, user_id, name, filters, bootstrapped_at) overriding system value values
  (9971, '71717171-7171-7171-7171-717171717171', 'Caida', '{"make": "Pgtap", "model": "Caido"}', now());

-- 1 active; 2 ended; 3 hidden with its source; 4 hidden and seen again (active, mark still on).
insert into public.listings (id, source, external_id, url, title, make, model, year, price, currency, price_usd,
                             status, attributes, first_seen_at, last_seen_at)
overriding system value
select 997000 + n, 'autocosmos', 'DOWN-' || n, 'https://example.test/down-' || n, 'Pgtap Caido ' || n, 'Pgtap', 'Caido', 2020,
       10000, 'USD', 10000, case when n in (2, 3) then 'gone' else 'active' end::public.listing_status,
       case when n in (3, 4) then '{"_source_down": {"reason": "test"}}' else '{}' end::jsonb,
       now() - interval '20 days', now() - interval '10 days'
  from generate_series(1, 4) n;
insert into public.matches (search_profile_id, listing_id, score, level, score_breakdown, match_reasons, scoring_version)
select 9971, 997000 + n, 80, 'high'::public.match_level, '{}'::jsonb, '{}'::jsonb, 'test' from generate_series(1, 4) n;

select is(public.dealer_model_days_to_sell('Pgtap', 'Caido', 2020) ->> 'n', '1',
          'days to sell: the ended ad counts, the hidden one does not');

insert into public.expired_search_matches (search_profile_id, listing_id, level, access_ended_at, diff_pct)
values (9971, 997003, 'high', '2026-12-20 00:00+00', 20);
select is(public.missed_car(9971, '2026-12-20 00:00+00'), null, 'missed_car: never a hidden one');
insert into public.expired_search_matches (search_profile_id, listing_id, level, access_ended_at, diff_pct)
values (9971, 997002, 'high', '2026-12-20 00:00+00', 20);
select is(public.missed_car(9971, '2026-12-20 00:00+00') ->> 'listing_id', '997002', '... an ended one still is');

select ok((select 'security_invoker=true' = any (reloptions) from pg_class where oid = 'public.match_cards'::regclass),
          'match_cards keeps security_invoker');
select results_eq($$select listing_id from public.match_cards where search_profile_id = 9971 order by 1$$,
                  $$values (997001::bigint), (997002::bigint), (997004::bigint)$$,
                  'match_cards: all but the hidden one, which comes back once seen again');

select * from finish();
rollback;
