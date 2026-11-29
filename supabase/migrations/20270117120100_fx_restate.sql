-- Dólar de hoy (docs/DOLAR_DE_HOY.md): the quote kept current through the day and price_usd of the listings in
-- pesos converted with it.
--
-- listings.price_usd of a listing in pesos stayed at the blue of the day its price was seen, so the medians of
-- comparables() mixed conversions of different days. With app_config.fx_restate.enabled true the worker
-- (pipeline/fx_restate.py) refreshes today's blue row of fx_rates every refresh_minutes and, when it moved
-- min_change_pct from the last rate applied and min_hours went by (or it moved urgent_change_pct, without waiting),
-- sets price_usd = round(price / rate, 2) of the listings in pesos that are active or were seen in the last
-- window_days, in batches of ids. A reconversion rewrites almost every listing in pesos (~200 MB of rows and as
-- much WAL on an 8 GB disk) and the matches are re-scored once a day, so it is not done more often than that. No snapshot, no event, no re-score: the 04:00 one reads the new values.
--
-- * app_config.fx_restate: the switch, inserted off; inert until Juan turns it on in /admin/config. Turning it off
--   is the stop; the way back is `python -m tools.fx_restate --restore` (price_usd of the last price snapshot).
-- * fx_restate_state: one row, the last rate applied and when. A table of its own and not an app_config row because
--   /admin/config lists and edits every app_config row, and this one is written by the worker on every pass.
--   Server only, like fx_rates: RLS on and no grants for the web roles.
set local lock_timeout = '5s';

insert into public.app_config(key, value)
values ('fx_restate', jsonb_build_object('enabled', false, 'refresh_minutes', 60, 'min_change_pct', 0.5,
                                         'min_hours', 20, 'urgent_change_pct', 2, 'window_days', 45))
on conflict (key) do nothing;

create table if not exists public.fx_restate_state (
  id           integer primary key default 1 check (id = 1),
  rate         numeric not null check (rate > 0),
  applied_at   timestamptz not null default now(),
  rows_updated integer not null default 0
);

alter table public.fx_restate_state enable row level security;
revoke all on public.fx_restate_state from anon, authenticated;

comment on table public.fx_restate_state is
  'Dólar de hoy: the last blue rate pipeline/fx_restate.py applied to listings.price_usd (one row). '
  'Written by the worker; tools.fx_restate --restore deletes it.';
