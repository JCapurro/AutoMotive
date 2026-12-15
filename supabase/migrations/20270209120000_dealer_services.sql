-- Agencias AG-01: los servicios de la agencia en la ficha (docs/BACKLOG_AGENCIAS.md).
--
-- La agencia marca qué ofrece (financiación propia, toma del usado, cuotas sin interés, garantía,
-- transferencia incluida) y un texto corto; la ficha de cada auto suyo lo muestra junto a «Quiero
-- que me contacten», y el comprador puede tildar lo que le interesa. Ese Auto solo muestra lo que la
-- agencia declara: ni tasas ni montos.
--
-- What it adds (all of it invisible to buyers until dealer_program.services_enabled is true):
-- * dealer_service_codes() (the closed list, in display order) and dealer_services_ok() (a list of
--   those codes without repeats or nulls, at most five), used by the checks below.
-- * dealers.services text[] (default '{}') and dealers.services_note text (null or 2-120 chars);
--   dealer_leads.interests text[] (default '{}'), readable by the agency's members (column grant).
-- * dealer_program() with one more key, services_enabled (boolean, default false), sanitized like
--   the others; twins in web/lib/dealer-program.ts and worker/intelligence/config.py. The
--   app_config row gets the key with false when it lacks it.
-- * dealer_set_services(p_services, p_note): the agency saves its services (members only, raises
--   services_off with the switch off, invalid_dealer:services / invalid_dealer:services_note).
--   update_my_dealer and the profile form are untouched.
-- * listing_dealer_card(): the 20261228120000 body plus "services" and "services_note", only for a
--   listing with the badge and with the switch on (otherwise the keys are absent).
-- * request_dealer_contact(): the 20261228120000 body plus p_interests text[] default '{}' (last
--   argument, so every call that works today still does): validated against the list and against
--   what the agency offers (invalid_contact:interests; any interest with the switch off is
--   refused too), stored on the lead. The dealer_lead_created event gets the codes, never the
--   name, phone or message. The agency's email for new leads (worker) does not change: the
--   buyer's data, interests included, only lives in /agencia/consultas (C2).
--
-- Production notes: adds columns with constant defaults to `dealers` and `dealer_leads` (quick,
-- metadata only) and two checks that scan them (a handful of rows): short ACCESS EXCLUSIVE locks,
-- lock_timeout 5s. No FK to `listings` and no column of `listings`: the worker does not need to be
-- stopped. The worker that reads dealers.services (alert emails) reads it as
-- to_jsonb(dealers) -> 'services', so it runs before and after this migration. Apply by hand
-- (transaction + insert of the exact version), with Juan's OK. Nothing is applied from this branch.
--
-- Rollback: re-apply dealer_program() of 20261229120000_dealer_phase1_extras.sql;
-- `drop function public.request_dealer_contact(bigint, text, text, text, boolean, text, bigint, text[])`
-- and re-create it, its grants and revokes, from 20261228120000_dealer_program.sql; re-apply
-- listing_dealer_card() of 20261228120000; drop function public.dealer_set_services(text[], text);
-- `alter table public.dealer_leads drop column interests`; `alter table public.dealers drop column
-- services, drop column services_note`; drop function public.dealer_services_ok(text[]),
-- public.dealer_service_codes(); `update public.app_config set value = value - 'services_enabled'
-- where key = 'dealer_program'`.

set local lock_timeout = '5s';

-- ---------------------------------------------------------------------------
-- 1. The closed list
-- ---------------------------------------------------------------------------

-- Display order: the web, the worker and the stored arrays follow it.
create function public.dealer_service_codes() returns text[]
language sql immutable parallel safe set search_path = '' as $$
  select array['financiacion', 'toma_usado', 'cuotas_sin_interes', 'garantia', 'transferencia_incluida']::text[]
$$;

-- Codes of the list, no nulls, no repeats (so at most five).
create function public.dealer_services_ok(p text[]) returns boolean
language sql immutable parallel safe set search_path = '' as $$
  select p is not null
     and array_position(p, null) is null
     and p <@ public.dealer_service_codes()
     and cardinality(p) <= cardinality(public.dealer_service_codes())
     and cardinality(p) = (select count(distinct x) from unnest(p) x)
