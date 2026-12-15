-- Agencias AG-02: pedir una visita para ver el auto (migration 20270210120000_dealer_visits.sql).
-- One transaction, rolled back.
begin;
create extension if not exists pgtap with schema extensions;
select no_plan();

update public.app_config set value = jsonb_set(value, '{enforced}', 'false') where key = 'plan_limits';

-- A owns «Visitas A», B owns «Visitas B», U/V/W are buyers.
insert into auth.users (instance_id, id, aud, role, email, created_at, updated_at) values
  ('00000000-0000-0000-0000-000000000000', 'd6000000-0000-0000-0000-00000000000a', 'authenticated', 'authenticated', 'a@visits.test', now(), now()),
  ('00000000-0000-0000-0000-000000000000', 'd6000000-0000-0000-0000-00000000000b', 'authenticated', 'authenticated', 'b@visits.test', now(), now()),
  ('00000000-0000-0000-0000-000000000000', 'd6000000-0000-0000-0000-000000000001', 'authenticated', 'authenticated', 'u@visits.test', now(), now()),
  ('00000000-0000-0000-0000-000000000000', 'd6000000-0000-0000-0000-000000000002', 'authenticated', 'authenticated', 'v@visits.test', now(), now()),
  ('00000000-0000-0000-0000-000000000000', 'd6000000-0000-0000-0000-000000000003', 'authenticated', 'authenticated', 'w@visits.test', now(), now());

-- A Monday and a Tuesday from tomorrow to 14 days ahead (both always exist in that window).
do $d$ begin
  perform set_config('vt.monday', (select min(x)::date::text from generate_series(public.dealer_visit_today() + 1,
                                   public.dealer_visit_today() + 14, interval '1 day') x where extract(isodow from x) = 1), true);
  perform set_config('vt.tuesday', (select min(x)::date::text from generate_series(public.dealer_visit_today() + 1,
                                    public.dealer_visit_today() + 14, interval '1 day') x where extract(isodow from x) = 2), true);
end $d$;

-- ================================================================ 1. helpers and the switch
select is(public.dealer_visit_slots(), array['manana', 'tarde'], 'dealer_visit_slots(): mañana and tarde');
select is(array[public.dealer_visit_hours_ok('{}'), public.dealer_visit_hours_ok('{"1": ["manana", "tarde"], "7": ["tarde"]}')],
          array[true, true], 'dealer_visit_hours_ok: closed, and two days');
select is(array[public.dealer_visit_hours_ok('{"8": ["manana"]}'), public.dealer_visit_hours_ok('{"1": ["noche"]}'),
                public.dealer_visit_hours_ok('{"1": []}'), public.dealer_visit_hours_ok('{"1": ["manana", "manana"]}'),
                public.dealer_visit_hours_ok('{"1": "manana"}'), public.dealer_visit_hours_ok('[]'),
                public.dealer_visit_hours_ok(null), public.dealer_visit_hours_ok('{"1": [1]}')],
          array[false, false, false, false, false, false, false, false],
          '... a day 8, a slot off the list, an empty day, a repeat, a string, an array, null, a number: not ok');
select is(array[public.dealer_visit_open('{"1": ["manana"]}', current_setting('vt.monday')::date, 'manana'),
                public.dealer_visit_open('{"1": ["manana"]}', current_setting('vt.monday')::date, 'tarde'),
                public.dealer_visit_open('{"1": ["manana"]}', current_setting('vt.tuesday')::date, 'manana')],
          array[true, false, false], 'dealer_visit_open: by ISO weekday and slot');

select is((select value -> 'visits_enabled' from public.app_config where key = 'dealer_program'), 'false'::jsonb,
          'app_config.dealer_program gets visits_enabled false');
select is(public.dealer_program() -> 'visits_enabled', 'false'::jsonb, 'dealer_program(): visits_enabled off by default');
update public.app_config set value = value || '{"visits_enabled": "true"}' where key = 'dealer_program';
select is(public.dealer_program() -> 'visits_enabled', 'false'::jsonb, '... a string is not a boolean: off');
update public.app_config set value = value || '{"visits_enabled": true}' where key = 'dealer_program';
select is(public.dealer_program() -> 'visits_enabled', 'true'::jsonb, '... true turns it on');
update public.app_config set value = value || '{"enabled": true, "channel_enabled": true, "visits_enabled": false}'
 where key = 'dealer_program';

