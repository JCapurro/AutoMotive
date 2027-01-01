-- TPA-14 (docs/BACKLOG_TUPROXIMOAUTO_2026-12.md): «Ya podés ver a cuánto publicar tu auto»,
-- one email to each account that answered «Sí» to «¿Tenés que vender tu auto actual para
-- comprar?» and asked to be told when the reference of published prices existed
-- (sell_intent.wants_notice). The reference is /a-cuanto-publico-mi-auto.
--
-- A new plan email kind, sell_reference_ready, off until Juan approves its text
-- (lifecycle_emails.kinds, /admin/config; a missing key doesn't send it either). Once per
-- account: one event_key. Only while the page answers (price_check and price_lookup on), and
-- never to an account that unsubscribed or changed its answer: checked when claiming and again
-- just before sending.
--
-- Additive: the current worker never asks for this kind and keeps working.
-- Rollback: turn the kind off. What is still pending is skipped.
set local lock_timeout = '5s';

alter table public.lifecycle_emails drop constraint lifecycle_emails_kind_check;
alter table public.lifecycle_emails add constraint lifecycle_emails_kind_check
  check (kind in ('trial_no_matches', 'trial_ended', 'pass_expiring', 'pass_expires_today',
                  'count_after_expiry', 'search_activated',
                  'search_abandoned', 'search_not_started', 'search_feedback',
                  'bonus_trial_offer', 'bonus_trial_ending', 'bonus_trial_ended',
                  'trial_complete', 'winback_seen_car', 'winback_found', 'sell_reference_ready'));

update public.app_config
   set value = jsonb_set(value, '{kinds}', coalesce(value->'kinds', '{}') || '{"sell_reference_ready": false}')
 where key = 'lifecycle_emails' and not coalesce(value->'kinds', '{}') ? 'sell_reference_ready';

-- Who gets it. The kind explicitly on and the page's two switches, as web/lib/price-lookup-server.ts priceLookupOn.
create function public.sell_reference_eligible(p_user uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select coalesce((select c.value->'enabled' is distinct from 'false'::jsonb
                      and c.value #> '{kinds,sell_reference_ready}' = 'true'::jsonb
                     from public.app_config c where c.key = 'lifecycle_emails'), false)
     and (select count(*) from public.app_config c
           where c.key in ('price_check', 'price_lookup') and c.value->'enabled' = 'true'::jsonb) = 2
     and public.lifecycle_contact_ok(p_user)
     and exists (select 1 from public.sell_intent s where s.user_id = p_user and s.answer = 'yes' and s.wants_notice)
$$;

alter function public.lifecycle_email_eligible(bigint) rename to lifecycle_email_eligible_winback;
create function public.lifecycle_email_eligible(p_id bigint) returns boolean
language sql stable security definer set search_path = '' as $$
  select case e.kind when 'sell_reference_ready' then public.sell_reference_eligible(e.user_id)
                     else public.lifecycle_email_eligible_winback(p_id) end
    from public.lifecycle_emails e where e.id = p_id
$$;

-- p_window doesn't apply: the one who asked first may have waited for weeks.
alter function public.claim_lifecycle_emails(text, interval, integer) rename to claim_lifecycle_emails_winback;
create function public.claim_lifecycle_emails(p_kind text, p_window interval, p_limit integer)
returns setof public.lifecycle_emails
language plpgsql security definer set search_path = '' as $$
begin
  if p_kind is distinct from 'sell_reference_ready' then
    return query select * from public.claim_lifecycle_emails_winback(p_kind, p_window, p_limit);
    return;
  end if;
  return query
    insert into public.lifecycle_emails (user_id, kind, event_key, payload, target)
    select s.user_id, p_kind, 'reference', '{}'::jsonb, '/a-cuanto-publico-mi-auto'
      from public.sell_intent s
     where s.wants_notice
       and not exists (select 1 from public.lifecycle_emails e where e.user_id = s.user_id and e.kind = p_kind)
       and public.sell_reference_eligible(s.user_id)
     order by s.wants_notice_at, s.user_id
     limit greatest(coalesce(p_limit, 0), 0)
    on conflict (user_id, kind, event_key) do nothing
    returning *;
end $$;

revoke all on function public.sell_reference_eligible(uuid), public.lifecycle_email_eligible_winback(bigint),
  public.lifecycle_email_eligible(bigint), public.claim_lifecycle_emails_winback(text, interval, integer),
  public.claim_lifecycle_emails(text, interval, integer) from public, anon, authenticated, service_role;
grant execute on function public.lifecycle_email_eligible(bigint), public.claim_lifecycle_emails(text, interval, integer)
  to service_role;

notify pgrst, 'reload schema';