$$;

-- The checks call them as whoever writes the row: harmless, pure, left executable.
grant execute on function public.dealer_service_codes(), public.dealer_services_ok(text[])
  to anon, authenticated, service_role;

-- ---------------------------------------------------------------------------
-- 2. Columns
-- ---------------------------------------------------------------------------

alter table public.dealers
  add column services text[] not null default '{}'
    constraint dealers_services_check check (public.dealer_services_ok(services)),
  add column services_note text
    constraint dealers_services_note_check check (services_note is null or char_length(services_note) between 2 and 120);
comment on column public.dealers.services is
  'AG-01: what the agency says it offers, codes of dealer_service_codes() in that order. Shown on its cars '
  'only with dealer_program.services_enabled. Written by dealer_set_services().';
comment on column public.dealers.services_note is
  'AG-01: the agency''s own short clarification (2-120 chars), shown as its words, e.g. «hasta 50 % financiado».';

alter table public.dealer_leads
  add column interests text[] not null default '{}'
    constraint dealer_leads_interests_check check (public.dealer_services_ok(interests));
comment on column public.dealer_leads.interests is
  'AG-01: the services of the agency the buyer ticked in the contact form (a subset of dealers.services when '
  'the lead was made). Buyer data: read in /agencia/consultas, never in an email.';

-- The agency reads its leads' interests like the rest of the lead (still never buyer_user_id,
-- consent_text or notification_id).
grant select (interests) on public.dealer_leads to authenticated;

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
                then (raw.v ->> 'services_enabled')::boolean else false end as services_enabled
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
           'services_enabled', t.services_enabled)
    from typed t
$$;

comment on function public.dealer_program() is
  'app_config.dealer_program sanitized: enabled, channel_enabled (booleans, default false), manual_confirm_days '
  '(1-60, default 7), demand_min_count (3-50, default 3), alerts_enabled (default false), alerts_every_hours '
  '(6-168, default 24), photo_import_enabled (default false), photo_import_daily_limit (1-50, default 5), '
  'services_enabled (default false: the agencies'' services on their cars and in the contact form).';

-- The key the row lacks, with its default (what is there stays).
update public.app_config
   set value = '{"services_enabled": false}'::jsonb || value
 where key = 'dealer_program' and jsonb_typeof(value) = 'object';

-- ---------------------------------------------------------------------------
-- 4. The agency saves its services
-- ---------------------------------------------------------------------------

-- Codes in the list's order, without repeats or blanks; the note trimmed (blank = none).
-- dealer_program_off, not_signed_in, not_member, services_off, invalid_dealer:services,
-- invalid_dealer:services_note.
create function public.dealer_set_services(p_services text[], p_note text default null) returns jsonb
language plpgsql volatile security definer set search_path = '' as $$
declare
  v_id    bigint := public.dealer_require_member();
  v_list  text[];
  v_note  text := nullif(btrim(p_note), '');
begin
  if not (public.dealer_program() ->> 'services_enabled')::boolean then
    raise exception 'services_off' using errcode = 'P0001';
  end if;
  select coalesce(array_agg(s.code order by array_position(public.dealer_service_codes(), s.code)), '{}')
    into v_list
    from (select distinct btrim(u) as code from unnest(coalesce(p_services, '{}'::text[])) u
           where nullif(btrim(u), '') is not null) s;
  if not v_list <@ public.dealer_service_codes() then
    raise exception 'invalid_dealer:services' using errcode = 'P0001';
  end if;
  if v_note is not null and char_length(v_note) not between 2 and 120 then
    raise exception 'invalid_dealer:services_note' using errcode = 'P0001';
  end if;
  update public.dealers set services = v_list, services_note = v_note where id = v_id;
  return jsonb_build_object('services', to_jsonb(v_list), 'services_note', v_note);
end $$;

revoke all on function public.dealer_set_services(text[], text) from public, anon, authenticated;
grant execute on function public.dealer_set_services(text[], text) to authenticated, service_role;

-- ---------------------------------------------------------------------------
-- 5. The listing page: the services next to the contact button
-- ---------------------------------------------------------------------------

