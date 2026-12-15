-- Agencias AG-01: the agency's services on its cars (migration 20270209120000_dealer_services.sql).
-- One transaction, rolled back.
begin;
create extension if not exists pgtap with schema extensions;
select no_plan();

update public.app_config set value = jsonb_set(value, '{enforced}', 'false') where key = 'plan_limits';

-- A owns «Servi Autos», B owns «Sin Servicios», U/V/W are buyers.
insert into auth.users (instance_id, id, aud, role, email, created_at, updated_at) values
  ('00000000-0000-0000-0000-000000000000', 'd5000000-0000-0000-0000-00000000000a', 'authenticated', 'authenticated', 'a@services.test', now(), now()),
  ('00000000-0000-0000-0000-000000000000', 'd5000000-0000-0000-0000-00000000000b', 'authenticated', 'authenticated', 'b@services.test', now(), now()),
  ('00000000-0000-0000-0000-000000000000', 'd5000000-0000-0000-0000-000000000001', 'authenticated', 'authenticated', 'u@services.test', now(), now()),
  ('00000000-0000-0000-0000-000000000000', 'd5000000-0000-0000-0000-000000000002', 'authenticated', 'authenticated', 'v@services.test', now(), now()),
  ('00000000-0000-0000-0000-000000000000', 'd5000000-0000-0000-0000-000000000003', 'authenticated', 'authenticated', 'w@services.test', now(), now());

-- ================================================================ 1. the closed list and the switch
select is(public.dealer_service_codes(),
          array['financiacion', 'toma_usado', 'cuotas_sin_interes', 'garantia', 'transferencia_incluida'],
          'dealer_service_codes(): the five codes, in display order');
select is(array[public.dealer_services_ok('{}'), public.dealer_services_ok('{garantia,financiacion}'),
                public.dealer_services_ok(public.dealer_service_codes())],
          array[true, true, true], 'dealer_services_ok: empty, a subset in any order, all five');
select is(array[public.dealer_services_ok('{garantia,garantia}'), public.dealer_services_ok('{leasing}'),
                public.dealer_services_ok(array['garantia', null]), public.dealer_services_ok(null)],
          array[false, false, false, false], '... a repeat, a code off the list, a null element, null: not ok');

select is((select value -> 'services_enabled' from public.app_config where key = 'dealer_program'), 'false'::jsonb,
          'app_config.dealer_program gets services_enabled false');
select is(public.dealer_program() -> 'services_enabled', 'false'::jsonb, 'dealer_program(): services_enabled off by default');
update public.app_config set value = value || '{"services_enabled": "true"}' where key = 'dealer_program';
select is(public.dealer_program() -> 'services_enabled', 'false'::jsonb, '... a string is not a boolean: off');
update public.app_config set value = value || '{"services_enabled": true}' where key = 'dealer_program';
select is(public.dealer_program() -> 'services_enabled', 'true'::jsonb, '... true turns it on');
update public.app_config set value = value || '{"enabled": true, "channel_enabled": true, "services_enabled": false}'
 where key = 'dealer_program';

-- ================================================================ 2. the agencies and the cars
set local role authenticated;
set local request.jwt.claims = '{"sub": "d5000000-0000-0000-0000-00000000000a", "role": "authenticated"}';
select lives_ok($$select public.create_dealer('Servi Autos', 'Quilmes', -34.72, -58.25, null, '+54 9 11 2233-4455')$$, 'dealer A');
reset role;
set local role authenticated;
set local request.jwt.claims = '{"sub": "d5000000-0000-0000-0000-00000000000b", "role": "authenticated"}';
select lives_ok($$select public.create_dealer('Sin Servicios', 'Quilmes', -34.72, -58.25)$$, 'dealer B');
reset role;
update public.dealers set approved_at = now() where name in ('Servi Autos', 'Sin Servicios');
do $d$ begin
  perform set_config('st.dealer_a', (select id::text from public.dealers where name = 'Servi Autos'), true);
  perform set_config('st.dealer_b', (select id::text from public.dealers where name = 'Sin Servicios'), true);
end $d$;

-- 9901, 9904 visible cars of A, 9902 a reserved one of A (hidden), 9903 a visible one of B.
insert into public.listings (id, source, external_id, url, title, make, model, year, price, currency, price_usd,
                             dealer_id, dealer_status, dealer_confirmed_at)