-- ================================================================ 2. the agencies and the cars
set local role authenticated;
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-00000000000a", "role": "authenticated"}';
select lives_ok($$select public.create_dealer('Visitas A', 'Quilmes', -34.72, -58.25, null, '+54 9 11 2233-4455')$$, 'dealer A');
reset role;
set local role authenticated;
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-00000000000b", "role": "authenticated"}';
select lives_ok($$select public.create_dealer('Visitas B', 'Quilmes', -34.72, -58.25)$$, 'dealer B');
reset role;
update public.dealers set approved_at = now(), address_text = 'Av. Calchaquí 1200' where name in ('Visitas A', 'Visitas B');
do $d$ begin
  perform set_config('vt.dealer_a', (select id::text from public.dealers where name = 'Visitas A'), true);
  perform set_config('vt.dealer_b', (select id::text from public.dealers where name = 'Visitas B'), true);
end $d$;

insert into public.listings (id, source, external_id, url, title, make, model, year, price, currency, price_usd,
                             dealer_id, dealer_status, dealer_confirmed_at)
overriding system value values
  (9911, 'directo', 'VT-9911', 'https://example.test/vt-9911', 'Pgvisit Gol', 'Pgvisit', 'Gol', 2016, 9000, 'USD', 9000,
   current_setting('vt.dealer_a')::bigint, 'available', now()),
  (9912, 'directo', 'VT-9912', 'https://example.test/vt-9912', 'Pgvisit Gol dos', 'Pgvisit', 'Gol', 2017, 9500, 'USD', 9500,
   current_setting('vt.dealer_a')::bigint, 'available', now()),
  (9913, 'directo', 'VT-9913', 'https://example.test/vt-9913', 'Pgvisit Gol B', 'Pgvisit', 'Gol', 2016, 9000, 'USD', 9000,
   current_setting('vt.dealer_b')::bigint, 'available', now());

-- ================================================================ 3. dealer_set_visit_hours
set local role authenticated;
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-00000000000a", "role": "authenticated"}';
select throws_ok($$select public.dealer_set_visit_hours('{"1": ["manana"]}', null)$$, 'P0001', 'visits_off',
                 'with the switch off: visits_off');
reset role;
update public.app_config set value = value || '{"visits_enabled": true}' where key = 'dealer_program';

set local role authenticated;
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-000000000001", "role": "authenticated"}';
select throws_ok($$select public.dealer_set_visit_hours('{"1": ["manana"]}', null)$$, 'P0001', 'not_member', 'a buyer: not_member');
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-00000000000a", "role": "authenticated"}';
select throws_ok($$select public.dealer_set_visit_hours('{"8": ["manana"]}', null)$$, 'P0001', 'invalid_dealer:visit_hours',
                 'a day 8: invalid_dealer:visit_hours');
select throws_ok($$select public.dealer_set_visit_hours('{"1": ["noche"]}', null)$$, 'P0001', 'invalid_dealer:visit_hours',
                 'a slot off the list: invalid_dealer:visit_hours');
select throws_ok($$select public.dealer_set_visit_hours('[]', null)$$, 'P0001', 'invalid_dealer:visit_hours',
                 'not an object: invalid_dealer:visit_hours');
select throws_ok($$select public.dealer_set_visit_hours('{"1": ["manana"]}', 'x')$$, 'P0001', 'invalid_dealer:visit_hours_note',
                 'a one-letter note: invalid_dealer:visit_hours_note');
select is(public.dealer_set_visit_hours('{"1": ["tarde", "manana", "tarde"], "3": [], "6": ["manana"]}', '  9 a 13 y 16 a 20  '),
          '{"visit_hours": {"1": ["manana", "tarde"], "6": ["manana"]}, "visit_hours_note": "9 a 13 y 16 a 20"}'::jsonb,
          'slots once each in order, the empty day dropped, the note trimmed');
select is((select visit_hours from public.dealers where id = current_setting('vt.dealer_a')::bigint),
          '{"1": ["manana", "tarde"], "6": ["manana"]}'::jsonb, '... and stored');
