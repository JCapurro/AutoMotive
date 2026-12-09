-- Eventos del servidor hacia Meta (API de Conversiones), X (Conversion API) y
-- GA4 (Measurement Protocol): «Volvió» (Reengaged) y los eventos que nacen en
-- el servidor o fuera del navegador (docs/DICCIONARIO_EVENTOS_META_GA.md §6).
--
--   events (web, worker o base) ──trigger──▶ ad_conversions_outbox
--   billing_checkouts (Pro cancelado) ─trigger─▶ ad_conversions_outbox
--   worker cada minuto ──POST /api/ads/drain──▶ claim_ad_conversions() ──▶ Meta / X / GA4
--
-- ad_identity guarda, por usuario, lo último que la web vio de su navegador
-- (consentimiento, _fbp, _fbc, twclid, client_id de _ga, IP, user agent): los
-- eventos de sistema y los clics desde el mail lo usan para que las
-- plataformas reconozcan a la persona.
--
-- Consentimiento: «activo salvo Rechazar». Si lo último guardado del usuario
-- es 'denied', no se encola nada y lo encolado no sale a ninguna plataforma.
--
-- app_config.ads.send_hashed_contact (apagada): con true, el email y el
-- celular van hasheados (SHA-256) a Meta. Nunca a X ni a GA4. Prenderla es
-- decisión de Juan.
--
-- Rollback: drop trigger events_ad_conversions on public.events;
--   drop trigger billing_checkouts_ad_conversions on public.billing_checkouts;
--   drop function public.enqueue_ad_conversion_from_event(), public.enqueue_ad_conversion_from_checkout(),
--     public.claim_ad_conversions(integer), public.remember_ad_identity(uuid, text, text, text, text, text, text, text),
--     public.ad_conversion_for_event(public.events, timestamptz);
--   drop table public.ad_conversions_outbox, public.ad_identity;
--   delete from public.app_config where key = 'ads';

-- ------------------------------------------------------------ identidad
create table public.ad_identity (
  user_id      uuid primary key references public.profiles (id) on delete cascade,
  consent      text not null default 'granted' check (consent in ('granted', 'denied')),
  fbp          text check (length(fbp) <= 200),
  fbc          text check (length(fbc) <= 500),
  twclid       text check (length(twclid) <= 500),
  ga_client_id text check (length(ga_client_id) <= 100),
  ip           text check (length(ip) <= 64),
  user_agent   text check (length(user_agent) <= 512),
  updated_at   timestamptz not null default now()
);
alter table public.ad_identity enable row level security;
revoke all on public.ad_identity from public, anon, authenticated;
grant all on public.ad_identity to service_role;

-- Lo último visto de un navegador del usuario. Un dato que este pedido no
-- trae (el mail del celular no tiene _fbp) no borra el que ya estaba; IP y
-- user agent sí se reemplazan, porque son de este momento. Con 'denied' se
-- borra todo lo guardado: no queda nada para mandar.
create function public.remember_ad_identity(
  p_user uuid, p_consent text, p_fbp text default null, p_fbc text default null, p_twclid text default null,
  p_ga_client_id text default null, p_ip text default null, p_user_agent text default null
) returns void
language plpgsql security definer set search_path = '' as $$
begin
  if p_user is null or p_consent not in ('granted', 'denied') then return; end if;
  if p_consent = 'denied' then
    insert into public.ad_identity as a (user_id, consent) values (p_user, 'denied')
    on conflict (user_id) do update set consent = 'denied', fbp = null, fbc = null, twclid = null,
      ga_client_id = null, ip = null, user_agent = null, updated_at = now();
    return;
  end if;
  insert into public.ad_identity as a (user_id, consent, fbp, fbc, twclid, ga_client_id, ip, user_agent)
  values (p_user, 'granted', left(p_fbp, 200), left(p_fbc, 500), left(p_twclid, 500), left(p_ga_client_id, 100),
          left(p_ip, 64), left(p_user_agent, 512))
  on conflict (user_id) do update set
    consent = 'granted',
    fbp = coalesce(excluded.fbp, a.fbp),
    fbc = coalesce(excluded.fbc, a.fbc),
    twclid = coalesce(excluded.twclid, a.twclid),
    ga_client_id = coalesce(excluded.ga_client_id, a.ga_client_id),
    ip = coalesce(excluded.ip, a.ip),
    user_agent = coalesce(excluded.user_agent, a.user_agent),
    updated_at = now();