overriding system value values
  (9901, 'directo', 'ST-9901', 'https://example.test/st-9901', 'Pgserv Gol', 'Pgserv', 'Gol', 2016, 9000, 'USD', 9000,
   current_setting('st.dealer_a')::bigint, 'available', now()),
  (9902, 'directo', 'ST-9902', 'https://example.test/st-9902', 'Pgserv Gol reservado', 'Pgserv', 'Gol', 2016, 9000, 'USD', 9000,
   current_setting('st.dealer_a')::bigint, 'reserved', now()),
  (9903, 'directo', 'ST-9903', 'https://example.test/st-9903', 'Pgserv Gol B', 'Pgserv', 'Gol', 2016, 9000, 'USD', 9000,
   current_setting('st.dealer_b')::bigint, 'available', now()),
  (9904, 'directo', 'ST-9904', 'https://example.test/st-9904', 'Pgserv Gol dos', 'Pgserv', 'Gol', 2017, 9500, 'USD', 9500,
   current_setting('st.dealer_a')::bigint, 'available', now());

-- ================================================================ 3. dealer_set_services
set local role authenticated;
set local request.jwt.claims = '{"sub": "d5000000-0000-0000-0000-00000000000a", "role": "authenticated"}';
select throws_ok($$select public.dealer_set_services('{financiacion}', null)$$, 'P0001', 'services_off',
                 'with the switch off: services_off');
reset role;
update public.app_config set value = value || '{"services_enabled": true}' where key = 'dealer_program';

set local role authenticated;
set local request.jwt.claims = '{"sub": "d5000000-0000-0000-0000-000000000001", "role": "authenticated"}';
select throws_ok($$select public.dealer_set_services('{financiacion}', null)$$, 'P0001', 'not_member',
                 'a buyer: not_member');
set local request.jwt.claims = '{"sub": "d5000000-0000-0000-0000-00000000000a", "role": "authenticated"}';
select throws_ok($$select public.dealer_set_services('{financiacion,leasing}', null)$$, 'P0001', 'invalid_dealer:services',
                 'a code off the list: invalid_dealer:services');
select throws_ok($$select public.dealer_set_services('{financiacion}', 'x')$$, 'P0001', 'invalid_dealer:services_note',
                 'a one-letter note: invalid_dealer:services_note');
select throws_ok($$select public.dealer_set_services('{financiacion}', repeat('a', 121))$$, 'P0001', 'invalid_dealer:services_note',
                 'a 121-letter note: invalid_dealer:services_note');
select is(public.dealer_set_services(array['garantia', 'toma_usado', ' garantia ', '', 'financiacion'], '  Hasta 50 % financiado  '),
          '{"services": ["financiacion", "toma_usado", "garantia"], "services_note": "Hasta 50 % financiado"}'::jsonb,
          'repeats and blanks out, in the list''s order, the note trimmed');
select is((select array[array_to_string(services, ','), services_note] from public.dealers where id = current_setting('st.dealer_a')::bigint),
          array['financiacion,toma_usado,garantia', 'Hasta 50 % financiado'], '... and stored');
reset role;

select throws_ok($$update public.dealers set services = '{garantia,garantia}' where name = 'Sin Servicios'$$, '23514', null,
                 'the table refuses a repeat');
select throws_ok($$update public.dealers set services = '{leasing}' where name = 'Sin Servicios'$$, '23514', null,
                 '... a code off the list');
select throws_ok($$update public.dealers set services_note = 'x' where name = 'Sin Servicios'$$, '23514', null,
                 '... a one-letter note');
select throws_ok($$update public.dealers set services = null where name = 'Sin Servicios'$$, '23502', null,
                 '... and null (empty is ''{}'')');

-- ================================================================ 4. listing_dealer_card
set local role authenticated;
set local request.jwt.claims = '{"sub": "d5000000-0000-0000-0000-000000000001", "role": "authenticated"}';
select is(public.listing_dealer_card(9901) -> 'services', '["financiacion", "toma_usado", "garantia"]'::jsonb,
          'a visible car of A: its services');
select is(public.listing_dealer_card(9901) ->> 'services_note', 'Hasta 50 % financiado', '... and its note');
select is(public.listing_dealer_card(9903) -> 'services', '[]'::jsonb, 'B offers nothing: an empty list');
select is(public.listing_dealer_card(9902) ? 'services', false, 'a hidden car (reserved): no services');
reset role;
update public.app_config set value = value || '{"services_enabled": false}' where key = 'dealer_program';
set local role authenticated;
set local request.jwt.claims = '{"sub": "d5000000-0000-0000-0000-000000000001", "role": "authenticated"}';
select is(public.listing_dealer_card(9901) ?| array['services', 'services_note'], false,
          'with the switch off: neither key, nothing for buyers');
select is((public.listing_dealer_card(9901) ->> 'can_request')::boolean, true, '... and the card is otherwise as before');

-- ================================================================ 5. request_dealer_contact
select is((public.request_dealer_contact(9901, 'Juana Pérez', '11 5555-6666', null, true,
                   'Acepto que Ese Auto le pase mi nombre, mi teléfono y mi mensaje a Servi Autos.')->>'created')::boolean,
          true, 'the old six-argument call still works');
