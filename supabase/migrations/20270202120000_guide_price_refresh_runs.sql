-- Guías: the daily refresh of «precios publicados» (worker: pipeline/guide_prices.py).
--
-- The guides compute their price table when the page is regenerated (ISR, an
-- hour), and a copy older than that is still served to the next visitor: on a
-- guide with no visits it can be days old. Once a day the worker asks for every
-- published guide, checks its table is dated today and records the run here.
-- The last row is also how it knows today's run happened (restarts included).

create table public.guide_price_refresh_runs (
  id           bigint generated always as identity primary key,
  started_at   timestamptz not null,
  finished_at  timestamptz not null default now(),
  status       text not null check (status in ('ok', 'failed')),
  pages        integer not null default 0,   -- published guides asked for
  with_block   integer not null default 0,   -- table dated today
  without_data integer not null default 0,   -- no table, and the database has none either
  problems     jsonb not null default '[]'::jsonb,
  error        text
);
create index guide_price_refresh_runs_finished_idx on public.guide_price_refresh_runs (finished_at desc);

comment on table public.guide_price_refresh_runs is
  'Guías: each run of the daily price refresh (worker: pipeline/guide_prices.py). status failed: some guide in problems, or the run itself broke (error).';

alter table public.guide_price_refresh_runs enable row level security;
revoke all on public.guide_price_refresh_runs from public, anon, authenticated;
grant select on public.guide_price_refresh_runs to authenticated;
grant all on public.guide_price_refresh_runs to service_role;
create policy "guide_price_refresh_runs: admin read" on public.guide_price_refresh_runs for select to authenticated
  using (exists (select 1 from public.profiles p where p.id = (select auth.uid()) and p.role = 'admin'));

notify pgrst, 'reload schema';
