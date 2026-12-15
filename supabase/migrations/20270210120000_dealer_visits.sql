-- Agencias AG-02: pedir una visita para ver el auto (docs/BACKLOG_AGENCIAS.md).
--
-- La agencia carga qué días atiende (mañana y/o tarde) y una aclaración de horario; en la ficha de
-- cada auto suyo aparece «Quiero ir a verlo» junto a «Quiero que me contacten». El comprador elige un
-- día abierto de los próximos 14 y una franja, deja nombre, teléfono y consentimiento, y la agencia
-- confirma o propone otro horario desde /agencia/consultas. Es un pedido de turno, no un turno
-- confirmado al instante: la agencia sigue en control de su agenda. Sin calendarios externos.
--
-- Requires 20270209120000_dealer_services.sql (AG-01: request_dealer_contact with p_interests,
-- listing_dealer_card with services).
--
-- What it adds (all of it invisible to buyers until dealer_program.visits_enabled is true, which
-- also needs enabled and channel_enabled):
-- * dealer_visit_slots() ('manana', 'tarde'), dealer_visit_hours_ok(jsonb) (an object of ISO days
--   '1'..'7' to one or two distinct slots; a closed day is absent), dealer_visit_today() (today in
--   Argentina) and dealer_visit_open(hours, date, slot).
-- * dealers.visit_hours jsonb (default '{}': no visits) and dealers.visit_hours_note (null or
--   2-120 chars, the real hours in the agency's words: «9 a 13 y 16 a 20»), saved with
--   dealer_set_visit_hours(p_hours, p_note) (members only; visits_off with the switch off).
-- * A visit is a dealer_lead with kind = 'visita' (every existing row is a 'contacto'), visit_date,
--   visit_slot, visit_status (pedida → confirmada | propuesta → confirmada | cancelada),
--   proposed_date / proposed_slot (only while 'propuesta'), attended (null = not marked),
--   visit_confirmed_at (the first time it was confirmed, for the metric), visit_answered_at (the
--   agency's last answer) and buyer_notified_at (the buyer was emailed that answer, or no longer
--   needs it). dealer_leads_visit_check keeps those columns on visits only, and always there.
-- * The unique (buyer_user_id, listing_id) becomes two partial unique indexes: one contact request
--   per buyer and car (kind = 'contacto'), and at most one visit 'pedida' per buyer and car. A buyer
--   keeps the history of their visits to a car: at most one is live (dealer_visit_live(): pedida,
--   propuesta or confirmada, not marked, its day — the proposed one while 'propuesta' — not past;
--   request_dealer_visit() keeps it so under the buyer's advisory lock) and the card shows the most
--   recent one. When the buyer asks again and the last visit is not live:
--   - the agency never answered it (cancelled before an answer, or its day passed while 'pedida'):
--     that row is re-used (the same request asked again; its created_at moves to now, so it counts
--     in the month it was asked for and goes back to the top of the inbox);
--   - the agency answered it (confirmed, proposed, or it was marked «Vino» / «No vino»): a new row.
--     The old one keeps its created_at, visit_confirmed_at and attended, so visits_confirmed and
--     visits_attended (dealer_funnel, my_dealer_reach, /admin) never lose it. Re-using it would have
--     erased a confirmed visit from the metric and moved the request to another month.
-- * Every reader of dealer_leads that assumed one row per (buyer, car), reviewed:
--   - listing_dealer_card(): my_lead is the contact request only; new my_visit (the most recent visit:
--     date, slot, status,
--     proposal, address), can_request_visit, visit_hours, visit_hours_note and visit_today, all
--     absent with the switch off. whatsapp shows with either request.
--   - request_dealer_contact(): same body as AG-01, its «already asked» lookup now reads kind =
--     'contacto' (it could pick the visit row). Same signature (create or replace).
--   - my_dealer().leads_new, dealer_set_lead_status, dealer_declare_sale, the inbox and the
--     agency's lead email read by lead id or by dealer: a visit is one more lead there, unchanged.
--   - dealer_funnel() / admin_dealer_funnel() / my_dealer_reach(): a visit COUNTS AS A LEAD
--     (leads, contacted, reserved, sold, still_new as before), plus visits_requested,
--     visits_confirmed (visit_confirmed_at set: the agency confirmed or the buyer took its
--     proposal) and visits_attended (marked «Vino»), by created_at like the leads. my_dealer_reach()
--     gets "visits": {requested, confirmed, attended} for the agency's month.
-- * request_dealer_visit(p_listing_id, p_date, p_slot, p_name, p_phone, p_consent, p_consent_text,
--   p_notification_id, p_interests): request_dealer_contact's checks, the same advisory lock and
--   the same cap (5 requests of either kind per buyer in 24 h), plus the switch, a date from
--   tomorrow to 14 days ahead (Argentina) on a day and slot the agency is open. Event
--   dealer_visit_requested with ids, slot and days ahead: no name or phone.
-- * dealer_answer_visit(p_lead_id, p_action 'confirmar' | 'proponer', p_date, p_slot) and
--   dealer_mark_visit(p_lead_id, p_attended) for the agency (dealer_require_member(), its own
--   leads only); «Vino» / «No vino» from the visit's day on, never before. Answering moves a
--   'new' lead to 'contacted'. accept_my_dealer_visit(p_lead_id) and cancel_my_dealer_visit(p_lead_id)
--   for the buyer (their own visit only).
-- * dealer_program() with visits_enabled (boolean, default false), sanitized like the others;
--   twins in web/lib/dealer-program.ts, worker/intelligence/config.py and /admin/config. The
--   app_config row gets the key with false when it lacks it.
-- * The worker (pipeline/dealers.py, channel and visits_enabled on): the agency's new-requests
--   email says how many are visits and for which day (never the buyer's data); a new email to the
--   buyer when the agency confirms or proposes, marked in buyer_notified_at.
--
-- Production notes: the new columns have constant defaults or none (metadata only); the check
-- constraints and the new unique indexes scan dealer_leads (0 rows on 2026-11-27), each under a short
-- ACCESS EXCLUSIVE lock, lock_timeout 5s. Swapping the unique on dealer_leads takes that lock too:
-- request_dealer_contact waits at most those seconds. No FK to `listings` and no column of
-- `listings`: the worker does not need to be stopped. The worker reads the new lead columns as
-- to_jsonb(k) ->> '...', so it runs before and after this migration; the buyer email checks that
-- request_dealer_visit exists. Apply by hand (transaction + insert of the exact version), with
-- Juan's OK. Nothing is applied from this branch.
--
-- Rollback (in this order):
-- 1. `delete from public.dealer_leads where kind = 'visita'` (the visits go: the old unique cannot
--    hold a contact and a visit of the same buyer and car, nor two visits).
-- 2. drop function public.request_dealer_visit(bigint, date, text, text, text, boolean, text, bigint, text[]),
--    public.dealer_answer_visit(bigint, text, date, text), public.dealer_mark_visit(bigint, boolean),
--    public.accept_my_dealer_visit(bigint), public.cancel_my_dealer_visit(bigint),
--    public.dealer_set_visit_hours(jsonb, text), public.dealer_visit_json(public.dealer_leads).
-- 3. Re-apply listing_dealer_card() and request_dealer_contact() of 20270209120000_dealer_services.sql,
--    dealer_program() of the same file, and dealer_funnel() and my_dealer_reach() of
--    20261230120000_dealer_funnel.sql.
-- 4. `drop index public.dealer_leads_contact_once_idx, public.dealer_leads_visit_asked_once_idx`;
--    `alter table public.dealer_leads add constraint dealer_leads_buyer_user_id_listing_id_key
--    unique (buyer_user_id, listing_id)`;
--    `drop index public.dealer_leads_buyer_unnotified_idx`; `alter table public.dealer_leads drop
--    constraint dealer_leads_visit_check, drop column buyer_notified_at, drop column visit_answered_at,
--    drop column visit_confirmed_at, drop column attended, drop column proposed_slot, drop column
--    proposed_date, drop column visit_status, drop column visit_slot, drop column visit_date, drop
--    column kind`; `alter table public.dealers drop column visit_hours, drop column visit_hours_note`.
-- 5. drop function public.dealer_visit_live(text, date, date, boolean), public.dealer_visit_open(jsonb, date, text), public.dealer_visit_today(),
--    public.dealer_visit_hours_ok(jsonb), public.dealer_visit_slots();
--    `update public.app_config set value = value - 'visits_enabled' where key = 'dealer_program'`.

set local lock_timeout = '5s';

-- ---------------------------------------------------------------------------
-- 1. Slots, opening hours, today
-- ---------------------------------------------------------------------------

create function public.dealer_visit_slots() returns text[]
language sql immutable parallel safe set search_path = '' as $$
  select array['manana', 'tarde']::text[]
$$;

-- An object of ISO weekdays ('1' Monday .. '7' Sunday) to one or two distinct slots. '{}' = closed.
-- CASE keeps the order: nothing is unpacked before its type is known.
create function public.dealer_visit_hours_ok(p jsonb) returns boolean
language sql immutable parallel safe set search_path = '' as $$
  select case
           when p is null or jsonb_typeof(p) <> 'object' then false
           else not exists (
             select 1 from jsonb_each(p) e
              where case
                      when e.key !~ '^[1-7]$' or jsonb_typeof(e.value) <> 'array' then true
                      when jsonb_array_length(e.value) not between 1 and 2 then true
                      when exists (select 1 from jsonb_array_elements(e.value) s
                                    where jsonb_typeof(s) <> 'string'
                                       or not (s #>> '{}') = any (public.dealer_visit_slots())) then true
                      else (select count(distinct s) from jsonb_array_elements(e.value) s) <> jsonb_array_length(e.value)
                    end)
         end
$$;

-- The day in Argentina: the 14-day window and «only from the visit's day on» use it.
create function public.dealer_visit_today() returns date
language sql stable parallel safe set search_path = '' as $$
  select (now() at time zone 'America/Argentina/Buenos_Aires')::date
$$;

-- Whether the agency is open on that date (its ISO weekday) and slot.
create function public.dealer_visit_open(p_hours jsonb, p_date date, p_slot text) returns boolean
language sql immutable parallel safe set search_path = '' as $$
  select coalesce(p_date is not null and p_slot is not null
                  and jsonb_typeof(p_hours -> extract(isodow from p_date)::integer::text) = 'array'
                  and (p_hours -> extract(isodow from p_date)::integer::text) ? p_slot, false)
$$;

grant execute on function public.dealer_visit_slots(), public.dealer_visit_hours_ok(jsonb),
  public.dealer_visit_today(), public.dealer_visit_open(jsonb, date, text)
  to anon, authenticated, service_role;

-- ---------------------------------------------------------------------------
-- 2. Columns
-- ---------------------------------------------------------------------------

alter table public.dealers
  add column visit_hours jsonb not null default '{}'::jsonb
    constraint dealers_visit_hours_check check (public.dealer_visit_hours_ok(visit_hours)),
  add column visit_hours_note text
    constraint dealers_visit_hours_note_check check (visit_hours_note is null or char_length(visit_hours_note) between 2 and 120);
comment on column public.dealers.visit_hours is
  'AG-02: the days and slots the agency takes visits, {"<ISO weekday 1-7>": ["manana", "tarde"]}; a closed day is '
  'absent, ''{}'' takes none. Written by dealer_set_visit_hours().';
comment on column public.dealers.visit_hours_note is
  'AG-02: the real hours in the agency''s words (2-120 chars), e.g. «9 a 13 y 16 a 20». Shown as typed.';

alter table public.dealer_leads
  add column kind text not null default 'contacto'
    constraint dealer_leads_kind_check check (kind in ('contacto', 'visita')),
  add column visit_date date,
  add column visit_slot text constraint dealer_leads_visit_slot_check check (visit_slot in ('manana', 'tarde')),
  add column visit_status text
    constraint dealer_leads_visit_status_check check (visit_status in ('pedida', 'confirmada', 'propuesta', 'cancelada')),
  add column proposed_date date,
  add column proposed_slot text constraint dealer_leads_proposed_slot_check check (proposed_slot in ('manana', 'tarde')),
  add column attended boolean,
  add column visit_confirmed_at timestamptz,
  add column visit_answered_at timestamptz,
  add column buyer_notified_at timestamptz,
  add constraint dealer_leads_visit_check check (
    case when kind = 'visita'
         then visit_date is not null and visit_slot is not null and visit_status is not null
              and (proposed_date is null) = (proposed_slot is null)
              and (visit_status = 'propuesta') = (proposed_date is not null)
         else visit_date is null and visit_slot is null and visit_status is null and proposed_date is null
              and proposed_slot is null and attended is null and visit_confirmed_at is null
              and visit_answered_at is null and buyer_notified_at is null
    end);
comment on column public.dealer_leads.kind is
  'AG-02: ''contacto'' (Quiero que me contacten) or ''visita'' (Quiero ir a verlo). One contact per buyer and car; visits keep their history.';
comment on column public.dealer_leads.visit_status is
  'AG-02: pedida (the buyer asked), confirmada (the agency confirmed, or the buyer took its proposal), propuesta '
  '(the agency proposed proposed_date/proposed_slot), cancelada (the buyer cancelled).';
comment on column public.dealer_leads.attended is
  'AG-02: the agency''s «Vino» (true) / «No vino» (false), from the visit''s day on; null = not marked.';
comment on column public.dealer_leads.buyer_notified_at is
  'AG-02: the buyer got the email of the agency''s last answer (or no longer needs it: they took the proposal or '
  'cancelled). Cleared by every answer; set by the worker.';

-- One contact request per buyer and car, as before; visits keep their history (at most one 'pedida').
alter table public.dealer_leads drop constraint dealer_leads_buyer_user_id_listing_id_key;
create unique index dealer_leads_contact_once_idx on public.dealer_leads (buyer_user_id, listing_id)
  where kind = 'contacto';
create unique index dealer_leads_visit_asked_once_idx on public.dealer_leads (buyer_user_id, listing_id)
  where kind = 'visita' and visit_status = 'pedida';

-- The worker's «tell the buyer» queue.
create index dealer_leads_buyer_unnotified_idx on public.dealer_leads (id)
  where visit_answered_at is not null and buyer_notified_at is null;

-- The agency reads its visits like the rest of the lead (never buyer_user_id, consent_text,
-- notification_id, visit_answered_at or buyer_notified_at).
grant select (kind, visit_date, visit_slot, visit_status, proposed_date, proposed_slot, attended, visit_confirmed_at)
  on public.dealer_leads to authenticated;

-- ---------------------------------------------------------------------------
-- 3. Switch
-- ---------------------------------------------------------------------------

create or replace function public.dealer_program() returns jsonb
language sql stable security definer set search_path = '' as $$
  with raw as (
    select coalesce((select c.value from public.app_config c where c.key = 'dealer_program'), '{}'::jsonb) as v
  ), typed as (
    select case when jsonb_typeof(raw.v -> 'enabled') = 'boolean' then (raw.v ->> 'enabled')::boolean
                else false end as enabled,
           case when jsonb_typeof(raw.v -> 'channel_enabled') = 'boolean' then (raw.v ->> 'channel_enabled')::boolean
                else false end as channel_enabled,
           case when jsonb_typeof(raw.v -> 'manual_confirm_days') = 'number'
                then public.dealer_json_int(raw.v -> 'manual_confirm_days') end as days,
           case when jsonb_typeof(raw.v -> 'demand_min_count') = 'number'
                then public.dealer_json_int(raw.v -> 'demand_min_count') end as min_count,
           case when jsonb_typeof(raw.v -> 'alerts_enabled') = 'boolean' then (raw.v ->> 'alerts_enabled')::boolean
                else false end as alerts_enabled,
           case when jsonb_typeof(raw.v -> 'alerts_every_hours') = 'number'
                then public.dealer_json_int(raw.v -> 'alerts_every_hours') end as every_hours,
           case when jsonb_typeof(raw.v -> 'photo_import_enabled') = 'boolean'
                then (raw.v ->> 'photo_import_enabled')::boolean else false end as photo_enabled,
           case when jsonb_typeof(raw.v -> 'photo_import_daily_limit') = 'number'
                then public.dealer_json_int(raw.v -> 'photo_import_daily_limit') end as photo_limit,
           case when jsonb_typeof(raw.v -> 'services_enabled') = 'boolean'
                then (raw.v ->> 'services_enabled')::boolean else false end as services_enabled,
           case when jsonb_typeof(raw.v -> 'visits_enabled') = 'boolean'
                then (raw.v ->> 'visits_enabled')::boolean else false end as visits_enabled
      from raw
  )
  select jsonb_build_object(
           'enabled', t.enabled,
           'channel_enabled', t.channel_enabled,
           'manual_confirm_days', case when t.days between 1 and 60 then t.days else 7 end,
           'demand_min_count', case when t.min_count between 3 and 50 then t.min_count else 3 end,
           'alerts_enabled', t.alerts_enabled,
           'alerts_every_hours', case when t.every_hours between 6 and 168 then t.every_hours else 24 end,
           'photo_import_enabled', t.photo_enabled,
           'photo_import_daily_limit', case when t.photo_limit between 1 and 50 then t.photo_limit else 5 end,
           'services_enabled', t.services_enabled,
           'visits_enabled', t.visits_enabled)
    from typed t
$$;

comment on function public.dealer_program() is
  'app_config.dealer_program sanitized: enabled, channel_enabled (booleans, default false), manual_confirm_days '
  '(1-60, default 7), demand_min_count (3-50, default 3), alerts_enabled (default false), alerts_every_hours '
  '(6-168, default 24), photo_import_enabled (default false), photo_import_daily_limit (1-50, default 5), '
  'services_enabled (default false: the agencies'' services on their cars and in the contact form), '
  'visits_enabled (default false: «Quiero ir a verlo», with enabled and channel_enabled).';

update public.app_config
   set value = '{"visits_enabled": false}'::jsonb || value
 where key = 'dealer_program' and jsonb_typeof(value) = 'object';

-- ---------------------------------------------------------------------------
-- 4. The agency saves its hours
-- ---------------------------------------------------------------------------

-- Days '1'..'7' (others refused), slots once each in the list's order, empty days dropped; the
-- note trimmed (blank = none). dealer_program_off, not_signed_in, not_member, visits_off,
-- invalid_dealer:visit_hours, invalid_dealer:visit_hours_note.
create function public.dealer_set_visit_hours(p_hours jsonb, p_note text default null) returns jsonb
language plpgsql volatile security definer set search_path = '' as $$
declare
  v_id    bigint := public.dealer_require_member();
  v_in    jsonb := coalesce(p_hours, '{}'::jsonb);
  v_hours jsonb := '{}'::jsonb;
  v_note  text := nullif(btrim(p_note), '');
  v_day   record;
  v_slots jsonb;
begin
  if not (public.dealer_program() ->> 'visits_enabled')::boolean then
    raise exception 'visits_off' using errcode = 'P0001';
  end if;
  if jsonb_typeof(v_in) <> 'object' then
    raise exception 'invalid_dealer:visit_hours' using errcode = 'P0001';
  end if;
  for v_day in select e.key, e.value from jsonb_each(v_in) e loop
    if v_day.key !~ '^[1-7]$' or jsonb_typeof(v_day.value) <> 'array'
       or exists (select 1 from jsonb_array_elements(v_day.value) s
                   where jsonb_typeof(s) <> 'string' or not (s #>> '{}') = any (public.dealer_visit_slots())) then
      raise exception 'invalid_dealer:visit_hours' using errcode = 'P0001';
    end if;
    select coalesce(jsonb_agg(x.slot order by array_position(public.dealer_visit_slots(), x.slot)), '[]'::jsonb)
      into v_slots
      from (select distinct s #>> '{}' as slot from jsonb_array_elements(v_day.value) s) x;
    if jsonb_array_length(v_slots) > 0 then
      v_hours := v_hours || jsonb_build_object(v_day.key, v_slots);
    end if;
  end loop;
  if v_note is not null and char_length(v_note) not between 2 and 120 then
    raise exception 'invalid_dealer:visit_hours_note' using errcode = 'P0001';
  end if;
  update public.dealers set visit_hours = v_hours, visit_hours_note = v_note where id = v_id;
  return jsonb_build_object('visit_hours', v_hours, 'visit_hours_note', v_note);
end $$;

revoke all on function public.dealer_set_visit_hours(jsonb, text) from public, anon, authenticated;
grant execute on function public.dealer_set_visit_hours(jsonb, text) to authenticated, service_role;

-- ---------------------------------------------------------------------------
-- 5. The listing page: the contact request, the visit request, the hours
-- ---------------------------------------------------------------------------

-- Whether a visit is still going on: asked, proposed or confirmed, not marked, and its day (the
-- proposed one while 'propuesta') not past. While it is, the buyer cannot ask for another.
create function public.dealer_visit_live(p_status text, p_date date, p_proposed date, p_attended boolean)
returns boolean
language sql stable parallel safe set search_path = '' as $$
  select p_status in ('pedida', 'propuesta', 'confirmada') and p_attended is null
         and coalesce(case when p_status = 'propuesta' then p_proposed end, p_date) >= public.dealer_visit_today()
$$;
grant execute on function public.dealer_visit_live(text, date, date, boolean) to anon, authenticated, service_role;

-- The body of 20270209120000 with my_lead = the contact request only, plus (switch on, badge,
-- not a member) the visit request and the agency's hours. Without the switch, as AG-01.
create or replace function public.listing_dealer_card(p_listing_id bigint) returns jsonb
language sql stable security definer set search_path = '' as $$
  with l as (
    select l.id, l.source, l.dealer_id, l.dealer_status, l.dealer_confirmed_at
      from public.listings l
     where l.id = p_listing_id and (l.dealer_id is not null or l.source = 'directo')
  ), x as (
    select l.*,
           (select auth.uid()) as uid,
           public.dealer_public_name(l.dealer_id) as pub,
           public.dealer_listing_hidden(l.source, l.dealer_id, l.dealer_status, l.dealer_confirmed_at) as hidden,
           l.dealer_id is not null and public.is_dealer_member(l.dealer_id) as member,
           coalesce((public.dealer_program() ->> 'visits_enabled')::boolean, false) as visits_on
      from l
  ), y as (
    select x.*,
           x.pub is not null and x.hidden is null as badge,
           (select jsonb_build_object('id', ld.id, 'created_at', ld.created_at, 'status', ld.status)
              from public.dealer_leads ld
             where ld.buyer_user_id = x.uid and ld.listing_id = x.id and ld.kind = 'contacto') as my_lead,
           (select ld from public.dealer_leads ld
             where x.visits_on and ld.buyer_user_id = x.uid and ld.listing_id = x.id and ld.kind = 'visita'
             order by ld.created_at desc, ld.id desc limit 1) as v
      from x
  ), z as (
    select y.*, d.visit_hours, d.visit_hours_note, d.address_text, d.locality_label, d.whatsapp as dealer_whatsapp
      from y left join public.dealers d on d.id = y.dealer_id
  )
  select jsonb_build_object(
           -- Nothing of an unlabeled listing to a non-member: not whose it is
           -- nor its internal state (agencias C2).
           'dealer_id', case when z.badge or z.member then z.dealer_id end,
           'dealer_name', case when z.badge then z.pub
                               when z.member then (select d.name from public.dealers d where d.id = z.dealer_id) end,
           'badge', z.badge,
           'is_directo', z.source = 'directo',
           'hidden_reason', case when z.member then z.hidden end,
           'confirmed_at', case when z.badge or z.member then z.dealer_confirmed_at end,
           'viewer_is_member', z.member,
           'can_request', z.badge and z.uid is not null and not z.member and z.my_lead is null,
           'my_lead', z.my_lead,
           'whatsapp', case when z.my_lead is not null or (z.v).id is not null then z.dealer_whatsapp end)
         -- AG-01: what the agency declares it offers. Absent with the switch off.
         || coalesce((select jsonb_build_object('services', to_jsonb(d.services), 'services_note', d.services_note)
                        from public.dealers d
                       where d.id = z.dealer_id and z.badge
                         and (public.dealer_program() ->> 'services_enabled')::boolean), '{}'::jsonb)
         -- AG-02: the visit. Absent with the switch off, without the badge and for the agency's members.
         || case when z.visits_on and z.badge and not z.member then
              jsonb_build_object(
                'visit_hours', z.visit_hours,
                'visit_hours_note', z.visit_hours_note,
                'visit_today', public.dealer_visit_today(),
                'can_request_visit', z.uid is not null and z.visit_hours <> '{}'::jsonb
                                     and ((z.v).id is null
                                          or not public.dealer_visit_live((z.v).visit_status, (z.v).visit_date,
                                                                          (z.v).proposed_date, (z.v).attended)),
                'my_visit', case when (z.v).id is not null then
                              jsonb_build_object('id', (z.v).id, 'created_at', (z.v).created_at,
                                                 'visit_status', (z.v).visit_status, 'visit_date', (z.v).visit_date,
                                                 'visit_slot', (z.v).visit_slot, 'proposed_date', (z.v).proposed_date,
                                                 'proposed_slot', (z.v).proposed_slot, 'attended', (z.v).attended,
                                                 'address', z.address_text, 'locality', z.locality_label) end)
            else '{}'::jsonb end
    from z
$$;

-- ---------------------------------------------------------------------------
-- 6. request_dealer_contact: the «already asked» lookup reads the contact row only
-- ---------------------------------------------------------------------------

-- The body of 20270209120000; only the lookup changes (and kind is spelled out in the insert).
create or replace function public.request_dealer_contact(p_listing_id bigint, p_name text, p_phone text, p_message text,
                                                         p_consent boolean, p_consent_text text,
                                                         p_notification_id bigint default null,
                                                         p_interests text[] default '{}')
returns jsonb
language plpgsql volatile security definer set search_path = '' as $$
declare
  v_uid       uuid := (select auth.uid());
  v_prog      jsonb := public.dealer_program();
  v_l         public.listings;
  v_dealer    public.dealers;
  v_name      text := btrim(p_name);
  v_phone     text := regexp_replace(coalesce(p_phone, ''), '\D', '', 'g');
  v_message   text := nullif(btrim(p_message), '');
  v_consent   text := btrim(p_consent_text);
  v_lead      public.dealer_leads;
  v_origin    text := 'ficha';
  v_vehicle   text;
  v_interests text[];
begin
  if not ((v_prog ->> 'enabled')::boolean and (v_prog ->> 'channel_enabled')::boolean) then
    raise exception 'dealer_program_off' using errcode = 'P0001';
  end if;
  if v_uid is null then
    raise exception 'not_signed_in' using errcode = 'P0001';
  end if;
  if p_consent is not true or v_consent is null or char_length(v_consent) not between 20 and 300 then
    raise exception 'consent_required' using errcode = 'P0001';
  end if;

  select l.* into v_l from public.listings l where l.id = p_listing_id;
  if v_l.id is null or v_l.dealer_id is null
     or public.dealer_public_name(v_l.dealer_id) is null
     or public.dealer_listing_hidden(v_l.source, v_l.dealer_id, v_l.dealer_status, v_l.dealer_confirmed_at) is not null
     or exists (select 1 from public.dealer_members m where m.dealer_id = v_l.dealer_id and m.user_id = v_uid) then
    raise exception 'contact_unavailable' using errcode = 'P0001';
  end if;
  select d.* into v_dealer from public.dealers d where d.id = v_l.dealer_id;
  v_vehicle := coalesce(nullif(concat_ws(' ', v_l.make, v_l.model, v_l.year::text), ''), v_l.title);

  if v_name is null or char_length(v_name) not between 2 and 80 then
    raise exception 'invalid_contact:name' using errcode = 'P0001';
  end if;
  if v_phone !~ '^[0-9]{8,15}$' then
    raise exception 'invalid_contact:phone' using errcode = 'P0001';
  end if;
  if v_message is not null and char_length(v_message) > 500 then
    raise exception 'invalid_contact:message' using errcode = 'P0001';
  end if;
  -- AG-01: only what this agency offers, and only while the services are shown at all.
  select coalesce(array_agg(s.code order by array_position(public.dealer_service_codes(), s.code)), '{}')
    into v_interests
    from (select distinct btrim(u) as code from unnest(coalesce(p_interests, '{}'::text[])) u
           where nullif(btrim(u), '') is not null) s;
  if cardinality(v_interests) > 0
     and (not (v_prog ->> 'services_enabled')::boolean
          or not v_interests <@ public.dealer_service_codes()
          or not v_interests <@ v_dealer.services) then
    raise exception 'invalid_contact:interests' using errcode = 'P0001';
  end if;

  -- One buyer at a time: the 24 h cap can't be raced (request_dealer_visit takes the same lock).
  perform pg_advisory_xact_lock(hashtext('public.request_dealer_contact'), hashtext(v_uid::text));

  select ld.* into v_lead from public.dealer_leads ld
   where ld.buyer_user_id = v_uid and ld.listing_id = p_listing_id and ld.kind = 'contacto';
  if v_lead.id is not null then
    return jsonb_build_object('lead_id', v_lead.id, 'created', false, 'dealer_name', v_dealer.name,
                              'whatsapp', v_dealer.whatsapp, 'vehicle', v_vehicle, 'created_at', v_lead.created_at);
  end if;

  -- Contacts and visits share the cap.
  if (select count(*) from public.dealer_leads ld
       where ld.buyer_user_id = v_uid and ld.created_at > now() - interval '24 hours') >= 5 then
    raise exception 'rate_limited' using errcode = 'P0001';
  end if;

  if p_notification_id is not null then
    select n.channel::text into v_origin
      from public.notifications n
     where n.id = p_notification_id and n.user_id = v_uid and n.listing_id = p_listing_id;
    if v_origin is null or v_origin not in ('email', 'telegram', 'web') then
      v_origin := 'ficha';
    end if;
  end if;

  insert into public.dealer_leads (dealer_id, item_id, listing_id, buyer_user_id, buyer_name, buyer_phone, message,
                                   consent_text, notification_id, origin, interests, kind)
  values (v_l.dealer_id,
          (select i.id from public.dealer_stock_items i where i.listing_id = p_listing_id),
          p_listing_id, v_uid, v_name, v_phone, v_message, v_consent,
          case when v_origin <> 'ficha' then p_notification_id end, v_origin, v_interests, 'contacto')
  returning * into v_lead;

  -- No name, phone or message in the event; the interests are codes of the list.
  insert into public.events (user_id, name, props)
  values (v_uid, 'dealer_lead_created',
          jsonb_build_object('lead_id', v_lead.id, 'dealer_id', v_lead.dealer_id, 'listing_id', p_listing_id,
                             'origin', v_origin, 'interests', to_jsonb(v_interests)));

  return jsonb_build_object('lead_id', v_lead.id, 'created', true, 'dealer_name', v_dealer.name,
                            'whatsapp', v_dealer.whatsapp, 'vehicle', v_vehicle, 'created_at', v_lead.created_at);
end $$;

-- ---------------------------------------------------------------------------
-- 7. The buyer asks for a visit
-- ---------------------------------------------------------------------------

-- What the listing page shows of a visit after an RPC (the same keys as my_visit in the card).
create function public.dealer_visit_json(p_lead public.dealer_leads) returns jsonb
language sql stable security definer set search_path = '' as $$
  select jsonb_build_object('id', p_lead.id, 'created_at', p_lead.created_at,
                            'visit_status', p_lead.visit_status, 'visit_date', p_lead.visit_date,
                            'visit_slot', p_lead.visit_slot, 'proposed_date', p_lead.proposed_date,
                            'proposed_slot', p_lead.proposed_slot, 'attended', p_lead.attended,
                            'address', d.address_text, 'locality', d.locality_label)
    from public.dealers d where d.id = p_lead.dealer_id
$$;
revoke all on function public.dealer_visit_json(public.dealer_leads) from public, anon, authenticated;
grant execute on function public.dealer_visit_json(public.dealer_leads) to service_role;

-- request_dealer_contact's checks (program, sign-in, consent, listing, name, phone, interests,
-- lock, cap, origin), plus: visits_off, invalid_visit:slot, invalid_visit:date (tomorrow to 14
-- days ahead, Argentina), invalid_visit:closed (a day or slot the agency does not open).
-- A visit already asked for this car comes back with created false; a cancelled one, or one whose
-- day passed without a mark, takes the new request.
create function public.request_dealer_visit(p_listing_id bigint, p_date date, p_slot text, p_name text, p_phone text,
                                            p_consent boolean, p_consent_text text,
                                            p_notification_id bigint default null,
                                            p_interests text[] default '{}')
returns jsonb
language plpgsql volatile security definer set search_path = '' as $$
declare
  v_uid       uuid := (select auth.uid());
  v_prog      jsonb := public.dealer_program();
  v_today     date := public.dealer_visit_today();
  v_l         public.listings;
  v_dealer    public.dealers;
  v_name      text := btrim(p_name);
  v_phone     text := regexp_replace(coalesce(p_phone, ''), '\D', '', 'g');
  v_consent   text := btrim(p_consent_text);
  v_slot      text := btrim(p_slot);
  v_lead      public.dealer_leads;
  v_origin    text := 'ficha';
  v_vehicle   text;
  v_interests text[];
  v_reuse     boolean := false;
begin
  if not ((v_prog ->> 'enabled')::boolean and (v_prog ->> 'channel_enabled')::boolean) then
    raise exception 'dealer_program_off' using errcode = 'P0001';
  end if;
  if not (v_prog ->> 'visits_enabled')::boolean then
    raise exception 'visits_off' using errcode = 'P0001';
  end if;
  if v_uid is null then
    raise exception 'not_signed_in' using errcode = 'P0001';
  end if;
  if p_consent is not true or v_consent is null or char_length(v_consent) not between 20 and 300 then
    raise exception 'consent_required' using errcode = 'P0001';
  end if;

  select l.* into v_l from public.listings l where l.id = p_listing_id;
  if v_l.id is null or v_l.dealer_id is null
     or public.dealer_public_name(v_l.dealer_id) is null
     or public.dealer_listing_hidden(v_l.source, v_l.dealer_id, v_l.dealer_status, v_l.dealer_confirmed_at) is not null
     or exists (select 1 from public.dealer_members m where m.dealer_id = v_l.dealer_id and m.user_id = v_uid) then
    raise exception 'contact_unavailable' using errcode = 'P0001';
  end if;
  select d.* into v_dealer from public.dealers d where d.id = v_l.dealer_id;
  v_vehicle := coalesce(nullif(concat_ws(' ', v_l.make, v_l.model, v_l.year::text), ''), v_l.title);

  if v_name is null or char_length(v_name) not between 2 and 80 then
    raise exception 'invalid_contact:name' using errcode = 'P0001';
  end if;
  if v_phone !~ '^[0-9]{8,15}$' then
    raise exception 'invalid_contact:phone' using errcode = 'P0001';
  end if;
  if v_slot is null or not v_slot = any (public.dealer_visit_slots()) then
    raise exception 'invalid_visit:slot' using errcode = 'P0001';
  end if;
  if p_date is null or p_date not between v_today + 1 and v_today + 14 then
    raise exception 'invalid_visit:date' using errcode = 'P0001';
  end if;
  if not public.dealer_visit_open(v_dealer.visit_hours, p_date, v_slot) then
    raise exception 'invalid_visit:closed' using errcode = 'P0001';
  end if;
  select coalesce(array_agg(s.code order by array_position(public.dealer_service_codes(), s.code)), '{}')
    into v_interests
    from (select distinct btrim(u) as code from unnest(coalesce(p_interests, '{}'::text[])) u
           where nullif(btrim(u), '') is not null) s;
  if cardinality(v_interests) > 0
     and (not (v_prog ->> 'services_enabled')::boolean
          or not v_interests <@ public.dealer_service_codes()
          or not v_interests <@ v_dealer.services) then
    raise exception 'invalid_contact:interests' using errcode = 'P0001';
  end if;

  -- The same lock as request_dealer_contact: both kinds share the 24 h cap.
  perform pg_advisory_xact_lock(hashtext('public.request_dealer_contact'), hashtext(v_uid::text));

  -- The buyer's last visit to this car. Live: it comes back. Never answered by the agency: the same
  -- request asked again, re-used. Answered (confirmed, proposed, marked): its history stays, a new row.
  select ld.* into v_lead from public.dealer_leads ld
   where ld.buyer_user_id = v_uid and ld.listing_id = p_listing_id and ld.kind = 'visita'
   order by ld.created_at desc, ld.id desc limit 1;
  if v_lead.id is not null then
    if public.dealer_visit_live(v_lead.visit_status, v_lead.visit_date, v_lead.proposed_date, v_lead.attended) then
      return jsonb_build_object('lead_id', v_lead.id, 'created', false, 'dealer_name', v_dealer.name,
                                'whatsapp', v_dealer.whatsapp, 'vehicle', v_vehicle, 'created_at', v_lead.created_at,
                                'visit', public.dealer_visit_json(v_lead));
    end if;
    v_reuse := v_lead.visit_answered_at is null and v_lead.visit_confirmed_at is null and v_lead.attended is null;
  end if;

  if (select count(*) from public.dealer_leads ld
       where ld.buyer_user_id = v_uid and ld.created_at > now() - interval '24 hours') >= 5 then
    raise exception 'rate_limited' using errcode = 'P0001';
  end if;

  if p_notification_id is not null then
    select n.channel::text into v_origin
      from public.notifications n
     where n.id = p_notification_id and n.user_id = v_uid and n.listing_id = p_listing_id;
    if v_origin is null or v_origin not in ('email', 'telegram', 'web') then
      v_origin := 'ficha';
    end if;
  end if;

  if v_reuse then
    update public.dealer_leads ld
       set buyer_name = v_name, buyer_phone = v_phone, consent_text = v_consent, consent_at = now(),
           notification_id = case when v_origin <> 'ficha' then p_notification_id end, origin = v_origin,
           interests = v_interests, visit_date = p_date, visit_slot = v_slot, visit_status = 'pedida',
           proposed_date = null, proposed_slot = null, attended = null, visit_confirmed_at = null,
           visit_answered_at = null, buyer_notified_at = null, dealer_notified_at = null, created_at = now()
     where ld.id = v_lead.id
    returning * into v_lead;
  else
    insert into public.dealer_leads (dealer_id, item_id, listing_id, buyer_user_id, buyer_name, buyer_phone, message,
                                     consent_text, notification_id, origin, interests, kind, visit_date, visit_slot,
                                     visit_status)
    values (v_l.dealer_id,
            (select i.id from public.dealer_stock_items i where i.listing_id = p_listing_id),
            p_listing_id, v_uid, v_name, v_phone, null, v_consent,
            case when v_origin <> 'ficha' then p_notification_id end, v_origin, v_interests, 'visita', p_date, v_slot,
            'pedida')
    returning * into v_lead;
  end if;

  -- Ids, the slot and how many days ahead: never the name or the phone.
  insert into public.events (user_id, name, props)
  values (v_uid, 'dealer_visit_requested',
          jsonb_build_object('lead_id', v_lead.id, 'dealer_id', v_lead.dealer_id, 'listing_id', p_listing_id,
                             'origin', v_origin, 'slot', v_slot, 'days_ahead', p_date - v_today,
                             'interests', to_jsonb(v_interests), 'again', v_reuse));

  return jsonb_build_object('lead_id', v_lead.id, 'created', true, 'dealer_name', v_dealer.name,
                            'whatsapp', v_dealer.whatsapp, 'vehicle', v_vehicle, 'created_at', v_lead.created_at,
                            'visit', public.dealer_visit_json(v_lead));
end $$;

revoke all on function public.request_dealer_visit(bigint, date, text, text, text, boolean, text, bigint, text[])
  from public, anon, authenticated;
grant execute on function public.request_dealer_visit(bigint, date, text, text, text, boolean, text, bigint, text[])
  to authenticated, service_role;

-- The buyer takes the agency's proposal: it becomes the confirmed visit (no email: they did it).
-- dealer_program_off, visits_off, not_signed_in, visit_not_found, visit_closed, visit_past.
create function public.accept_my_dealer_visit(p_lead_id bigint) returns jsonb
language plpgsql volatile security definer set search_path = '' as $$
declare
  v_uid  uuid := (select auth.uid());
  v_prog jsonb := public.dealer_program();
  v_lead public.dealer_leads;
begin
  if not ((v_prog ->> 'enabled')::boolean and (v_prog ->> 'channel_enabled')::boolean) then
    raise exception 'dealer_program_off' using errcode = 'P0001';
  end if;
  if not (v_prog ->> 'visits_enabled')::boolean then
    raise exception 'visits_off' using errcode = 'P0001';
  end if;
  if v_uid is null then
    raise exception 'not_signed_in' using errcode = 'P0001';
  end if;
  select ld.* into v_lead from public.dealer_leads ld
   where ld.id = p_lead_id and ld.buyer_user_id = v_uid and ld.kind = 'visita'
   for update;
  if v_lead.id is null then
    raise exception 'visit_not_found' using errcode = 'P0001';
  end if;
  if v_lead.visit_status <> 'propuesta' then
    raise exception 'visit_closed' using errcode = 'P0001';
  end if;
  if v_lead.proposed_date < public.dealer_visit_today() then
    raise exception 'visit_past' using errcode = 'P0001';
  end if;
  update public.dealer_leads ld
     set visit_date = ld.proposed_date, visit_slot = ld.proposed_slot, proposed_date = null, proposed_slot = null,
         visit_status = 'confirmada', visit_confirmed_at = coalesce(ld.visit_confirmed_at, now()),
         buyer_notified_at = now()
   where ld.id = v_lead.id
  returning * into v_lead;
  insert into public.events (user_id, name, props)
  values (v_uid, 'dealer_visit_accepted', jsonb_build_object('lead_id', v_lead.id, 'dealer_id', v_lead.dealer_id));
  return public.dealer_visit_json(v_lead);
end $$;

-- The buyer cancels their visit (any time before it was marked). No switch needed: taking back
-- one's own request is always allowed. not_signed_in, visit_not_found, visit_closed.
create function public.cancel_my_dealer_visit(p_lead_id bigint) returns jsonb
language plpgsql volatile security definer set search_path = '' as $$
declare
  v_uid  uuid := (select auth.uid());
  v_lead public.dealer_leads;
begin
  if v_uid is null then
    raise exception 'not_signed_in' using errcode = 'P0001';
  end if;
  select ld.* into v_lead from public.dealer_leads ld
   where ld.id = p_lead_id and ld.buyer_user_id = v_uid and ld.kind = 'visita'
   for update;
  if v_lead.id is null then
    raise exception 'visit_not_found' using errcode = 'P0001';
  end if;
  if v_lead.attended is not null then
    raise exception 'visit_closed' using errcode = 'P0001';
  end if;
  if v_lead.visit_status <> 'cancelada' then
    update public.dealer_leads ld
       set visit_status = 'cancelada', proposed_date = null, proposed_slot = null,
           buyer_notified_at = coalesce(ld.buyer_notified_at, now())
     where ld.id = v_lead.id
    returning * into v_lead;
    insert into public.events (user_id, name, props)
    values (v_uid, 'dealer_visit_cancelled', jsonb_build_object('lead_id', v_lead.id, 'dealer_id', v_lead.dealer_id));
  end if;
  return public.dealer_visit_json(v_lead);
end $$;

revoke all on function public.accept_my_dealer_visit(bigint), public.cancel_my_dealer_visit(bigint)
  from public, anon, authenticated;
grant execute on function public.accept_my_dealer_visit(bigint), public.cancel_my_dealer_visit(bigint)
  to authenticated, service_role;

-- ---------------------------------------------------------------------------
-- 8. The agency answers and marks
-- ---------------------------------------------------------------------------

-- 'confirmar' the buyer's day, or 'proponer' another (tomorrow to 14 days ahead; any slot: the
-- agency knows its own agenda). Only while 'pedida' or 'propuesta'. The buyer gets an email
-- (buyer_notified_at cleared). A 'new' lead becomes 'contacted'. dealer_program_off,
-- not_signed_in, not_member, visits_off, invalid_visit:action, visit_not_found, visit_closed,
-- visit_past, invalid_visit:slot, invalid_visit:date, invalid_visit:same.
create function public.dealer_answer_visit(p_lead_id bigint, p_action text, p_date date default null,
                                           p_slot text default null)
returns jsonb
language plpgsql volatile security definer set search_path = '' as $$
declare
  v_dealer bigint := public.dealer_require_member();
  v_today  date := public.dealer_visit_today();
  v_lead   public.dealer_leads;
begin
  if not (public.dealer_program() ->> 'visits_enabled')::boolean then
    raise exception 'visits_off' using errcode = 'P0001';
  end if;
  if p_action is null or p_action not in ('confirmar', 'proponer') then
    raise exception 'invalid_visit:action' using errcode = 'P0001';
  end if;
  select ld.* into v_lead from public.dealer_leads ld
   where ld.id = p_lead_id and ld.dealer_id = v_dealer and ld.kind = 'visita'
   for update;
  if v_lead.id is null then
    raise exception 'visit_not_found' using errcode = 'P0001';
  end if;
  if v_lead.visit_status not in ('pedida', 'propuesta') then
    raise exception 'visit_closed' using errcode = 'P0001';
  end if;

  if p_action = 'confirmar' then
    if v_lead.visit_date < v_today then
      raise exception 'visit_past' using errcode = 'P0001';
    end if;
    update public.dealer_leads ld
       set visit_status = 'confirmada', proposed_date = null, proposed_slot = null,
           visit_confirmed_at = coalesce(ld.visit_confirmed_at, now()), visit_answered_at = now(),
           buyer_notified_at = null,
           status = case when ld.status = 'new' then 'contacted' else ld.status end,
           status_changed_at = case when ld.status = 'new' then now() else ld.status_changed_at end
     where ld.id = v_lead.id
    returning * into v_lead;
  else
    if p_slot is null or not p_slot = any (public.dealer_visit_slots()) then
      raise exception 'invalid_visit:slot' using errcode = 'P0001';
    end if;
    if p_date is null or p_date not between v_today + 1 and v_today + 14 then
      raise exception 'invalid_visit:date' using errcode = 'P0001';
    end if;
    if p_date = v_lead.visit_date and p_slot = v_lead.visit_slot then
      raise exception 'invalid_visit:same' using errcode = 'P0001';
    end if;
    update public.dealer_leads ld
       set visit_status = 'propuesta', proposed_date = p_date, proposed_slot = p_slot,
           visit_answered_at = now(), buyer_notified_at = null,
           status = case when ld.status = 'new' then 'contacted' else ld.status end,
           status_changed_at = case when ld.status = 'new' then now() else ld.status_changed_at end
     where ld.id = v_lead.id
    returning * into v_lead;
  end if;

  insert into public.events (user_id, name, props)
  values ((select auth.uid()), 'dealer_visit_answered',
          jsonb_build_object('lead_id', v_lead.id, 'dealer_id', v_dealer, 'action', p_action));
  return jsonb_build_object('visit_status', v_lead.visit_status, 'visit_date', v_lead.visit_date,
                            'visit_slot', v_lead.visit_slot, 'proposed_date', v_lead.proposed_date,
                            'proposed_slot', v_lead.proposed_slot);
end $$;

-- «Vino» (true) / «No vino» (false), from the visit's day on (the visit happens that day), on a
-- visit asked or confirmed; it can be changed. A 'new' lead that came becomes 'contacted'.
-- dealer_program_off, not_signed_in, not_member, visits_off, invalid_visit:attended,
-- visit_not_found, visit_closed, visit_not_yet.
create function public.dealer_mark_visit(p_lead_id bigint, p_attended boolean) returns jsonb
language plpgsql volatile security definer set search_path = '' as $$
declare
  v_dealer bigint := public.dealer_require_member();
  v_lead   public.dealer_leads;
begin
  if not (public.dealer_program() ->> 'visits_enabled')::boolean then
    raise exception 'visits_off' using errcode = 'P0001';
  end if;
  if p_attended is null then
    raise exception 'invalid_visit:attended' using errcode = 'P0001';
  end if;
  select ld.* into v_lead from public.dealer_leads ld
   where ld.id = p_lead_id and ld.dealer_id = v_dealer and ld.kind = 'visita'
   for update;
  if v_lead.id is null then
    raise exception 'visit_not_found' using errcode = 'P0001';
  end if;
  if v_lead.visit_status not in ('pedida', 'confirmada') then
    raise exception 'visit_closed' using errcode = 'P0001';
  end if;
  if v_lead.visit_date > public.dealer_visit_today() then
    raise exception 'visit_not_yet' using errcode = 'P0001';
  end if;
  update public.dealer_leads ld
     set attended = p_attended,
         status = case when p_attended and ld.status = 'new' then 'contacted' else ld.status end,
         status_changed_at = case when p_attended and ld.status = 'new' then now() else ld.status_changed_at end
   where ld.id = v_lead.id
  returning * into v_lead;
  insert into public.events (user_id, name, props)
  values ((select auth.uid()), 'dealer_visit_marked',
          jsonb_build_object('lead_id', v_lead.id, 'dealer_id', v_dealer, 'attended', p_attended));
  return jsonb_build_object('attended', v_lead.attended, 'status', v_lead.status);
end $$;

revoke all on function public.dealer_answer_visit(bigint, text, date, text), public.dealer_mark_visit(bigint, boolean)
  from public, anon, authenticated;
grant execute on function public.dealer_answer_visit(bigint, text, date, text), public.dealer_mark_visit(bigint, boolean)
  to authenticated, service_role;

-- ---------------------------------------------------------------------------
-- 9. The metric: visits asked, confirmed and attended
-- ---------------------------------------------------------------------------

-- The body of 20261230120000 plus visits_requested, visits_confirmed and visits_attended (by the
-- lead's created_at, like the leads; a visit is also one of the leads).
create or replace function public.dealer_funnel(p_start timestamptz, p_end timestamptz, p_dealer bigint default null)
returns jsonb
language sql stable security definer set search_path = '' as $$
  with d as (
    select dl.id from public.dealers dl where p_dealer is null or dl.id = p_dealer
  ), outsiders as (                      -- admins and the dealers' own members are not buyers
    select p.id as user_id, null::bigint as dealer_id from public.profiles p where p.role = 'admin'
    union all
    select m.user_id, m.dealer_id from public.dealer_members m
  ), items as (
    select i.id, i.dealer_id, i.status, i.listing_id, i.created_at,
           l.source, l.dealer_id as l_dealer, l.dealer_status, l.dealer_confirmed_at
      from public.dealer_stock_items i
      join d on d.id = i.dealer_id
      left join public.listings l on l.id = i.listing_id
  ), stock as (
    select count(*) filter (where status <> 'archived') as stock,
           count(*) filter (where status = 'available' and listing_id is not null
                              and public.dealer_listing_hidden(source, l_dealer, dealer_status, dealer_confirmed_at) is null)
             as visible,
           count(*) filter (where created_at >= p_start and created_at < p_end) as loaded
      from items
  ), matched as (
    select count(distinct ml.listing_id) as cars, count(distinct ml.search_profile_id) as searches
      from public.dealer_match_log ml
      join d on d.id = ml.dealer_id
     where ml.first_matched_at >= p_start and ml.first_matched_at < p_end
       and not exists (select 1 from outsiders o
                        where o.user_id = ml.user_id and (o.dealer_id is null or o.dealer_id = ml.dealer_id))
  ), delivered as (                      -- (person, listing, when) of every alert delivered in the window
    select n.user_id, n.listing_id, coalesce(n.sent_at, dg.sent_at) as at
      from public.notifications n
      left join public.notifications dg on dg.id = n.digested_in
     where n.kind <> 'digest'
       and n.listing_id in (select listing_id from items where listing_id is not null)
       and (n.status = 'sent' or (n.status = 'digest' and dg.status = 'sent'))
    union all
    select dg.user_id, (it.item ->> 'listing_id')::bigint, dg.sent_at
      from public.notifications dg
     cross join lateral jsonb_array_elements(
             case when jsonb_typeof(dg.payload -> 'items') = 'array' then dg.payload -> 'items' else '[]'::jsonb end) it(item)
     where dg.kind = 'digest' and dg.status = 'sent'
       and dg.sent_at >= p_start and dg.sent_at < p_end
       and jsonb_typeof(it.item -> 'listing_id') = 'number'
  ), alerts as (
    select distinct dv.user_id, dv.listing_id
      from delivered dv
      join items i on i.listing_id = dv.listing_id
     where dv.at >= p_start and dv.at < p_end and dv.at >= i.created_at
       and not exists (select 1 from outsiders o
                        where o.user_id = dv.user_id and (o.dealer_id is null or o.dealer_id = i.dealer_id))
  ), leads as (
    select count(*) as leads,
           count(*) filter (where ld.furthest_status in ('contacted', 'reserved', 'sold')) as contacted,
           count(*) filter (where ld.furthest_status in ('reserved', 'sold')) as reserved,
           count(*) filter (where ld.furthest_status = 'sold') as sold,
           count(*) filter (where ld.status = 'lost') as lost,
           count(*) filter (where ld.status = 'new') as still_new,
           count(*) filter (where ld.kind = 'visita') as visits_requested,
           count(*) filter (where ld.kind = 'visita' and ld.visit_confirmed_at is not null) as visits_confirmed,
           count(*) filter (where ld.kind = 'visita' and ld.attended) as visits_attended
      from public.dealer_leads ld
      join d on d.id = ld.dealer_id
     where ld.created_at >= p_start and ld.created_at < p_end
       and not exists (select 1 from public.profiles p where p.id = ld.buyer_user_id and p.role = 'admin')
  ), sales as (
    select count(*) filter (where s.via_ese_auto) as via_ese_auto,
           count(*) filter (where not s.via_ese_auto) as elsewhere
      from public.dealer_sales s
      join d on d.id = s.dealer_id
      left join public.dealer_stock_items i on i.id = s.item_id
      left join public.dealer_leads ld on ld.id = s.lead_id
     where s.declared_at >= p_start and s.declared_at < p_end
       and (i.status = 'sold' or ld.status = 'sold')
  )
  select jsonb_build_object(
           'stock', stock.stock, 'visible', stock.visible, 'loaded', stock.loaded,
           'matched_cars', matched.cars, 'matched_searches', matched.searches,
           'alerts', (select count(*) from alerts),
           'alerted_cars', (select count(distinct listing_id) from alerts),
           'people', (select count(distinct user_id) from alerts),
           'leads', leads.leads, 'contacted', leads.contacted, 'reserved', leads.reserved,
           'sold', leads.sold, 'lost', leads.lost, 'still_new', leads.still_new,
           'sales_via_ese_auto', sales.via_ese_auto, 'sales_elsewhere', sales.elsewhere,
           'visits_requested', leads.visits_requested, 'visits_confirmed', leads.visits_confirmed,
           'visits_attended', leads.visits_attended)
    from stock, matched, leads, sales
$$;

-- The body of 20261230120000 plus "visits" for the agency's month (all of its visits, like "leads").
create or replace function public.my_dealer_reach() returns jsonb
language plpgsql stable security definer set search_path = '' as $$
declare
  v_dealer bigint := public.dealer_require_member();
  v_start  timestamptz := date_trunc('month', now() at time zone 'America/Argentina/Buenos_Aires')
                            at time zone 'America/Argentina/Buenos_Aires';
  v_min    integer := greatest(3, (public.dealer_program() ->> 'demand_min_count')::integer);
  v_f      jsonb := public.dealer_funnel(v_start, now() + interval '1 second', v_dealer);
  v_people integer := (v_f ->> 'people')::integer;
begin
  return jsonb_build_object(
    'since', v_start,
    'min_count', v_min,
    'people', case when v_people = 0 then to_jsonb(0)
                   when v_people >= v_min then to_jsonb(v_people)
                   else to_jsonb('few'::text) end,
    'leads', (select count(*) from public.dealer_leads ld
               where ld.dealer_id = v_dealer and ld.created_at >= v_start),
    'visits', (select jsonb_build_object(
                        'requested', count(*),
                        'confirmed', count(*) filter (where ld.visit_confirmed_at is not null),
                        'attended', count(*) filter (where ld.attended))
                 from public.dealer_leads ld
                where ld.dealer_id = v_dealer and ld.kind = 'visita' and ld.created_at >= v_start),
    'sales_via_ese_auto', (v_f ->> 'sales_via_ese_auto')::integer,
    'pending_sales', coalesce((
      select jsonb_agg(x.p order by x.sold_at desc, x.k)
        from (
          select jsonb_build_object(
                   'item_id', i.id,
                   'lead_id', (select ld.id from public.dealer_leads ld
                                where ld.item_id = i.id and ld.status = 'sold'
                                order by ld.status_changed_at desc nulls last, ld.id desc limit 1),
                   'vehicle', coalesce(nullif(concat_ws(' ', coalesce(l.make, i.make), coalesce(l.model, i.model),
                                                        coalesce(l.year, i.year)::text), ''), 'Auto'),
                   'sold_at', i.updated_at) as p,
                 i.updated_at as sold_at, 'i' || i.id as k
            from public.dealer_stock_items i
            left join public.listings l on l.id = i.listing_id
           where i.dealer_id = v_dealer and i.status = 'sold'
             and i.updated_at >= now() - interval '90 days'
             and not exists (select 1 from public.dealer_sales s where s.item_id = i.id)
          union all
          select jsonb_build_object(
                   'item_id', ld.item_id, 'lead_id', ld.id,
                   'vehicle', coalesce(nullif(concat_ws(' ', l.make, l.model, l.year::text), ''), 'Auto'),
                   'sold_at', coalesce(ld.status_changed_at, ld.updated_at)),
                 coalesce(ld.status_changed_at, ld.updated_at), 'l' || ld.id
            from public.dealer_leads ld
            left join public.listings l on l.id = ld.listing_id
           where ld.dealer_id = v_dealer and ld.status = 'sold'
             and coalesce(ld.status_changed_at, ld.updated_at) >= now() - interval '90 days'
             -- a lead whose car is sold too is already in the first branch
             and not exists (select 1 from public.dealer_stock_items i2 where i2.id = ld.item_id and i2.status = 'sold')
             and not exists (select 1 from public.dealer_sales s
                              where s.item_id = ld.item_id or (s.item_id is null and s.lead_id = ld.id))
          order by 2 desc
          limit 5) x), '[]'::jsonb));
end $$;

notify pgrst, 'reload schema';