reset role;

select throws_ok($$update public.dealers set visit_hours = '{"1": ["noche"]}' where name = 'Visitas B'$$, '23514', null,
                 'the table refuses bad hours');
select throws_ok($$update public.dealers set visit_hours_note = 'x' where name = 'Visitas B'$$, '23514', null,
                 '... and a one-letter note');

-- ================================================================ 4. switch off = nothing
update public.app_config set value = value || '{"visits_enabled": false}' where key = 'dealer_program';
set local role authenticated;
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-000000000001", "role": "authenticated"}';
select is(public.listing_dealer_card(9911) ?| array['visit_hours', 'can_request_visit', 'my_visit', 'visit_today'], false,
          'switch off: no visit key on the card');
select is((public.listing_dealer_card(9911) ->> 'can_request')::boolean, true, '... and the contact works as before');
select throws_ok(format($$select public.request_dealer_visit(9911, %L::date, 'manana', 'Ulises Paz', '11 5555-6666', true,
                   'Acepto que Ese Auto le pase mi nombre y mi teléfono a Visitas A para coordinar mi visita.')$$,
                   current_setting('vt.monday')),
                 'P0001', 'visits_off', 'request_dealer_visit: visits_off');
reset role;
update public.app_config set value = value || '{"visits_enabled": true}' where key = 'dealer_program';

-- ================================================================ 5. the card and the request
set local role authenticated;
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-000000000001", "role": "authenticated"}';
select is(public.listing_dealer_card(9911) -> 'visit_hours', '{"1": ["manana", "tarde"], "6": ["manana"]}'::jsonb,
          'switch on: the card carries A''s hours');
select is(public.listing_dealer_card(9911) ->> 'visit_hours_note', '9 a 13 y 16 a 20', '... its note');
select is((public.listing_dealer_card(9911) ->> 'visit_today')::date, public.dealer_visit_today(), '... and today in Argentina');
select is((public.listing_dealer_card(9911) ->> 'can_request_visit')::boolean, true, '... U can ask for a visit');
select is(public.listing_dealer_card(9911) -> 'my_visit', 'null'::jsonb, '... and has none yet');
select is((public.listing_dealer_card(9913) ->> 'can_request_visit')::boolean, false, 'B has no hours: no visit');

select throws_ok($$select public.request_dealer_visit(9911, public.dealer_visit_today(), 'manana', 'Ulises Paz', '11 5555-6666', true,
                   'Acepto que Ese Auto le pase mi nombre y mi teléfono a Visitas A para coordinar mi visita.')$$,
                 'P0001', 'invalid_visit:date', 'today: invalid_visit:date');
select throws_ok($$select public.request_dealer_visit(9911, public.dealer_visit_today() + 15, 'manana', 'Ulises Paz', '11 5555-6666', true,
                   'Acepto que Ese Auto le pase mi nombre y mi teléfono a Visitas A para coordinar mi visita.')$$,
                 'P0001', 'invalid_visit:date', '15 days ahead: invalid_visit:date');
select throws_ok(format($$select public.request_dealer_visit(9911, %L::date, 'noche', 'Ulises Paz', '11 5555-6666', true,
                   'Acepto que Ese Auto le pase mi nombre y mi teléfono a Visitas A para coordinar mi visita.')$$,
                   current_setting('vt.monday')),
                 'P0001', 'invalid_visit:slot', 'a slot off the list: invalid_visit:slot');
select throws_ok(format($$select public.request_dealer_visit(9911, %L::date, 'manana', 'Ulises Paz', '11 5555-6666', true,
                   'Acepto que Ese Auto le pase mi nombre y mi teléfono a Visitas A para coordinar mi visita.')$$,
                   current_setting('vt.tuesday')),
                 'P0001', 'invalid_visit:closed', 'a Tuesday (A is closed): invalid_visit:closed');
select throws_ok(format($$select public.request_dealer_visit(9913, %L::date, 'manana', 'Ulises Paz', '11 5555-6666', true,
                   'Acepto que Ese Auto le pase mi nombre y mi teléfono a Visitas B para coordinar mi visita.')$$,
                   current_setting('vt.monday')),
                 'P0001', 'invalid_visit:closed', 'B opens no day: invalid_visit:closed');
