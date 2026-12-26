-- Reactivación de pruebas terminadas, campañas 1 y 5 (docs/MAILS_DE_PLAN.md,
-- «Reactivación»; docs/marketing/reactivacion-2026-12-26/CAMPANAS.md).
--
-- Two one-off plan emails for free trials that ended more than 22 days ago
-- and never paid. Juan approved their texts and one remarketing email per
-- account beyond the 26/10 one-per-account rule (26/12/2026).
--
--   winback_seen_car  (campaign 1) the account looked at a car that is still
--                     published: «Bajó de precio el … que miraste» or «… sigue
--                     publicado». Button to the public page /precio/<id>-<sig>.
--   winback_found     (campaign 5) the account went out to a listing's source:
--                     «¿Encontraste tu {modelo}?». Button to /app/bonus, a small
--                     «Ya compré» link to /f/<id>?r=bought.
--
-- Both are off twice: lifecycle_emails.kinds.<kind> must be explicitly true and
-- app_config.winback must hold an open window ({"send_at": ISO with offset,
-- "hours": 1..168}). The new row ships with send_at null: nothing is claimed.
-- The window and the switch are checked again just before sending, so setting
-- send_at back to null (or the kind to false) skips what is still pending.
--
-- One account gets at most one of the two, once: event_key 'winback-2026-12',
-- and a claim skips any account that already has a row of either kind.
--
-- /precio needs ALERT_LINK_SECRET, which SQL does not have: the claim stores
-- target '/precio' and the worker writes the signed path before sending
-- (notifications/lifecycle.py), or skips the row without a usable secret.
--
-- Everything else is additive: the current worker never asks for these kinds,
-- and /app/bonus, /f and record_email_feedback keep their behaviour for the
-- kinds they knew.
set local lock_timeout = '5s';

-- ---------------------------------------------------------------------------
-- Kinds, switches and the window
-- ---------------------------------------------------------------------------

alter table public.lifecycle_emails drop constraint lifecycle_emails_kind_check;
alter table public.lifecycle_emails add constraint lifecycle_emails_kind_check
  check (kind in ('trial_no_matches', 'trial_ended', 'pass_expiring', 'pass_expires_today',
                  'count_after_expiry', 'search_activated',
                  'search_abandoned', 'search_not_started', 'search_feedback',
                  'bonus_trial_offer', 'bonus_trial_ending', 'bonus_trial_ended',
                  'trial_complete', 'winback_seen_car', 'winback_found'));

-- Off until Juan turns them on.
update public.app_config
   set value = jsonb_set(value, '{kinds}', coalesce(value->'kinds', '{}')
         || '{"winback_seen_car": false, "winback_found": false}')
 where key = 'lifecycle_emails';

insert into public.app_config (key, value) values ('winback', '{"send_at": null, "hours": 24}')
on conflict (key) do nothing;

-- Their rows in the change log, each with its own note (actor_id is required:
-- the first admin; a test database without one gets no row).
insert into public.admin_config_audit (target_type, target_key, actor_id, actor_email, before_value, after_value)
select 'app_config', 'winback', p.id,
       coalesce(p.email, '') || ' (migración 20270215120000_winback: llave nueva winback, sin send_at; '
         || 'programar el envío es decisión de Juan)',
       'null'::jsonb, '{"send_at": null, "hours": 24}'::jsonb
  from public.profiles p
 where p.role = 'admin'
   and exists (select 1 from public.app_config where key = 'winback' and value = '{"send_at": null, "hours": 24}'::jsonb)
   and not exists (select 1 from public.admin_config_audit where target_type = 'app_config' and target_key = 'winback')
 order by p.created_at
 limit 1;

