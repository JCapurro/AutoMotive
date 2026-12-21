-- Post-trial emails lead to the 7-day pass (docs/MAILS_DE_PLAN.md, «Secuencia
-- post-prueba»). trial_ended, bonus_trial_ended and count_after_expiry offered
-- only the 30-day pass ($15.000) and landed on /app/pro?plan=pass_30. Measured
-- 22/11–21/12/2026: 1.271 of them sent, 43 clicks, nobody picked a plan; 8 of
-- the 11 first payments were the 7-day pass, and trial_complete, which names
-- it first, got 2 payments out of 14 clicks.
--
-- While app_config.pro_offer has a usable 7-day pass, those three kinds carry
-- payload.offer = 'pass_7' and land on /app/pro?plan=pass_7. The worker names
-- both prices only with that payload (notifications/templates.py), so an email
-- claimed before this migration keeps its 30-day copy and target.

alter function public.claim_lifecycle_emails(text, interval, integer) rename to claim_lifecycle_emails_renewal;

create function public.claim_lifecycle_emails(p_kind text, p_window interval, p_limit integer)
returns setof public.lifecycle_emails
language plpgsql security definer set search_path = '' as $$
declare
  r public.lifecycle_emails;
  v_price jsonb := (select value -> 'pass_7' from public.app_config where key = 'pro_offer');
  -- The 7-day pass, in pesos, as the plans page charges it (in_moment_offer's check).
  v_week boolean := coalesce(jsonb_typeof(v_price) = 'object' and v_price ->> 'currency' = 'ARS'
                             and jsonb_typeof(v_price -> 'amount') = 'number' and (v_price ->> 'amount')::numeric > 0
                             and jsonb_typeof(v_price -> 'days') = 'number', false);
begin
  for r in select * from public.claim_lifecycle_emails_renewal(p_kind, p_window, p_limit) loop
    if v_week and r.kind in ('trial_ended', 'bonus_trial_ended', 'count_after_expiry') then
      update public.lifecycle_emails e
         set payload = e.payload || jsonb_build_object('offer', 'pass_7'),
             target = '/app/pro?plan=pass_7'
       where e.id = r.id
      returning * into r;
    end if;
    return next r;
  end loop;
end $$;

revoke all on function public.claim_lifecycle_emails_renewal(text, interval, integer),
  public.claim_lifecycle_emails(text, interval, integer)
  from public, anon, authenticated;
grant execute on function public.claim_lifecycle_emails(text, interval, integer) to service_role;

notify pgrst, 'reload schema';