-- The body of 20261228120000 plus services and services_note, only with the badge and the switch on.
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
           l.dealer_id is not null and public.is_dealer_member(l.dealer_id) as member
      from l
  ), y as (
    select x.*,
           x.pub is not null and x.hidden is null as badge,
           (select jsonb_build_object('id', ld.id, 'created_at', ld.created_at, 'status', ld.status)
              from public.dealer_leads ld
             where ld.buyer_user_id = x.uid and ld.listing_id = x.id) as my_lead
      from x
  )
  select jsonb_build_object(
           -- Nothing of an unlabeled listing to a non-member: not whose it is
           -- nor its internal state (agencias C2).
           'dealer_id', case when y.badge or y.member then y.dealer_id end,
           'dealer_name', case when y.badge then y.pub
                               when y.member then (select d.name from public.dealers d where d.id = y.dealer_id) end,
           'badge', y.badge,
           'is_directo', y.source = 'directo',
           'hidden_reason', case when y.member then y.hidden end,
           'confirmed_at', case when y.badge or y.member then y.dealer_confirmed_at end,
           'viewer_is_member', y.member,
           'can_request', y.badge and y.uid is not null and not y.member and y.my_lead is null,
           'my_lead', y.my_lead,
           'whatsapp', case when y.my_lead is not null
                            then (select d.whatsapp from public.dealers d where d.id = y.dealer_id) end)
         -- AG-01: what the agency declares it offers. Absent with the switch off.
         || coalesce((select jsonb_build_object('services', to_jsonb(d.services), 'services_note', d.services_note)
                        from public.dealers d
                       where d.id = y.dealer_id and y.badge
                         and (public.dealer_program() ->> 'services_enabled')::boolean), '{}'::jsonb)
    from y
$$;

-- ---------------------------------------------------------------------------
-- 6. The buyer's contact, with what they want to hear about
-- ---------------------------------------------------------------------------

-- p_interests last, with a default: the 6- and 7-argument calls keep working.
drop function public.request_dealer_contact(bigint, text, text, text, boolean, text, bigint);

create function public.request_dealer_contact(p_listing_id bigint, p_name text, p_phone text, p_message text,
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

  -- One buyer at a time: the 24 h cap can't be raced.
  perform pg_advisory_xact_lock(hashtext('public.request_dealer_contact'), hashtext(v_uid::text));

  select ld.* into v_lead from public.dealer_leads ld
   where ld.buyer_user_id = v_uid and ld.listing_id = p_listing_id;
  if v_lead.id is not null then
    return jsonb_build_object('lead_id', v_lead.id, 'created', false, 'dealer_name', v_dealer.name,
                              'whatsapp', v_dealer.whatsapp, 'vehicle', v_vehicle, 'created_at', v_lead.created_at);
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

  insert into public.dealer_leads (dealer_id, item_id, listing_id, buyer_user_id, buyer_name, buyer_phone, message,
                                   consent_text, notification_id, origin, interests)
  values (v_l.dealer_id,
          (select i.id from public.dealer_stock_items i where i.listing_id = p_listing_id),
          p_listing_id, v_uid, v_name, v_phone, v_message, v_consent,
          case when v_origin <> 'ficha' then p_notification_id end, v_origin, v_interests)
  returning * into v_lead;

  -- No name, phone or message in the event; the interests are codes of the list.
  insert into public.events (user_id, name, props)
  values (v_uid, 'dealer_lead_created',
          jsonb_build_object('lead_id', v_lead.id, 'dealer_id', v_lead.dealer_id, 'listing_id', p_listing_id,
                             'origin', v_origin, 'interests', to_jsonb(v_interests)));

  return jsonb_build_object('lead_id', v_lead.id, 'created', true, 'dealer_name', v_dealer.name,
                            'whatsapp', v_dealer.whatsapp, 'vehicle', v_vehicle, 'created_at', v_lead.created_at);
end $$;

-- As the original: closed, then the buyer's side.
revoke all on function public.request_dealer_contact(bigint, text, text, text, boolean, text, bigint, text[])
  from public, anon, authenticated;
grant execute on function public.request_dealer_contact(bigint, text, text, text, boolean, text, bigint, text[])
  to authenticated, service_role;
