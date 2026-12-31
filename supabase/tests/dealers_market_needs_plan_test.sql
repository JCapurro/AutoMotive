-- Agencias: the stock against the market needs the agencies' plan (migration 20270218120000_dealer_market_needs_plan.sql).
-- One transaction, rolled back.
begin;
create extension if not exists pgtap with schema extensions;
select no_plan();

-- P pays Pro; F has no plan. The same car in both, and six listings to compare it with.
insert into auth.users (instance_id, id, aud, role, email, created_at, updated_at) values
  ('00000000-0000-0000-0000-000000000000', 'db000000-0000-0000-0000-00000000000a', 'authenticated', 'authenticated', 'p@plan.test', now(), now()),
  ('00000000-0000-0000-0000-000000000000', 'db000000-0000-0000-0000-00000000000b', 'authenticated', 'authenticated', 'f@plan.test', now(), now());
update public.profiles set plan = 'pro', plan_expires_at = now() + interval '10 days' where id = 'db000000-0000-0000-0000-00000000000a';
update public.app_config set value = jsonb_set(value, '{enforced}', 'true') where key = 'plan_limits';
update public.app_config set value = value || '{"enabled": true}' where key = 'dealer_program';
update public.app_config set value = value || '{"min_n": 5}' where key = 'comparables';
insert into public.listings (id, source, external_id, url, title, make, model, year, price, currency, price_usd,
                             status, price_partial, last_seen_at, attributes)
overriding system value
select 9930000 + g, 'mercadolibre', 'MNP-' || g, 'https://example.test/mnp-' || g, 'Plan', 'Pgplan', 'Uno', 2017,
       10000 + g * 100, 'USD', 10000 + g * 100, 'active', false, now(), '{}'
  from generate_series(1, 6) g;

set local role authenticated;
set local request.jwt.claims = '{"sub": "db000000-0000-0000-0000-00000000000a", "role": "authenticated"}';
select lives_ok($$select public.create_dealer('Plan Pro', 'Quilmes', -34.72, -58.25)$$, 'an agency with Pro');
select lives_ok($$select public.dealer_upsert_item(null, '{"make": "Pgplan", "model": "Uno", "year": 2017, "price": 10350, "currency": "USD"}')$$, '... and its car');
select is((select array[(market ->> 'n')::int, jsonb_array_length(jsonb_agg(l.listing_id))]
             from public.dealer_stock_insights() i cross join lateral public.dealer_market_listings(i.item_id) l group by market),
          array[6, 6], 'with Pro: the market and its listings');
select is((select count(*)::int from public.dealer_price_context()), 1, '... and the «por qué»');
reset role;
select is((select count(*)::int from public.dealer_alert_scan((select id from public.dealers where name = 'Plan Pro'))), 1, '... and its alerts');

set local role authenticated;
set local request.jwt.claims = '{"sub": "db000000-0000-0000-0000-00000000000b", "role": "authenticated"}';
select lives_ok($$select public.create_dealer('Plan Libre', 'Quilmes', -34.72, -58.25)$$, 'an agency without a plan');
select lives_ok($$select public.dealer_upsert_item(null, '{"make": "Pgplan", "model": "Uno", "year": 2017, "price": 10350, "currency": "USD"}')$$,
                '... still loads its stock');
select is((select array[make, model, price_usd::text, days_in_stock::text, status] from public.dealer_stock_insights()),
          array['Pgplan', 'Uno', '10350', '0', 'available'], '... and sees it');
select is((select array[market - 'blue', model_days_to_sell, demand] from public.dealer_stock_insights()),
          array_fill('{"approved": false}'::jsonb, array[3]), '... without the market, the model''s days or the demand');
select throws_ok($$select * from public.dealer_price_context()$$, 'P0001', 'not_approved', '... no «por qué»');
select throws_ok($$select * from public.dealer_market_listings((select item_id from public.dealer_stock_insights()))$$, 'P0001', 'not_approved',
                 '... nor the listings it would be compared with');
reset role;
select is((select count(*)::int from public.dealer_alert_scan((select id from public.dealers where name = 'Plan Libre'))), 0, '... nor alerts');

-- It pays: everything is there on the next pass of the worker. A paused agency keeps its panel.
update public.profiles set plan = 'pro', plan_expires_at = now() + interval '30 days' where id = 'db000000-0000-0000-0000-00000000000b';
select public.dealer_sync_approvals();
update public.dealers set status = 'paused' where name = 'Plan Libre';
set local role authenticated;
set local request.jwt.claims = '{"sub": "db000000-0000-0000-0000-00000000000b", "role": "authenticated"}';
select is((select (market ->> 'n')::int from public.dealer_stock_insights()), 6, 'with the plan paid: the market, paused or not');
select is((select count(*)::int from public.dealer_market_listings((select item_id from public.dealer_stock_insights()))), 6, '... and its listings');
reset role;

select is(has_function_privilege('authenticated', 'public.dealer_require_plan()', 'execute'), false, 'dealer_require_plan: not for the API');

select * from finish();
rollback;