end $$;
revoke all on function public.remember_ad_identity(uuid, text, text, text, text, text, text, text) from public, anon, authenticated;
grant execute on function public.remember_ad_identity(uuid, text, text, text, text, text, text, text) to service_role;

-- ------------------------------------------------------------ cola
create table public.ad_conversions_outbox (
  id              bigint generated always as identity primary key,
  user_id         uuid not null references public.profiles (id) on delete cascade,
  -- Nombre de Meta (Reengaged, SearchEdited, …); X y GA4 usan su propio nombre (web/lib/ad-conversions.ts).
  event_name      text not null,
  -- Lo que deduplica en las tres plataformas, p. ej. reengaged:<user>:<fecha ART>.
  event_id        text not null unique,
  event_time      timestamptz not null,
  action_source   text not null check (action_source in ('website', 'email', 'system_generated')),
  custom_data     jsonb not null default '{}',
  source_event_id bigint,
  meta_sent_at    timestamptz,
  x_sent_at       timestamptz,
  ga_sent_at      timestamptz,
  -- Por plataforma: sent | off | no_consent | no_identifier | not_for_platform | too_old | failed:<motivo>.
  outcome         jsonb not null default '{}',
  attempts        smallint not null default 0,
  next_attempt_at timestamptz not null default now(),
  done_at         timestamptz,
  created_at      timestamptz not null default now()
);
create index ad_conversions_outbox_pending_idx on public.ad_conversions_outbox (next_attempt_at) where done_at is null;
create index ad_conversions_outbox_user_idx on public.ad_conversions_outbox (user_id, created_at desc);
alter table public.ad_conversions_outbox enable row level security;
revoke all on public.ad_conversions_outbox from public, anon, authenticated;
grant all on public.ad_conversions_outbox to service_role;

-- ------------------------------------------------------------ llave
insert into public.app_config (key, value) values ('ads', '{"send_hashed_contact": false}')
on conflict (key) do nothing;

-- La fila del registro de cambios, con nota propia. El primer admin queda
-- como actor (actor_id es obligatorio); sin admin (una base de prueba) no hay fila.
insert into public.admin_config_audit (target_type, target_key, actor_id, actor_email, before_value, after_value)
select 'app_config', 'ads', p.id,
       coalesce(p.email, '') || ' (migración 20270208120000_ad_conversions_outbox: llave nueva ads, '
         || 'send_hashed_contact apagada; prenderla es decisión de Juan)',
       'null'::jsonb, '{"send_hashed_contact": false}'::jsonb
from public.profiles p
where p.role = 'admin'
  and exists (select 1 from public.app_config where key = 'ads' and value = '{"send_hashed_contact": false}'::jsonb)
  and not exists (select 1 from public.admin_config_audit where target_type = 'app_config' and target_key = 'ads')
order by p.created_at
limit 1;

-- ------------------------------------------------------------ del evento a la cola
-- Acciones de la persona que cuentan como «Volvió» cuando la cuenta tiene más
-- de 24 h. Nunca los eventos que genera el sistema (lifecycle_email_sent,
-- alert_sent, trial_ended, search_paused_by_plan, …).
create function public.ad_reengage_actions() returns text[]
language sql immutable set search_path = '' as $$
  select array[
    -- pedidas
    'listing_detail_viewed', 'search_results_viewed', 'search_profile_updated', 'alert_clicked',
    'lifecycle_email_clicked', 'listing_outbound_clicked', 'search_zone_widened', 'search_created',
    'trial_offer_viewed', 'risk_checklist_viewed', 'total_cost_expanded',
    -- también acciones propias sobre un auto o un plan (ver el PR)
    'listing_saved', 'listing_shared', 'listing_status_changed', 'listing_discarded',
    'contact_message_copied', 'price_history_expanded', 'seller_questions_generated', 'risk_checklist_copied',
    'checkout_started', 'trial_offer_plan_selected', 'quota_plan_selected', 'in_moment_offer_clicked'
  ]::text[]
$$;

