-- Oferta en el momento (docs/superpowers/specs/2026-11-29-oferta-en-el-momento-design.md,
-- aprobada por Juan el 29/11/2026).
--
-- The six payments of November happened while the person was looking at cars,
-- and the trial's pay notice only shows at 50 listings. This brings the pass
-- offer to where the person is once an alert reached them, in three pieces,
-- each with its own switch so it can be turned on and measured alone:
--
--   email         a line under the car of a match alert, from the account's
--                 2nd alert on (the worker adds it at send time);
--   interstitial  /r/<id> for an email-only account without a session: a
--                 public page with the car and two buttons instead of going
--                 straight to the source;
--   detail_card   a small card on the listing page reached from an alert
--                 (?n=), once per day and account.
--
-- 1. app_config.in_moment_offer: the three switches, all off. With every
--    switch off nothing changes.
-- 2. in_moment_offer(user, piece): whether that piece applies to the account
--    right now, and the 7-day pass's price from app_config.pro_offer (never a
--    fixed one). Null when it doesn't. Service role only: the worker and the
--    web's server call it; nothing of an account reaches anon.
--
-- Only accounts on the free plan (in their trial or without a plan): paid
-- plans and admins never see it.
--
-- Rollback: set the switches to false (the row stays), or
--   drop function public.in_moment_offer(uuid, text);
--   delete from public.app_config where key = 'in_moment_offer';
--
-- Depends on: 20261111120000_bonus_trial (plan_limits_for), core schema
-- (notifications, events, app_config.pro_offer).

insert into public.app_config (key, value)
values ('in_moment_offer', '{"email": false, "interstitial": false, "detail_card": false}'::jsonb)
on conflict (key) do nothing;

create function public.in_moment_offer(p_user uuid, p_piece text)
returns jsonb
language plpgsql stable security definer set search_path = '' as $$
declare
  v_switch jsonb := (select value from public.app_config where key = 'in_moment_offer');
  v_price  jsonb := (select value -> 'pass_7' from public.app_config where key = 'pro_offer');
  v_amount numeric;
  v_days   integer;
begin
  if p_user is null or p_piece not in ('email', 'interstitial', 'detail_card') then
    return null;
  end if;
  if coalesce(v_switch ->> p_piece, 'false') <> 'true' then
    return null;
  end if;
  -- Free plan: in the trial or without one. Admins resolve to 'pro'.
  if coalesce(public.plan_limits_for(p_user) ->> 'plan', 'free') <> 'free' then
    return null;
  end if;
  -- The 7-day pass, in pesos, as the plans page charges it.
  if jsonb_typeof(v_price) <> 'object' or v_price ->> 'currency' <> 'ARS'
     or jsonb_typeof(v_price -> 'amount') <> 'number' or jsonb_typeof(v_price -> 'days') <> 'number' then
    return null;
  end if;
  v_amount := (v_price ->> 'amount')::numeric;
  v_days := (v_price ->> 'days')::numeric::integer;
  if v_amount <= 0 or v_days <= 0 then
    return null;
  end if;
  -- The email: from the 2nd alert emailed to the account (the first one shows
  -- that it works). Counted on the email channel: the same alert's Telegram or
  -- inbox copy, sent a moment earlier, is not a previous alert.
  if p_piece = 'email' and not exists (
    select 1 from public.notifications n
     where n.user_id = p_user and n.status = 'sent' and n.channel = 'email'
       and n.kind in ('new_match', 'opportunity', 'price_drop', 'digest')) then
    return null;
  end if;
  -- The card: once per day (Argentina) and account.
  if p_piece = 'detail_card' and exists (
    select 1 from public.events e
     where e.user_id = p_user and e.name = 'in_moment_offer_viewed'
       and e.props ->> 'piece' = 'detail_card'
       and e.created_at >= (date_trunc('day', now() at time zone 'America/Argentina/Buenos_Aires')
                            at time zone 'America/Argentina/Buenos_Aires')) then
    return null;
  end if;
  return jsonb_build_object('plan', 'pass_7', 'amount', v_amount, 'currency', 'ARS', 'days', v_days);
end $$;

revoke all on function public.in_moment_offer(uuid, text) from public, anon, authenticated;
grant execute on function public.in_moment_offer(uuid, text) to service_role;