select throws_ok(format($$select public.request_dealer_visit(9911, %L::date, 'manana', 'Ulises Paz', '11 5555-6666', false,
                   'Acepto que Ese Auto le pase mi nombre y mi teléfono a Visitas A para coordinar mi visita.')$$,
                   current_setting('vt.monday')),
                 'P0001', 'consent_required', 'no consent: consent_required');

-- U asks for contact and for a visit on the same car: two rows, one of each kind.
select is((public.request_dealer_contact(9911, 'Ulises Paz', '11 5555-6666', null, true,
                   'Acepto que Ese Auto le pase mi nombre, mi teléfono y mi mensaje a Visitas A.') ->> 'created')::boolean,
          true, 'U asks to be contacted');
select is((public.request_dealer_visit(9911, current_setting('vt.monday')::date, 'tarde', 'Ulises Paz', '11 5555-6666', true,
                   'Acepto que Ese Auto le pase mi nombre y mi teléfono a Visitas A para coordinar mi visita.') ->> 'created')::boolean,
          true, '... and to go and see it on Monday afternoon: created');
select is((public.request_dealer_visit(9911, current_setting('vt.monday')::date, 'manana', 'Ulises Paz', '11 5555-6666', true,
                   'Acepto que Ese Auto le pase mi nombre y mi teléfono a Visitas A para coordinar mi visita.') ->> 'created')::boolean,
          false, 'asking again: the same visit back, created false');
select is((public.request_dealer_contact(9911, 'Ulises Paz', '11 5555-6666', null, true,
                   'Acepto que Ese Auto le pase mi nombre, mi teléfono y mi mensaje a Visitas A.') ->> 'created')::boolean,
          false, 'asking for contact again: the contact row, not the visit (created false)');
reset role;

do $d$ begin
  perform set_config('vt.u_contact', (select id::text from public.dealer_leads
                                       where listing_id = 9911 and kind = 'contacto' and buyer_user_id = 'd6000000-0000-0000-0000-000000000001'), true);
  perform set_config('vt.u_visit', (select id::text from public.dealer_leads
                                     where listing_id = 9911 and kind = 'visita' and buyer_user_id = 'd6000000-0000-0000-0000-000000000001'), true);
end $d$;
select is((select array[kind, visit_status, visit_slot, visit_date::text] from public.dealer_leads where id = current_setting('vt.u_visit')::bigint),
          array['visita', 'pedida', 'tarde', current_setting('vt.monday')], 'the visit row: kind, pedida, the slot and the day');
select is((select kind from public.dealer_leads where id = current_setting('vt.u_contact')::bigint), 'contacto',
          'the contact row is a contacto');
select throws_ok($$insert into public.dealer_leads (dealer_id, listing_id, buyer_user_id, buyer_name, buyer_phone, consent_text,
                                                    origin, kind, visit_date, visit_slot, visit_status)
                   select dealer_id, listing_id, buyer_user_id, buyer_name, buyer_phone, consent_text, origin, 'visita',
                          visit_date, visit_slot, 'pedida'
                     from public.dealer_leads where id = current_setting('vt.u_visit')::bigint$$,
                 '23505', null, 'a second visit «pedida» of U for the car is refused (dealer_leads_visit_asked_once_idx)');
select throws_ok($$update public.dealer_leads set visit_date = null where id = current_setting('vt.u_visit')::bigint$$,
                 '23514', null, 'a visit without its day is refused');
select throws_ok($$update public.dealer_leads set visit_slot = 'manana' where id = current_setting('vt.u_contact')::bigint$$,
                 '23514', null, 'a contact with a slot is refused');
select is((select props ?| array['name', 'phone', 'buyer_name', 'buyer_phone', 'visit_date'] from public.events
            where name = 'dealer_visit_requested' and user_id = 'd6000000-0000-0000-0000-000000000001'),
          false, 'dealer_visit_requested carries no name, phone or date');
select is((select props ->> 'slot' from public.events
            where name = 'dealer_visit_requested' and user_id = 'd6000000-0000-0000-0000-000000000001'),
          'tarde', '... it carries the slot');