-- Las filas que un evento suma a la cola (0, 1 o 2: el evento propio y el «Volvió» del día).
create function public.ad_conversion_for_event(e public.events, p_signup timestamptz)
returns table (event_name text, event_id text, action_source text, custom_data jsonb)
language plpgsql stable set search_path = '' as $$
declare
  v_days integer := floor(extract(epoch from (e.created_at - p_signup)) / 86400);
  v_listing bigint;
begin
  if e.name = 'search_profile_updated' then
    -- Una por búsqueda y día: el autoguardado no la multiplica.
    return query select 'SearchEdited', 'search_edited:' || e.user_id || ':' || coalesce(e.props->>'profile_id', '0')
        || ':' || to_char(e.created_at at time zone 'America/Argentina/Buenos_Aires', 'YYYY-MM-DD'),
      'website', jsonb_strip_nulls(jsonb_build_object('search_id', e.props->>'profile_id',
        'filters_changed', e.props->'filters_changed', 'days_since_signup', v_days));
  elsif e.name = 'alert_clicked' then
    v_listing := nullif(e.props->>'listing_id', '')::bigint;
    return query select 'AlertClicked', 'alert_clicked:' || e.id, 'email',
      jsonb_strip_nulls(jsonb_build_object(
        'content_ids', case when v_listing is not null then jsonb_build_array(v_listing::text) end,
        'content_type', case when v_listing is not null then 'product' end,
        'alert_kind', e.props->>'kind', 'channel', e.props->>'channel', 'days_since_signup', v_days));
  elsif e.name = 'lifecycle_email_clicked' then
    return query select 'EmailClicked', 'email_clicked:' || coalesce(e.props->>'email_id', e.id::text), 'email',
      jsonb_strip_nulls(jsonb_build_object('email_kind', e.props->>'kind', 'days_since_signup', v_days));
  elsif e.name = 'trial_ended' then
    return query select 'TrialEnded', 'trial_ended:' || e.user_id, 'system_generated',
      jsonb_build_object('days_since_signup', v_days);
  elsif e.name = 'phone_added' then
    return query select 'PhoneAdded', 'phone_added:' || e.user_id, 'website',
      jsonb_strip_nulls(jsonb_build_object('via', e.props->>'source', 'days_since_signup', v_days));
  elsif e.name = 'contact_message_copied' then
    v_listing := nullif(e.props->>'listing_id', '')::bigint;
    return query select 'Contact', 'contact:' || e.user_id || ':' || coalesce(v_listing::text, e.id::text), 'website',
      jsonb_strip_nulls(jsonb_build_object(
        'content_ids', case when v_listing is not null then jsonb_build_array(v_listing::text) end,
        'content_type', case when v_listing is not null then 'product' end,
        'days_since_signup', v_days));
  end if;

  if e.name = any(public.ad_reengage_actions()) and e.created_at - p_signup > interval '24 hours' then
    return query select 'Reengaged', 'reengaged:' || e.user_id || ':'
        || to_char(e.created_at at time zone 'America/Argentina/Buenos_Aires', 'YYYY-MM-DD'),
      case when e.name in ('alert_clicked', 'lifecycle_email_clicked') then 'email' else 'website' end,
      jsonb_build_object('trigger', e.name, 'days_since_signup', v_days);
  end if;
end $$;
revoke all on function public.ad_conversion_for_event(public.events, timestamptz) from public, anon, authenticated;

-- Nunca rompe el evento: un error acá se avisa y el insert en events sigue.
create function public.enqueue_ad_conversion_from_event() returns trigger
language plpgsql security definer set search_path = '' as $$
declare
  v_signup timestamptz;
begin
  if new.user_id is null then return new; end if;
  begin
    if exists (select 1 from public.ad_identity where user_id = new.user_id and consent = 'denied') then
      return new;
    end if;
    select created_at into v_signup from public.profiles where id = new.user_id;
    if v_signup is null then return new; end if;
    insert into public.ad_conversions_outbox (user_id, event_name, event_id, event_time, action_source, custom_data, source_event_id)
    select new.user_id, c.event_name, c.event_id, new.created_at, c.action_source, c.custom_data, new.id
    from public.ad_conversion_for_event(new, v_signup) c
    on conflict (event_id) do nothing;
  exception when others then
    raise warning 'ad conversion not queued for event %: %', new.id, sqlerrm;
  end;
  return new;