select throws_ok($$select public.request_dealer_contact(9904, 'Juana Pérez', '11 5555-6666', null, true,
                   'Acepto que Ese Auto le pase mi nombre, mi teléfono y mi mensaje a Servi Autos.', null, '{financiacion}')$$,
                 'P0001', 'invalid_contact:interests', 'an interest with the switch off: invalid_contact:interests');
select lives_ok($$select public.request_dealer_contact(9904, 'Juana Pérez', '11 5555-6666', null, true,
                   'Acepto que Ese Auto le pase mi nombre, mi teléfono y mi mensaje a Servi Autos.', null, '{}')$$,
                'none with the switch off: fine');
reset role;
select is((select interests from public.dealer_leads where listing_id = 9901), '{}'::text[], 'the old call stores no interests');
update public.app_config set value = value || '{"services_enabled": true}' where key = 'dealer_program';

set local role authenticated;
set local request.jwt.claims = '{"sub": "d5000000-0000-0000-0000-000000000002", "role": "authenticated"}';
select throws_ok($$select public.request_dealer_contact(9901, 'Pedro Gómez', '11 4444-5555', null, true,
                   'Acepto que Ese Auto le pase mi nombre, mi teléfono y mi mensaje a Servi Autos.', null, '{cuotas_sin_interes}')$$,
                 'P0001', 'invalid_contact:interests', 'a service A does not offer: invalid_contact:interests');
select throws_ok($$select public.request_dealer_contact(9901, 'Pedro Gómez', '11 4444-5555', null, true,
                   'Acepto que Ese Auto le pase mi nombre, mi teléfono y mi mensaje a Servi Autos.', null, '{leasing}')$$,
                 'P0001', 'invalid_contact:interests', 'a code off the list: invalid_contact:interests');
select throws_ok($$select public.request_dealer_contact(9903, 'Pedro Gómez', '11 4444-5555', null, true,
                   'Acepto que Ese Auto le pase mi nombre, mi teléfono y mi mensaje a Sin Servicios.', null, '{garantia}')$$,
                 'P0001', 'invalid_contact:interests', 'any interest for B, which offers nothing');
select is((public.request_dealer_contact(9901, 'Pedro Gómez', '11 4444-5555', null, true,
                   'Acepto que Ese Auto le pase mi nombre, mi teléfono y mi mensaje a Servi Autos.', null,
                   array['garantia', 'toma_usado', 'garantia'])->>'created')::boolean,
          true, 'what A offers: the lead is created');
reset role;
select is((select interests from public.dealer_leads
            where listing_id = 9901 and buyer_user_id = 'd5000000-0000-0000-0000-000000000002'),
          '{toma_usado,garantia}'::text[], '... with the interests once each, in the list''s order');
select is((select props -> 'interests' from public.events
            where name = 'dealer_lead_created' and user_id = 'd5000000-0000-0000-0000-000000000002'),
          '["toma_usado", "garantia"]'::jsonb, '... and the event carries the codes');
select is((select props ?| array['name', 'phone', 'message', 'buyer_name', 'buyer_phone'] from public.events
            where name = 'dealer_lead_created' and user_id = 'd5000000-0000-0000-0000-000000000002'),
          false, '... never the name, phone or message');

-- The agency reads the interests of its leads; the buyer's id stays out.
set local role authenticated;
set local request.jwt.claims = '{"sub": "d5000000-0000-0000-0000-00000000000a", "role": "authenticated"}';
select is((select array_agg(array_to_string(interests, ',') order by id) from public.dealer_leads),
          array['', '', 'toma_usado,garantia'], 'agency A reads the interests of its three leads');
select throws_ok($$select buyer_user_id from public.dealer_leads$$, '42501', null, '... and still not buyer_user_id');
reset role;

-- ================================================================ 6. privileges
select is(has_function_privilege('anon', 'public.request_dealer_contact(bigint,text,text,text,boolean,text,bigint,text[])', 'execute')
          or has_function_privilege('anon', 'public.dealer_set_services(text[],text)', 'execute'),
          false, 'anon runs neither request_dealer_contact nor dealer_set_services');
select is(has_function_privilege('authenticated', 'public.request_dealer_contact(bigint,text,text,text,boolean,text,bigint,text[])', 'execute')
          and has_function_privilege('authenticated', 'public.dealer_set_services(text[],text)', 'execute'),
          true, 'a signed-in user runs both');
select is((select count(*)::integer from pg_proc where proname = 'request_dealer_contact' and pronamespace = 'public'::regnamespace),
          1, 'one request_dealer_contact: the old signature is gone, its calls resolve to the new one');

select * from finish();
rollback;