set local role authenticated;
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-000000000001", "role": "authenticated"}';
select is((public.listing_dealer_card(9911) -> 'my_lead' ->> 'id')::bigint, current_setting('vt.u_contact')::bigint,
          'the card: my_lead is the contact request');
select is((public.listing_dealer_card(9911) -> 'my_visit' ->> 'id')::bigint, current_setting('vt.u_visit')::bigint,
          '... my_visit is the visit request');
select is((public.listing_dealer_card(9911) -> 'my_visit') - 'id' - 'created_at',
          jsonb_build_object('visit_status', 'pedida', 'visit_date', current_setting('vt.monday'), 'visit_slot', 'tarde',
                             'proposed_date', null, 'proposed_slot', null, 'attended', null,
                             'address', 'Av. Calchaquí 1200', 'locality', 'Quilmes'),
          '... with its day, slot, status and where to go');
select is(array[(public.listing_dealer_card(9911) ->> 'can_request')::boolean,
                (public.listing_dealer_card(9911) ->> 'can_request_visit')::boolean],
          array[false, false], '... and neither can be asked again');
select is(public.listing_dealer_card(9911) ->> 'whatsapp', '5491122334455', '... the agency''s WhatsApp shows');
reset role;

-- ================================================================ 6. the cap is shared
insert into public.dealer_leads (dealer_id, buyer_user_id, buyer_name, buyer_phone, consent_text, origin)
select current_setting('vt.dealer_a')::bigint, 'd6000000-0000-0000-0000-000000000002', 'Valeria Ruiz', '1144445555',
       'Acepto que Ese Auto le pase mi nombre, mi teléfono y mi mensaje a Visitas A.', 'ficha'
  from generate_series(1, 5);
set local role authenticated;
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-000000000002", "role": "authenticated"}';
select throws_ok(format($$select public.request_dealer_visit(9912, %L::date, 'manana', 'Valeria Ruiz', '11 4444-5555', true,
                   'Acepto que Ese Auto le pase mi nombre y mi teléfono a Visitas A para coordinar mi visita.')$$,
                   current_setting('vt.monday')),
                 'P0001', 'rate_limited', 'five contacts in 24 h: a visit is rate_limited too');
reset role;

-- ================================================================ 7. the agency answers, only its own
set local role authenticated;
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-00000000000b", "role": "authenticated"}';
select throws_ok(format($$select public.dealer_answer_visit(%s, 'confirmar')$$, current_setting('vt.u_visit')),
                 'P0001', 'visit_not_found', 'agency B cannot answer A''s visit');
select throws_ok(format($$select public.dealer_mark_visit(%s, true)$$, current_setting('vt.u_visit')),
                 'P0001', 'visit_not_found', '... nor mark it');
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-000000000001", "role": "authenticated"}';
select throws_ok(format($$select public.dealer_answer_visit(%s, 'confirmar')$$, current_setting('vt.u_visit')),
                 'P0001', 'not_member', 'the buyer cannot answer: not_member');
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-00000000000a", "role": "authenticated"}';
select throws_ok(format($$select public.dealer_answer_visit(%s, 'confirmar')$$, current_setting('vt.u_contact')),
                 'P0001', 'visit_not_found', 'a contact is not a visit: visit_not_found');
select throws_ok(format($$select public.dealer_answer_visit(%s, 'aceptar')$$, current_setting('vt.u_visit')),
                 'P0001', 'invalid_visit:action', 'an unknown action: invalid_visit:action');
select throws_ok(format($$select public.dealer_mark_visit(%s, true)$$, current_setting('vt.u_visit')),
                 'P0001', 'visit_not_yet', '«Vino» before the visit''s day: visit_not_yet');
select throws_ok(format($$select public.dealer_answer_visit(%s, 'proponer', %L::date, 'tarde')$$,
                        current_setting('vt.u_visit'), current_setting('vt.monday')),
                 'P0001', 'invalid_visit:same', 'proposing the same day and slot: invalid_visit:same');
select throws_ok(format($$select public.dealer_answer_visit(%s, 'proponer', public.dealer_visit_today() + 20, 'tarde')$$,
                        current_setting('vt.u_visit')),
                 'P0001', 'invalid_visit:date', 'proposing 20 days ahead: invalid_visit:date');