end $$;
revoke all on function public.enqueue_ad_conversion_from_event() from public, anon, authenticated;

create trigger events_ad_conversions after insert on public.events
  for each row
  when (new.user_id is not null and (
    new.name in ('search_profile_updated', 'alert_clicked', 'lifecycle_email_clicked', 'trial_ended',
                 'phone_added', 'contact_message_copied')
    or new.name = any(public.ad_reengage_actions())))
  execute function public.enqueue_ad_conversion_from_event();

-- Baja del Pro mensual: el único plan que se cancela (los pases vencen solos).
-- Cuenta solo una suscripción que llegó a estar autorizada.
create function public.enqueue_ad_conversion_from_checkout() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  begin
    if exists (select 1 from public.ad_identity where user_id = new.user_id and consent = 'denied') then
      return new;
    end if;
    insert into public.ad_conversions_outbox (user_id, event_name, event_id, event_time, action_source, custom_data)
    values (new.user_id, 'SubscriptionCanceled', 'subscription_canceled:' || new.id, now(), 'system_generated',
            jsonb_build_object('content_ids', jsonb_build_array(new.offer), 'content_type', 'product',
                               'value', new.amount, 'currency', new.currency))
    on conflict (event_id) do nothing;
  exception when others then
    raise warning 'ad conversion not queued for checkout %: %', new.id, sqlerrm;
  end;
  return new;
end $$;
revoke all on function public.enqueue_ad_conversion_from_checkout() from public, anon, authenticated;

create trigger billing_checkouts_ad_conversions after update of status on public.billing_checkouts
  for each row
  when (new.offer = 'pro_monthly' and new.status = 'cancelled' and old.status in ('authorized', 'paused'))
  execute function public.enqueue_ad_conversion_from_checkout();

-- ------------------------------------------------------------ la ruta que envía
-- Toma hasta p_limit filas vencidas (5 minutos de reserva: un envío caído se
-- reintenta solo), con la identidad del usuario. Antes cierra lo que pasó de
-- 6 días (Meta rechaza más de 7) y borra lo cerrado hace más de 30.
-- email y phone solo con app_config.ads.send_hashed_contact = true.
create function public.claim_ad_conversions(p_limit integer default 50)
returns table (
  id bigint, user_id uuid, event_name text, event_id text, event_time timestamptz, action_source text,
  custom_data jsonb, meta_sent_at timestamptz, x_sent_at timestamptz, ga_sent_at timestamptz, outcome jsonb,
  attempts smallint, consent text, fbp text, fbc text, twclid text, ga_client_id text, ip text, user_agent text,
  email text, phone text
)
language plpgsql security definer set search_path = '' as $$
declare
  v_contact boolean := coalesce((select (value->>'send_hashed_contact')::boolean from public.app_config where key = 'ads'), false);
begin
  update public.ad_conversions_outbox o
     set done_at = now(), outcome = o.outcome || '{"expired": true}'
   where o.done_at is null and o.event_time < now() - interval '6 days';
  delete from public.ad_conversions_outbox o where o.done_at < now() - interval '30 days';

  return query
  with picked as (
    select o.id from public.ad_conversions_outbox o
     where o.done_at is null and o.next_attempt_at <= now()
     order by o.id
     limit least(greatest(coalesce(p_limit, 50), 1), 200)
     for update skip locked
  ), claimed as (
    update public.ad_conversions_outbox o
       set attempts = o.attempts + 1, next_attempt_at = now() + interval '5 minutes'
      from picked where o.id = picked.id
    returning o.*
  )
  select c.id, c.user_id, c.event_name, c.event_id, c.event_time, c.action_source, c.custom_data,
         c.meta_sent_at, c.x_sent_at, c.ga_sent_at, c.outcome, c.attempts,
         coalesce(a.consent, 'granted'), a.fbp, a.fbc, a.twclid, a.ga_client_id, a.ip, a.user_agent,
         case when v_contact then p.email end, case when v_contact then p.phone end
    from claimed c
    left join public.ad_identity a on a.user_id = c.user_id
    left join public.profiles p on p.id = c.user_id
   order by c.id;
end $$;
revoke all on function public.claim_ad_conversions(integer) from public, anon, authenticated;
grant execute on function public.claim_ad_conversions(integer) to service_role;
