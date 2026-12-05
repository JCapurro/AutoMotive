-- Asistente «¿No sabés qué auto?» (/elegir), versión 1
-- (docs/superpowers/specs/2026-12-05-asistente-elegir-modelo-design.md).
-- NOT APPLIED: Juan reviews docs/model-traits-2026-12-05.csv first.
--
-- * app_config.model_finder: the page's switch, born off.
--   {"enabled": false, "min_supply": 5, "events_per_minute": 300}.
--   min_supply: listings of a model's year band needed to recommend it.
-- * public.model_traits: what the catalog lacks to answer «Que gaste poco» and
--   «Espacio y comodidad»: seats, segment, length and an approximate mixed
--   consumption, per model (one row per make + model, the catalog's spelling).
--   Loaded with AI (source says so) and reviewed by hand (reviewed_at). The
--   rows come in 20270206120100_model_traits_data.sql. Service role only.
-- * public.model_finder_market(zone): per model with a median price in the
--   last 3 weeks of market_stats (group_kind 'model'), its year bands in the
--   zone and in 'todas' (the latest week of each), with the catalog's body
--   types, gearboxes, fuels and timing drive and the model's traits. One call
--   per answer; the web scores it (web/lib/model-finder.ts). Service role only.
--   market_stats prices are confirm_sources only, so the page can print them.
-- * public.log_model_finder_event(name, props): the page's anonymous events,
--   a closed list of names, props up to 1 kB, capped per minute; nothing is
--   written while the switch is off. The search created from a result is
--   logged by the web as model_finder_search_created (the user's own event).
--
-- Rollback: drop the two functions and the table; delete the model_finder row.

insert into public.app_config (key, value)
values ('model_finder', '{"enabled": false, "min_supply": 5, "events_per_minute": 300}'::jsonb)
on conflict (key) do nothing;

create table public.model_traits (
  make          text not null,
  model         text not null,
  seats         smallint check (seats between 1 and 9),
  segment       text check (segment in ('A', 'B', 'C', 'D', 'E', 'F')),
  length_mm     integer check (length_mm between 2000 and 7000),
  fuel_l_100km  numeric(4, 1) check (fuel_l_100km between 2 and 30),
  notes         text,
  source        text not null,
  as_of         date not null,
  reviewed_at   timestamptz,
  updated_at    timestamptz not null default now(),
  primary key (make, model)
);
create unique index model_traits_lower_idx on public.model_traits (lower(make), lower(model));

comment on table public.model_traits is
  'Asistente /elegir: seats, segment (A–F), length and approximate mixed consumption (l/100 km, null for electric) per model, '
  'the most common version sold in Argentina. source: who loaded it (AI or a person); reviewed_at: when a person checked it.';

alter table public.model_traits enable row level security;
revoke all on public.model_traits from public, anon, authenticated;
grant all on public.model_traits to service_role;

create function public.model_finder_market(p_zone text)
returns jsonb
language sql
stable
set search_path = ''
as $$
  with last_week as (
    select max(s.week_start) as w from public.market_stats s where s.group_kind = 'model'
  ), latest as (
    select distinct on (s.make, s.model, s.year_from, s.zone)
           s.make, s.model, s.year_from, s.zone, s.active_count, s.median_price_usd, s.median_days_to_gone
      from public.market_stats s, last_week
     where s.group_kind = 'model'
       and s.week_start > last_week.w - 21
       and s.zone in ('todas', coalesce(p_zone, 'todas'))
       and s.make is not null and s.model is not null and s.year_from is not null
       and s.median_price_usd is not null
     order by s.make, s.model, s.year_from, s.zone, s.week_start desc
  ), models as (
    select lower(l.make) as make, lower(l.model) as model,
           jsonb_agg(jsonb_build_object(
             'year_from', l.year_from, 'zone', l.zone, 'active', l.active_count,
             'median_usd', round(l.median_price_usd), 'days', l.median_days_to_gone
           ) order by l.year_from, l.zone) as bands
      from latest l
     group by 1, 2
  )
  select coalesce(jsonb_agg(jsonb_build_object(
           'make', coalesce(c.make, t.make, initcap(m.make)),
           'model', coalesce(c.model, t.model, initcap(m.model)),
           'body_types', coalesce(to_jsonb(c.body_types), '[]'::jsonb),
           'transmissions', coalesce(to_jsonb(c.transmissions), '[]'::jsonb),
           'fuels', coalesce(to_jsonb(c.fuels), '[]'::jsonb),
           'timing_belt', c.timing_belt,
           'seats', t.seats,
           'segment', t.segment,
           'length_mm', t.length_mm,
           'fuel_l_100km', t.fuel_l_100km,
           'bands', m.bands
         ) order by m.make, m.model), '[]'::jsonb)
    from models m
    left join public.vehicle_catalog c
      on lower(c.make) = m.make and lower(c.model) = m.model and c.trim is null
    left join public.model_traits t
      on lower(t.make) = m.make and lower(t.model) = m.model;
$$;

comment on function public.model_finder_market(text) is
  'Asistente /elegir: every model with a median price in the last 3 weeks of market_stats, its year bands in the zone and in '
  '''todas'' (latest week each), the catalog''s body types, gearboxes, fuels and timing drive, and its model_traits. Service role only.';

revoke all on function public.model_finder_market(text) from public, anon, authenticated;
grant execute on function public.model_finder_market(text) to service_role;

create function public.log_model_finder_event(p_name text, p_props jsonb default '{}'::jsonb)
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_cfg jsonb;
  v_cap integer;
begin
  if p_name is null or p_name not in (
    'model_finder_started', 'model_finder_answered', 'model_finder_results', 'model_finder_search_clicked'
  ) then
    raise exception 'invalid_model_finder_event' using errcode = '22023';
  end if;
  if p_props is null or jsonb_typeof(p_props) <> 'object' or length(p_props::text) > 1000 then
    raise exception 'invalid_model_finder_props' using errcode = '22023';
  end if;

  select value into v_cfg from public.app_config where key = 'model_finder';
  if coalesce((v_cfg ->> 'enabled')::boolean, false) is not true then
    return;
  end if;
  v_cap := coalesce((v_cfg ->> 'events_per_minute')::integer, 300);

  perform pg_advisory_xact_lock(hashtext('public.log_model_finder_event'));
  if (select count(*) from public.events e
       where e.name in ('model_finder_started', 'model_finder_answered', 'model_finder_results', 'model_finder_search_clicked')
         and e.created_at > now() - interval '1 minute') >= v_cap then
    return;
  end if;

  insert into public.events (user_id, name, props) values ((select auth.uid()), p_name, p_props);
end;
$$;

comment on function public.log_model_finder_event(text, jsonb) is
  'Asistente /elegir: the page''s anonymous events (closed list of names, props up to 1 kB, capped per minute by '
  'app_config.model_finder.events_per_minute; nothing while the switch is off).';

revoke all on function public.log_model_finder_event(text, jsonb) from public;
grant execute on function public.log_model_finder_event(text, jsonb) to anon, authenticated, service_role;

notify pgrst, 'reload schema';