select is(public.dealer_answer_visit(current_setting('vt.u_visit')::bigint, 'proponer', current_setting('vt.tuesday')::date, 'manana')
            ->> 'visit_status', 'propuesta', 'A proposes Tuesday morning (any slot: its own agenda)');
reset role;
select is((select array[visit_status, proposed_date::text, proposed_slot, status, (visit_answered_at is not null)::text,
                        (buyer_notified_at is null)::text]
             from public.dealer_leads where id = current_setting('vt.u_visit')::bigint),
          array['propuesta', current_setting('vt.tuesday'), 'manana', 'contacted', 'true', 'true'],
          '... stored: the proposal, the lead contacted, the buyer to be emailed');

-- The buyer sees the proposal and takes it.
set local role authenticated;
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-000000000002", "role": "authenticated"}';
select throws_ok(format($$select public.accept_my_dealer_visit(%s)$$, current_setting('vt.u_visit')),
                 'P0001', 'visit_not_found', 'another buyer cannot take U''s proposal');
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-000000000001", "role": "authenticated"}';
select is(public.listing_dealer_card(9911) -> 'my_visit' ->> 'proposed_slot', 'manana', 'U sees the proposal on the card');
select is(public.accept_my_dealer_visit(current_setting('vt.u_visit')::bigint) ->> 'visit_status', 'confirmada',
          'U takes it: confirmada');
reset role;
select is((select array[visit_date::text, visit_slot, (proposed_date is null)::text, (visit_confirmed_at is not null)::text,
                        (buyer_notified_at is not null)::text]
             from public.dealer_leads where id = current_setting('vt.u_visit')::bigint),
          array[current_setting('vt.tuesday'), 'manana', 'true', 'true', 'true'],
          '... the visit moves to the proposal, counts as confirmed, and needs no email');

set local role authenticated;
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-00000000000a", "role": "authenticated"}';
select throws_ok(format($$select public.dealer_answer_visit(%s, 'confirmar')$$, current_setting('vt.u_visit')),
                 'P0001', 'visit_closed', 'a confirmed visit takes no other answer: visit_closed');
reset role;

-- «Vino» only from the visit's day on.
update public.dealer_leads set visit_date = public.dealer_visit_today() - 1 where id = current_setting('vt.u_visit')::bigint;
set local role authenticated;
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-00000000000a", "role": "authenticated"}';
select throws_ok(format($$select public.dealer_mark_visit(%s, null)$$, current_setting('vt.u_visit')),
                 'P0001', 'invalid_visit:attended', 'a null mark: invalid_visit:attended');
select is(public.dealer_mark_visit(current_setting('vt.u_visit')::bigint, true) ->> 'attended', 'true',
          'the day after: «Vino» is saved');
select is((select attended from public.dealer_leads where id = current_setting('vt.u_visit')::bigint), true, '... and the agency reads it');
select throws_ok($$select buyer_notified_at from public.dealer_leads$$, '42501', null,
                 'the agency does not read buyer_notified_at');
reset role;

-- ================================================================ 8. the buyer cancels and asks again
set local role authenticated;
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-000000000003", "role": "authenticated"}';
select is((public.request_dealer_visit(9912, current_setting('vt.monday')::date, 'manana', 'Walter Sosa', '11 3333-4444', true,
                   'Acepto que Ese Auto le pase mi nombre y mi teléfono a Visitas A para coordinar mi visita.') ->> 'created')::boolean,
          true, 'W asks for Monday morning on the other car');
do $d$ begin
  perform set_config('vt.w_visit', (select (public.listing_dealer_card(9912) -> 'my_visit' ->> 'id')), true);
end $d$;
select is(public.cancel_my_dealer_visit(current_setting('vt.w_visit')::bigint) ->> 'visit_status', 'cancelada', 'W cancels it');
select is(public.cancel_my_dealer_visit(current_setting('vt.w_visit')::bigint) ->> 'visit_status', 'cancelada', '... twice is fine');
select is((public.listing_dealer_card(9912) ->> 'can_request_visit')::boolean, true, '... and can ask again');
select is((public.request_dealer_visit(9912, current_setting('vt.monday')::date, 'tarde', 'Walter Sosa', '11 3333-4444', true,
                   'Acepto que Ese Auto le pase mi nombre y mi teléfono a Visitas A para coordinar mi visita.') ->> 'lead_id'),
          current_setting('vt.w_visit'), 'the new request re-uses the cancelled row');