insert into public.admin_config_audit (target_type, target_key, actor_id, actor_email, before_value, after_value)
select 'app_config', 'lifecycle_emails', p.id,
       coalesce(p.email, '') || ' (migración 20270215120000_winback: kinds.winback_seen_car y kinds.winback_found '
         || 'nuevos, apagados)',
       (c.value #- '{kinds,winback_seen_car}') #- '{kinds,winback_found}', c.value
  from public.profiles p cross join public.app_config c
 where p.role = 'admin' and c.key = 'lifecycle_emails'
 order by p.created_at
 limit 1;

-- The window of app_config.winback: send_at (an ISO timestamp with its offset,
-- e.g. "2026-12-27T11:30:00-03:00") to send_at + hours (a number, 0 < hours <= 168).
-- Anything else, null included, is closed. Text like 'now' or 'tomorrow' that
-- Postgres would cast is refused by the pattern.
create function public.winback_window_open() returns boolean
language plpgsql stable security definer set search_path = '' as $$
declare
  v jsonb;
  v_at timestamptz;
  v_hours numeric;
begin
  select value into v from public.app_config where key = 'winback';
  if jsonb_typeof(v->'send_at') is distinct from 'string' or jsonb_typeof(v->'hours') is distinct from 'number'
     or v->>'send_at' !~ '^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}(:?\d{2})?)$' then
    return false;
  end if;
  v_at := (v->>'send_at')::timestamptz;
  v_hours := (v->>'hours')::numeric;
  if v_hours <= 0 or v_hours > 168 then
    return false;
  end if;
  return now() >= v_at and now() < v_at + make_interval(secs => (v_hours * 3600)::double precision);
exception when others then
  return false;
end $$;

-- The kind explicitly on (a missing key never sends these) and the window open.
create function public.winback_ready(p_kind text) returns boolean
language sql stable security definer set search_path = '' as $$
  select p_kind in ('winback_seen_car', 'winback_found')
     and coalesce((select c.value->'enabled' is distinct from 'false'::jsonb
                      and c.value #> array['kinds', p_kind] = 'true'::jsonb
                     from public.app_config c where c.key = 'lifecycle_emails'), false)
     and public.winback_window_open()
$$;

-- ---------------------------------------------------------------------------
-- Audiences: checked when claiming and again just before sending
-- ---------------------------------------------------------------------------

-- Both campaigns: takes emails (not an admin), free plan, its free access
-- (trial or extra trial) ended more than 22 days ago, never paid (a refund
-- counts as paid), no checkout in progress, no plan email sent in the last
-- 7 days and never a winback email. p_self is the row being re-checked, left
-- out of the last two (null when claiming).
create function public.winback_base_eligible(p_user uuid, p_self bigint) returns boolean
language sql stable security definer set search_path = '' as $$
  select coalesce((
    select public.lifecycle_contact_ok(p.id)
       and p.plan = 'free'
       and p.free_trial_started_at is not null
       and public.free_trial_end(p.free_trial_started_at, p.bonus_trial_started_at) < now() - interval '22 days'
       and not exists (select 1 from public.commercial_payments cp where cp.user_id = p.id)
       and not public.checkout_in_progress(p.id)
       and not exists (select 1 from public.lifecycle_emails e
                        where e.user_id = p.id and e.status = 'sent' and e.sent_at > now() - interval '7 days'
                          and e.id is distinct from p_self)
       and not exists (select 1 from public.lifecycle_emails e
                        where e.user_id = p.id and e.kind in ('winback_seen_car', 'winback_found')
                          and e.status = 'sent' and e.id is distinct from p_self)
      from public.profiles p where p.id = p_user), false)
$$;

-- Campaign 1's car, or null: a listing the account opened, went out to, saved
-- or reached from an alert (props.listing_id, numeric), still active, with a
-- full price, seen published in the last 4 days and not discarded by the
-- account. A price drop first (the biggest), then the most recently viewed.
-- The drop compares the price the listing had at the last view (its latest
-- snapshot up to then) with today's, in the same currency, from 3 % to 35 %.
-- Never Kavak: its stored price is sometimes the financed one and sometimes
-- the cash one (PR #274), so a "drop" there can be false. The account's next
-- car is used instead; with none it can get campaign 5.
-- Uses events_user_name_created_idx and listing_snapshots_listing_idx.
create function public.winback_car(p_user uuid) returns jsonb
language sql stable security definer set search_path = '' as $$
  with viewed as (
    select (e.props->>'listing_id')::bigint as listing_id, max(e.created_at) as viewed_at
      from public.events e
     where e.user_id = p_user
       and e.name in ('listing_detail_viewed', 'listing_outbound_clicked', 'listing_saved', 'alert_clicked')
       and e.props->>'listing_id' ~ '^[1-9][0-9]{0,14}$'
     group by 1
  ), cars as (
    select l.id, l.make, l.model, l.trim, l.year, l.title, l.mileage_km, l.location_text, l.images,
           l.price, l.currency, v.viewed_at, s.price as then_price, s.currency as then_currency
      from viewed v
      join public.listings l on l.id = v.listing_id
      left join lateral (select x.price, x.currency from public.listing_snapshots x
                          where x.listing_id = l.id and x.observed_at <= v.viewed_at and x.price is not null
                          order by x.observed_at desc limit 1) s on true
     where l.status = 'active' and l.price > 0 and not l.price_partial and l.source <> 'kavak'
       and l.last_seen_at > now() - interval '4 days'
       and not exists (select 1 from public.user_listing_interactions i
                        where i.user_id = p_user and i.listing_id = l.id and i.status = 'discarded')
  ), scored as (
    select c.*,
           case when c.then_currency = c.currency and c.then_price > 0
                 and (c.then_price - c.price) / c.then_price between 0.03 and 0.35
                then (c.then_price - c.price) / c.then_price end as drop_pct
      from cars c
  )
  select jsonb_strip_nulls(jsonb_build_object(
           'listing_id', s.id, 'make', s.make, 'model', s.model, 'trim', s.trim, 'year', s.year,
           'title', s.title, 'km', s.mileage_km, 'location', s.location_text,
           'images', case when jsonb_typeof(s.images) = 'array'
                          then (select coalesce(jsonb_agg(i.value order by i.n), '[]'::jsonb)
                                  from jsonb_array_elements(s.images) with ordinality i(value, n) where i.n <= 5) end,
           'price', s.price, 'currency', s.currency,
           'old_price', case when s.drop_pct is not null then s.then_price end))
    from scored s
   order by s.drop_pct desc nulls last, s.viewed_at desc, s.id desc
   limit 1
$$;

-- Campaign 1 at send time: the common audience and the same listing, still
-- active, with a full price and the price and currency it had when claimed.
create function public.winback_seen_car_ok(p_id bigint) returns boolean
language sql stable security definer set search_path = '' as $$
  select coalesce((
    select public.winback_ready(e.kind)
       and public.winback_base_eligible(e.user_id, e.id)
       and jsonb_typeof(e.payload->'listing_id') = 'number'
       and exists (select 1 from public.listings l
                    where l.id = (e.payload->>'listing_id')::bigint
                      and l.status = 'active' and not l.price_partial
                      and l.price = (e.payload->>'price')::numeric
                      and l.currency is not distinct from e.payload->>'currency')
      from public.lifecycle_emails e where e.id = p_id and e.kind = 'winback_seen_car'), false)
$$;

-- Campaign 5 (claim and send): the common audience, went out to a listing's
-- source at least once, never took the extra trial, and the extra trial's
-- offer would go to it (bonus_offer_eligible). At the claim it must also have
-- no car for campaign 1 (claim_lifecycle_emails).
create function public.winback_found_eligible(p_user uuid, p_self bigint) returns boolean
language plpgsql stable security definer set search_path = '' as $$
begin
  -- Cheapest first, one at a time: bonus_offer_eligible is the costly one.
  if not coalesce((select p.bonus_trial_started_at is null from public.profiles p where p.id = p_user), false) then
    return false;
  end if;
  if not exists (select 1 from public.events e where e.user_id = p_user and e.name = 'listing_outbound_clicked') then
    return false;
  end if;
  if not public.winback_base_eligible(p_user, p_self) then
    return false;
  end if;
  return coalesce(public.bonus_offer_eligible(p_user), false);
end $$;

alter function public.lifecycle_email_eligible(bigint) rename to lifecycle_email_eligible_complete;

create function public.lifecycle_email_eligible(p_id bigint) returns boolean
language sql stable security definer set search_path = '' as $$
  select case e.kind
           when 'winback_seen_car' then public.winback_seen_car_ok(e.id)
           when 'winback_found' then public.winback_ready(e.kind) and public.winback_found_eligible(e.user_id, e.id)
           else public.lifecycle_email_eligible_complete(p_id) end
    from public.lifecycle_emails e where e.id = p_id
$$;

-- ---------------------------------------------------------------------------
-- Claim
-- ---------------------------------------------------------------------------

alter function public.claim_lifecycle_emails(text, interval, integer) rename to claim_lifecycle_emails_week;

-- The winback kinds ignore p_window (their window is app_config.winback) and
-- claim whom they find, oldest trial first, up to p_limit. The worker claims
-- winback_seen_car first: an account with a car never gets winback_found.
--   winback_seen_car  payload: the car (public.winback_car); target '/precio'
--                     until the worker signs it.
--   winback_found     payload: model (filters.model of the latest search, or
--                     none); target '/app/bonus'.
create function public.claim_lifecycle_emails(p_kind text, p_window interval, p_limit integer)
returns setof public.lifecycle_emails
language plpgsql security definer set search_path = '' as $$
declare
  r record;
  v_car jsonb;
  v_search bigint;
  v_row public.lifecycle_emails;
  v_n integer := 0;
begin
  if p_kind not in ('winback_seen_car', 'winback_found') then
    return query select * from public.claim_lifecycle_emails_week(p_kind, p_window, p_limit);
    return;
  end if;
  if coalesce(p_limit, 0) <= 0 or not public.winback_ready(p_kind) then
    return;
  end if;
  -- Oldest trial first, one account at a time, stopping at p_limit: the costly
  -- checks run only until the room left today is used. The pool is cheap
  -- (indexes only): free accounts whose 72 h trial ended more than 22 days
  -- ago, without a winback row of either kind (any status), with at least one
  -- event the kind needs.
  for r in
    select p.id as user_id
      from public.profiles p
     where p.plan = 'free' and p.role <> 'admin'
       and p.free_trial_started_at < now() - interval '72 hours' - interval '22 days'
       and not exists (select 1 from public.lifecycle_emails e
                        where e.user_id = p.id and e.kind in ('winback_seen_car', 'winback_found'))
       and exists (select 1 from public.events e
                    where e.user_id = p.id
                      and e.name = any (case when p_kind = 'winback_seen_car'
                                             then array['listing_detail_viewed', 'listing_outbound_clicked',
                                                        'listing_saved', 'alert_clicked']
                                             else array['listing_outbound_clicked'] end))
     order by p.free_trial_started_at, p.id
  loop
    if p_kind = 'winback_seen_car' then
      continue when not public.winback_base_eligible(r.user_id, null);
      v_car := public.winback_car(r.user_id);
      continue when v_car is null;
      insert into public.lifecycle_emails (user_id, kind, event_key, payload, target)
      values (r.user_id, p_kind, 'winback-2026-12', v_car, '/precio')
      on conflict (user_id, kind, event_key) do nothing
      returning * into v_row;
    else
      continue when not public.winback_found_eligible(r.user_id, null);
      continue when public.winback_car(r.user_id) is not null;
      select sp.id into v_search from public.search_profiles sp where sp.user_id = r.user_id
       order by sp.created_at desc, sp.id desc limit 1;
      insert into public.lifecycle_emails (user_id, kind, event_key, search_profile_id, payload, target)
      values (r.user_id, p_kind, 'winback-2026-12', v_search,
              jsonb_strip_nulls(jsonb_build_object('model', (
                select nullif(trim(sp.filters->>'model'), '') from public.search_profiles sp where sp.id = v_search))),
              '/app/bonus')
      on conflict (user_id, kind, event_key) do nothing
      returning * into v_row;
    end if;
    if v_row.id is not null then
      return next v_row;
      v_n := v_n + 1;
      exit when v_n >= p_limit;
    end if;
    v_row := null;
  end loop;
end $$;

-- ---------------------------------------------------------------------------
-- What the buttons lead to
-- ---------------------------------------------------------------------------

-- «Ya compré» (/f/<id>?r=bought) answers through the same table as the
-- remarketing reasons. 20261110120000's, plus winback_found.
create or replace function public.record_email_feedback(p_email bigint, p_reason text, p_comment text)
returns bigint
language plpgsql security definer set search_path = '' as $$
declare
  v public.lifecycle_emails;
  v_id bigint;
  v_comment text := nullif(left(trim(coalesce(p_comment, '')), 2000), '');
begin
  select * into v from public.lifecycle_emails
   where id = p_email and status = 'sent'
     and kind in ('search_abandoned', 'search_not_started', 'search_feedback', 'winback_found');
  if v.id is null then
    return null;
  end if;
  insert into public.email_feedback (lifecycle_email_id, user_id, reason, comment)
  values (v.id, v.user_id, p_reason, v_comment)
  on conflict (lifecycle_email_id) do update
    set reason = excluded.reason, comment = coalesce(excluded.comment, public.email_feedback.comment),
        updated_at = now()
  returning id into v_id;
  insert into public.events (user_id, name, props) values (v.user_id, 'email_feedback',
    jsonb_build_object('email_id', v.id, 'kind', v.kind, 'reason', p_reason, 'comment', v_comment is not null));
  return v_id;
end $$;

-- «Sigo buscando» lands on /app/bonus, which offered the 7 days only after a
-- sent bonus_trial_offer. 20261111120000's, plus a sent winback_found: the
-- same audience (bonus_offer_eligible), so the same 7 days, once per account.
create or replace function public.my_bonus_trial() returns jsonb
language sql stable security definer set search_path = '' as $$
  select case
           when public.plan_limits_for(p.id)->>'bonus_trial' = 'true'
             then jsonb_build_object('state', 'active', 'ends_at', p.bonus_trial_started_at + interval '7 days')
           when public.bonus_offer_eligible(p.id)
            and exists (select 1 from public.lifecycle_emails e
                         where e.user_id = p.id and e.kind in ('bonus_trial_offer', 'winback_found')
                           and e.status = 'sent')
             then jsonb_build_object('state', 'available', 'days', 7)
           else jsonb_build_object('state', 'unavailable')
         end
    from public.profiles p where p.id = (select auth.uid())
$$;

-- 20261111120000's; bonus_trial_started.email_id is now the latest sent
-- email that offered it, either kind.
create or replace function public.start_my_bonus_trial() returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  v_user uuid := (select auth.uid());
  v_offer bigint;
  v_back integer;
  v_end timestamptz;
begin
  if v_user is null then
    raise exception 'authentication_required' using errcode = '42501';
  end if;
  perform 1 from public.profiles where id = v_user for update;
  if (select public.my_bonus_trial()->>'state') <> 'available' then
    return public.my_bonus_trial() || jsonb_build_object('started', false);
  end if;
  select e.id into v_offer from public.lifecycle_emails e
   where e.user_id = v_user and e.kind in ('bonus_trial_offer', 'winback_found') and e.status = 'sent'
   order by e.sent_at desc limit 1;
  update public.profiles set bonus_trial_started_at = now() where id = v_user returning now() + interval '7 days' into v_end;
  -- reactivate_paused_searches' selection, without its purchase events: the
  -- searches the end paused, newest first, as many as the free plan holds.
  with room as (
    select greatest(coalesce((a.v->'limits'->>'max_profiles')::integer, 0)
                    - coalesce((a.v->>'active_searches')::integer, 0), 0) as n
      from (select public.plan_limits_for(v_user) v) a
  ), paused as (
    select sp.id
      from public.search_profiles sp
      join public.events e on e.user_id = sp.user_id and e.name = 'search_paused_by_plan'
                          and e.props->>'search_profile_id' = sp.id::text
     where sp.user_id = v_user and not sp.enabled
       and public.model_less_search_problem(v_user, sp.filters) is null
     group by sp.id
     order by max(e.created_at) desc, sp.id desc
     limit (select n from room)
  )
  update public.search_profiles sp set enabled = true from paused where sp.id = paused.id;
  get diagnostics v_back = row_count;
  insert into public.events (user_id, name, props) values (v_user, 'bonus_trial_started',
    jsonb_build_object('email_id', v_offer, 'searches_reactivated', v_back, 'ends_at', v_end));
  return jsonb_build_object('state', 'active', 'ends_at', v_end, 'started', true, 'searches_reactivated', v_back);
end $$;

revoke all on function public.winback_window_open(), public.winback_ready(text),
  public.winback_base_eligible(uuid, bigint), public.winback_car(uuid), public.winback_seen_car_ok(bigint),
  public.winback_found_eligible(uuid, bigint), public.lifecycle_email_eligible_complete(bigint),
  public.lifecycle_email_eligible(bigint), public.claim_lifecycle_emails_week(text, interval, integer),
  public.claim_lifecycle_emails(text, interval, integer), public.record_email_feedback(bigint, text, text),
  public.my_bonus_trial(), public.start_my_bonus_trial()
  from public, anon, authenticated;
grant execute on function public.lifecycle_email_eligible(bigint), public.claim_lifecycle_emails(text, interval, integer),
  public.record_email_feedback(bigint, text, text) to service_role;
grant execute on function public.my_bonus_trial(), public.start_my_bonus_trial() to authenticated;

notify pgrst, 'reload schema';
