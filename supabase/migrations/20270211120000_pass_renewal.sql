-- Renovación del pase (docs/PASE_7_Y_PERDIDAS.md, «Renovación»).
--
-- Until now a pass of 10 days or less (the 7-day one) got a single email, on
-- the day it ends, and both pass emails offered only 30 more days. Of the
-- first seven passes that ended, two were renewed.
--
--   1. A short pass gets pass_expiring too, 2 days before its end («Te quedan
--      2 días»). A longer one keeps its 5 days.
--   2. Both pass emails carry the offer the account's running pass was bought
--      with (payload.offer) and how many days are left (payload.days_left),
--      and their button leads to that same offer's checkout page.
--
-- No new kind and no new switch: lifecycle_emails.kinds.pass_expiring and
-- .pass_expires_today decide, as before.

-- The offer of the account's running pass: the unrefunded pass payment whose
-- period ends last (the newest link of the chain). pass_30 without one (a pass
-- set by hand).
create function public.current_pass_offer(p_user uuid) returns text
language sql stable security definer set search_path = '' as $$
  select coalesce(
    (select cp.offer from public.commercial_payments cp
      where cp.user_id = p_user and public.is_pass_offer(cp.offer) and cp.refunded_at is null
      order by cp.period_end desc, cp.id desc limit 1),
    'pass_30')
$$;

-- How many days before its end a pass says «te quedan N días»: 5, or 2 when
-- the whole chain lasts 10 days or less (5 days before would be 2 days after
-- buying a 7-day pass).
create function public.pass_notice_days(p_user uuid, p_ends_at timestamptz) returns integer
language sql stable security definer set search_path = '' as $$
  select case when public.pass_started_at(p_user) < p_ends_at - interval '10 days' then 5 else 2 end
$$;

-- 20261211's, with the short pass's own window for pass_expiring.
create or replace function public.pass_expiry_eligible(p_user uuid, p_kind text, p_event text) returns boolean
language sql stable security definer set search_path = '' as $$
  select coalesce((
    select public.lifecycle_contact_ok(p.id)
       and p.plan = 'pass'
       and p.plan_expires_at is not null
       and extract(epoch from p.plan_expires_at)::bigint::text = p_event
       and coalesce((select (c.value->>'enabled')::boolean from public.app_config c
                      where c.key = 'commercial_pilot'), false)
       and case p_kind
             when 'pass_expiring' then
               p.plan_expires_at - make_interval(days => public.pass_notice_days(p.id, p.plan_expires_at)) <= now()
               and now() < p.plan_expires_at - make_interval(days => public.pass_notice_days(p.id, p.plan_expires_at) - 1)
             when 'pass_expires_today' then (p.plan_expires_at at time zone 'America/Argentina/Buenos_Aires')::date
                                           = (now() at time zone 'America/Argentina/Buenos_Aires')::date
             else false end
      from public.profiles p where p.id = p_user), false)
$$;

alter function public.claim_lifecycle_emails(text, interval, integer) rename to claim_lifecycle_emails_fifty;

-- The pass emails say what to renew: the running pass's offer, and the days left.
create function public.claim_lifecycle_emails(p_kind text, p_window interval, p_limit integer)
returns setof public.lifecycle_emails
language plpgsql security definer set search_path = '' as $$
declare
  r public.lifecycle_emails;
  v_offer text;
begin
  for r in select * from public.claim_lifecycle_emails_fifty(p_kind, p_window, p_limit) loop
    if r.kind in ('pass_expiring', 'pass_expires_today') then
      v_offer := public.current_pass_offer(r.user_id);
      update public.lifecycle_emails e
         set payload = e.payload || jsonb_build_object('offer', v_offer)
                       || case when r.kind = 'pass_expiring'
                               then jsonb_build_object('days_left',
                                      public.pass_notice_days(r.user_id, (e.payload->>'ends_at')::timestamptz))
                               else '{}'::jsonb end,
             target = '/app/pro?plan=' || v_offer
       where e.id = r.id
      returning * into r;
    end if;
    return next r;
  end loop;
end $$;

revoke all on function public.current_pass_offer(uuid), public.pass_notice_days(uuid, timestamptz),
  public.claim_lifecycle_emails_fifty(text, interval, integer),
  public.claim_lifecycle_emails(text, interval, integer)
  from public, anon, authenticated;
grant execute on function public.claim_lifecycle_emails(text, interval, integer) to service_role;

notify pgrst, 'reload schema';