select is(public.listing_dealer_card(9912) -> 'my_visit' ->> 'visit_status', 'pedida', '... back to pedida');
reset role;
set local role authenticated;
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-00000000000a", "role": "authenticated"}';
select throws_ok(format($$select public.cancel_my_dealer_visit(%s)$$, current_setting('vt.w_visit')),
                 'P0001', 'visit_not_found', 'the agency cannot cancel the buyer''s visit');
select is(public.dealer_answer_visit(current_setting('vt.w_visit')::bigint, 'confirmar') ->> 'visit_status', 'confirmada',
          'A confirms W''s visit');

-- ================================================================ 9. the agency's month
select is(public.my_dealer_reach() -> 'visits', '{"requested": 2, "confirmed": 2, "attended": 1}'::jsonb,
          'my_dealer_reach: 2 visits asked, 2 confirmed, 1 came');
select is((public.my_dealer_reach() ->> 'leads')::integer, 8, '... and every visit is one of the 8 leads (1 contact + 5 of V + 2 visits)');
reset role;
select is(public.dealer_funnel(now() - interval '1 day', now() + interval '1 minute', current_setting('vt.dealer_a')::bigint)
            - array['stock', 'visible', 'loaded', 'matched_cars', 'matched_searches', 'alerts', 'alerted_cars', 'people',
                    'contacted', 'reserved', 'sold', 'lost', 'still_new', 'sales_via_ese_auto', 'sales_elsewhere'],
          '{"leads": 8, "visits_requested": 2, "visits_confirmed": 2, "visits_attended": 1}'::jsonb,
          'dealer_funnel: the visits on top of the leads');

-- ================================================================ 9b. asking again never rewrites an answered visit
-- W's visit (confirmed by A) passes unmarked; it was asked a minute ago (now() is fixed in this transaction).
update public.dealer_leads set visit_date = public.dealer_visit_today() - 1, created_at = created_at - interval '1 minute'
 where id = current_setting('vt.w_visit')::bigint;
do $d$ begin
  perform set_config('vt.w_created', (select created_at::text from public.dealer_leads where id = current_setting('vt.w_visit')::bigint), true);
end $d$;
set local role authenticated;
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-000000000003", "role": "authenticated"}';
select is((public.listing_dealer_card(9912) ->> 'can_request_visit')::boolean, true, 'W''s confirmed visit passed unmarked: W can ask again');
select isnt((public.request_dealer_visit(9912, current_setting('vt.monday')::date, 'manana', 'Walter Sosa', '11 3333-4444', true,
                   'Acepto que Ese Auto le pase mi nombre y mi teléfono a Visitas A para coordinar mi visita.') ->> 'lead_id'),
            current_setting('vt.w_visit'), '... the new request is a new row, not the confirmed one');
do $d$ begin
  perform set_config('vt.w_visit2', (select (public.listing_dealer_card(9912) -> 'my_visit' ->> 'id')), true);
end $d$;
select is(array[public.listing_dealer_card(9912) -> 'my_visit' ->> 'visit_status', public.listing_dealer_card(9912) -> 'my_visit' ->> 'visit_slot'],
          array['pedida', 'manana'], '... the card shows the most recent visit');
reset role;
select isnt(current_setting('vt.w_visit2'), current_setting('vt.w_visit'), '... and it is the new one');
select is((select array[visit_status, created_at::text, (visit_confirmed_at is not null)::text]
             from public.dealer_leads where id = current_setting('vt.w_visit')::bigint),
          array['confirmada', current_setting('vt.w_created'), 'true'],
          'the old visit keeps its status, its created_at and its confirmation');
set local role authenticated;
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-00000000000a", "role": "authenticated"}';
select is(public.my_dealer_reach() -> 'visits', '{"requested": 3, "confirmed": 2, "attended": 1}'::jsonb,
          'my_dealer_reach: one more asked, the 2 confirmed stay');
reset role;
select is(public.dealer_funnel(now() - interval '1 day', now() + interval '1 minute', current_setting('vt.dealer_a')::bigint)
            -> 'visits_confirmed', '2'::jsonb, 'dealer_funnel: visits_confirmed stays 2');

-- A cancelled visit the agency never answered is still re-used, as before.
set local role authenticated;
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-000000000003", "role": "authenticated"}';
select is((public.request_dealer_visit(9912, current_setting('vt.monday')::date, 'manana', 'Walter Sosa', '11 3333-4444', true,
                   'Acepto que Ese Auto le pase mi nombre y mi teléfono a Visitas A para coordinar mi visita.') ->> 'created')::boolean,
          false, 'while the new visit is asked, asking again returns it (created false)');
select is(public.cancel_my_dealer_visit(current_setting('vt.w_visit2')::bigint) ->> 'visit_status', 'cancelada', 'W cancels the new one');
select is((public.request_dealer_visit(9912, current_setting('vt.monday')::date, 'tarde', 'Walter Sosa', '11 3333-4444', true,
                   'Acepto que Ese Auto le pase mi nombre y mi teléfono a Visitas A para coordinar mi visita.') ->> 'lead_id'),
          current_setting('vt.w_visit2'), '... unanswered and cancelled: the next request re-uses it');
reset role;
-- Confirmed and then cancelled by the buyer: answered, so it stays as it was.
set local role authenticated;
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-00000000000a", "role": "authenticated"}';
select is(public.dealer_answer_visit(current_setting('vt.w_visit2')::bigint, 'confirmar') ->> 'visit_status', 'confirmada', 'A confirms it');
set local request.jwt.claims = '{"sub": "d6000000-0000-0000-0000-000000000003", "role": "authenticated"}';
select is(public.cancel_my_dealer_visit(current_setting('vt.w_visit2')::bigint) ->> 'visit_status', 'cancelada', 'W cancels it after the confirmation');
select isnt((public.request_dealer_visit(9912, current_setting('vt.monday')::date, 'tarde', 'Walter Sosa', '11 3333-4444', true,
                   'Acepto que Ese Auto le pase mi nombre y mi teléfono a Visitas A para coordinar mi visita.') ->> 'lead_id'),
            current_setting('vt.w_visit2'), '... asking again makes a new row');
reset role;
select is((select (visit_confirmed_at is not null) from public.dealer_leads where id = current_setting('vt.w_visit2')::bigint), true,
          '... the cancelled one keeps its confirmation');
select is((select count(*)::integer from public.dealer_leads
            where kind = 'visita' and buyer_user_id = 'd6000000-0000-0000-0000-000000000003' and listing_id = 9912),
          3, 'W keeps the history: 3 visits to the car');
select is((select count(*)::integer from public.dealer_leads where kind = 'visita' and visit_confirmed_at is not null
              and dealer_id = current_setting('vt.dealer_a')::bigint),
          3, '... and the 3 confirmations of A all count');

-- ================================================================ 10. privileges
select is(has_function_privilege('anon', 'public.request_dealer_visit(bigint,date,text,text,text,boolean,text,bigint,text[])', 'execute')
          or has_function_privilege('anon', 'public.dealer_answer_visit(bigint,text,date,text)', 'execute')
          or has_function_privilege('anon', 'public.dealer_mark_visit(bigint,boolean)', 'execute')
          or has_function_privilege('anon', 'public.dealer_set_visit_hours(jsonb,text)', 'execute')
          or has_function_privilege('anon', 'public.cancel_my_dealer_visit(bigint)', 'execute')
          or has_function_privilege('anon', 'public.accept_my_dealer_visit(bigint)', 'execute'),
          false, 'anon runs none of the visit RPCs');
select is(has_function_privilege('authenticated', 'public.dealer_visit_json(public.dealer_leads)', 'execute'), false,
          'dealer_visit_json is internal');
select is((select count(*)::integer from pg_proc where proname = 'request_dealer_contact' and pronamespace = 'public'::regnamespace),
          1, 'still one request_dealer_contact');

select * from finish();
rollback;
