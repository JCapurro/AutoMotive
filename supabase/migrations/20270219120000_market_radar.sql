-- TPA-10 (docs/BACKLOG_TUPROXIMOAUTO_2026-12.md), first delivery of PRO-04: the
-- market report, /app/mercado, for the plan with the new key plan_limits.<plan>.market_radar.
--
-- * market_demand: per week, model and zone of market_stats, how many people look for the
--   model in Ese Auto. Searches running, or created in the last demand_days (90), as the
--   agencies' «Qué comprar» counts them; with a zone, the ones whose places reach it, or that
--   look in the whole country. Admins, agencies' members and Pro accounts don't count: it is
--   the demand of the people a reseller sells to. A row is only written from min_demand_n (3)
--   people on, so the table never holds a count of one or two.
-- * refresh_market_demand(week): writes a week's rows (default: the last closed one). The
--   worker calls it after the weekly market_stats run; this migration calls it once, so the
--   report is born with its demand.
-- * market_radar_models(zone) and market_radar(make, model, zone): what the page reads. Only
--   market_stats, market_demand, the catalog's names and app_config: never a live listing or
--   search. Both answer only to a plan with the key.
--
-- The key is born off in Pro: the page, its links and the line on the plan card appear when it
-- is turned on in /admin/config.
--
-- Rollback: turn the key off; to remove it all, drop the four functions and market_demand,
-- and delete plan_limits.pro.market_radar and market_stats.min_demand_n / demand_days.

-- ---------------------------------------------------------------------------
-- Config
-- ---------------------------------------------------------------------------

update public.app_config
   set value = jsonb_set(value, '{pro,market_radar}', 'false'::jsonb, true)
 where key = 'plan_limits' and jsonb_typeof(value -> 'pro') = 'object' and not (value -> 'pro') ? 'market_radar';

update public.app_config
   set value = '{"min_demand_n": 3, "demand_days": 90}'::jsonb || value
 where key = 'market_stats';

-- ---------------------------------------------------------------------------
-- market_demand
-- ---------------------------------------------------------------------------

create table public.market_demand (
  week_start date not null,
  make       text not null,
  model      text not null,
  zone       text not null,
  people     integer not null check (people >= 3),
  searches   integer not null check (searches >= people),
  as_of      timestamptz not null default now(),
  primary key (week_start, make, model, zone)
);

comment on table public.market_demand is
  'TPA-10: how many people look for a model (market_stats'' lowercase make and model) in a zone, per week. '
  'Only from min_demand_n people on. Written by refresh_market_demand(); read through market_radar*().';

alter table public.market_demand enable row level security;
revoke all on public.market_demand from public, anon, authenticated;
grant select on public.market_demand to authenticated;
grant all on public.market_demand to service_role;
create policy "market_demand: admin read" on public.market_demand for select to authenticated
  using (exists (select 1 from public.profiles p where p.id = (select auth.uid()) and p.role = 'admin'));

-- The region of a province and department: the first rule of app_config.market_zones that
-- matches (normalization/zone.py resolve_region, for a place known below its province).
create function public.market_zone_of(p_map jsonb, p_province text, p_department text) returns text
language sql immutable set search_path = '' as $$
  select r.rule ->> 'region'
    from jsonb_array_elements(case when jsonb_typeof(p_map -> 'rules') = 'array' then p_map -> 'rules' else '[]'::jsonb end)
         with ordinality as r(rule, n)
   where r.rule ->> 'province' = p_province
     and (jsonb_typeof(r.rule -> 'departments') is distinct from 'array'
          or exists (select 1 from jsonb_array_elements_text(r.rule -> 'departments') d
                      where lower(d) = lower(p_department)))
   order by r.n
   limit 1
$$;

create function public.refresh_market_demand(p_week date default null) returns integer
language plpgsql security definer set search_path = '' as $$
declare
  v_cfg   jsonb := coalesce((select value from public.app_config where key = 'market_stats'), '{}'::jsonb);
  v_map   jsonb := coalesce((select value from public.app_config where key = 'market_zones'), '{}'::jsonb);
  v_min   integer := greatest(coalesce(public.config_whole_number(v_cfg -> 'min_demand_n', 3, 1000), 3), 3);
  v_days  integer := coalesce(public.config_whole_number(v_cfg -> 'demand_days', 1, 365), 90);
  v_week  date := coalesce(p_week, date_trunc('week', now() at time zone 'America/Argentina/Buenos_Aires')::date - 7);
  v_last  date := (select max(s.week_start) from public.market_stats s where s.group_kind = 'model');
  v_keep  integer := coalesce(public.config_whole_number(
                       (select value -> 'market_stats_weeks' from public.app_config where key = 'retention'), 1, 520), 26);
  v_rows  integer;
begin
  if extract(isodow from v_week) <> 1 then
    raise exception 'week_start_must_be_monday' using errcode = '22023';
  end if;
  perform pg_advisory_xact_lock(hashtext('public.refresh_market_demand'));
  -- As long as market_stats (retention.market_stats_weeks).
  delete from public.market_demand d where d.week_start = v_week or d.week_start < v_week - 7 * v_keep;

  with models as materialized (
    select distinct s.make, s.model
      from public.market_stats s
     where s.group_kind = 'model' and s.week_start > v_last - 28 and s.make is not null and s.model is not null
  ), searches as materialized (
    select sp.id, sp.user_id, m.make, m.model, sp.filters as f, sp.origin_lat, sp.origin_lon, sp.radius_km
      from public.search_profiles sp
      join public.profiles pr on pr.id = sp.user_id
      join models m
        on m.model = lower(btrim(sp.filters ->> 'model'))
       and (coalesce(btrim(sp.filters ->> 'make'), '') = '' or m.make = lower(btrim(sp.filters ->> 'make')))
     where (sp.enabled or sp.created_at >= now() - make_interval(days => v_days))
       and jsonb_typeof(sp.filters -> 'model') = 'string'
       and pr.role <> 'admin'
       and pr.plan <> 'pro'
       and not exists (select 1 from public.dealer_members dm where dm.user_id = sp.user_id)
  ), places as materialized (
    -- As dealer_demand: the search's own place and the ones it adds.
    select s.id, s.origin_lat as lat, s.origin_lon as lon, s.radius_km::double precision as radius
      from searches s
     where s.radius_km > 0 and s.origin_lat is not null and s.origin_lon is not null
    union
    select s.id,
           public.dealer_json_number(e -> 'lat')::double precision,
           public.dealer_json_number(e -> 'lon')::double precision,
           public.dealer_json_number(e -> 'radius_km')::double precision
      from searches s
     cross join lateral jsonb_array_elements(case when jsonb_typeof(s.f -> 'extra_locations') = 'array'
                                                  then s.f -> 'extra_locations' else '[]'::jsonb end) e
     where public.dealer_json_number(e -> 'lat') is not null
       and public.dealer_json_number(e -> 'lon') is not null
       and public.dealer_json_number(e -> 'radius_km') > 0
  ), departments as materialized (
    select d.province_id, d.department, public.market_zone_of(v_map, d.province_id, d.department) as zone
      from (select distinct z.province_id, z.department from public.listing_zones z where z.precision = 'locality') d
  ), points as materialized (
    -- Where there are listings of each region, to 0,01° (1 km).
    select distinct d.zone, round(z.lat::numeric, 2)::double precision as lat, round(z.lon::numeric, 2)::double precision as lon
      from public.listing_zones z
      join departments d on d.province_id is not distinct from z.province_id and d.department is not distinct from z.department
     where z.precision = 'locality' and d.zone is not null
  ), reached as (
    select distinct p.id, t.zone
      from places p
      -- The box only spares haversine_km where it can't be within the radius (1° of latitude is 111 km).
      join points t on abs(t.lat - p.lat) <= p.radius / 110.0
                   and abs(t.lon - p.lon) <= p.radius / (110.0 * greatest(cos(radians(abs(p.lat) + p.radius / 110.0)), 0.01))
                   and public.haversine_km(p.lat, p.lon, t.lat, t.lon) <= p.radius
  ), zoned as (
    select s.id, s.user_id, s.make, s.model, 'todas'::text as zone from searches s
    union all
    select s.id, s.user_id, s.make, s.model, r.zone from searches s join reached r on r.id = s.id
    union all
    -- Without a place, the search looks in the whole country.
    select s.id, s.user_id, s.make, s.model, g.zone
      from searches s
     cross join (select jsonb_object_keys(case when jsonb_typeof(v_map -> 'regions') = 'object'
                                               then v_map -> 'regions' else '{}'::jsonb end) as zone) g
     where not exists (select 1 from places p where p.id = s.id)
  )
  insert into public.market_demand (week_start, make, model, zone, people, searches, as_of)
  select v_week, z.make, z.model, z.zone, count(distinct z.user_id), count(distinct z.id), now()
    from zoned z
   group by z.make, z.model, z.zone
  having count(distinct z.user_id) >= v_min;
  get diagnostics v_rows = row_count;
  return v_rows;
end $$;

comment on function public.refresh_market_demand(date) is
  'TPA-10: replaces a week''s market_demand (default: the last closed week) and drops the weeks older than '
  'retention.market_stats_weeks. The worker calls it after the weekly market_stats run.';

-- ---------------------------------------------------------------------------
-- What the page reads
-- ---------------------------------------------------------------------------

-- The zones, in the map's order, and the models with something to say in the last week:
-- enough listings in the country for a price, or enough people looking.
create function public.market_radar_models(p_zone text default 'todas') returns jsonb
language plpgsql stable security definer set search_path = '' as $$
declare
  v_cfg     jsonb := coalesce((select value from public.app_config where key = 'market_stats'), '{}'::jsonb);
  v_map     jsonb := coalesce((select value from public.app_config where key = 'market_zones'), '{}'::jsonb);
  v_zone    text := case when p_zone is not null and v_map -> 'regions' ? p_zone then p_zone else 'todas' end;
  v_min     integer := greatest(coalesce(public.config_whole_number(v_cfg -> 'min_n' -> 'price', 1, 1000), 8), 3);
  v_min_ppl integer := greatest(coalesce(public.config_whole_number(v_cfg -> 'min_demand_n', 3, 1000), 3), 3);
  v_week    date;
  v_demand  date;
begin
  if not public.my_plan_feature('market_radar') then
    raise exception 'plan_feature_unavailable' using errcode = '42501';
  end if;
  select max(s.week_start) into v_week from public.market_stats s where s.group_kind = 'model';
  select max(d.week_start) into v_demand from public.market_demand d where d.week_start > v_week - 21;

  return jsonb_build_object(
    'week_start', v_week,
    'zone', v_zone,
    'zones', coalesce((
      select jsonb_agg(jsonb_build_object('id', g.key, 'label', g.value)
                       order by (select min(r.n) from jsonb_array_elements(v_map -> 'rules') with ordinality r(rule, n)
                                  where r.rule ->> 'region' = g.key), g.key)
        from jsonb_each_text(v_map -> 'regions') g), '[]'::jsonb),
    'models', coalesce((
      with supply as (
        select s.make, s.model,
               sum(s.active_count) filter (where s.zone = 'todas') as country,
               coalesce(sum(s.active_count) filter (where s.zone = v_zone), 0) as here
          from public.market_stats s
         where s.group_kind = 'model' and s.week_start = v_week and s.zone in ('todas', v_zone)
           and s.make is not null and s.model is not null
         group by s.make, s.model
      ), demand as (
        select d.make, d.model,
               max(d.people) filter (where d.zone = v_zone) as here,
               max(d.people) as anywhere
          from public.market_demand d
         where d.week_start = v_demand and d.zone in ('todas', v_zone) and d.people >= v_min_ppl
         group by d.make, d.model
      )
      select jsonb_agg(jsonb_build_object(
               'make', coalesce(c.make, initcap(s.make)), 'model', coalesce(c.model, initcap(s.model)),
               'active', s.here, 'people', d.here)
             order by lower(coalesce(c.make, s.make)), lower(coalesce(c.model, s.model)))
        from supply s
        left join demand d on d.make = s.make and d.model = s.model
        left join lateral (select v.make, v.model from public.vehicle_catalog v
                            where lower(v.make) = s.make and lower(v.model) = s.model and v.trim is null
                            limit 1) c on true
       where s.country >= v_min or d.anywhere is not null), '[]'::jsonb));
end $$;

comment on function public.market_radar_models(text) is
  'TPA-10: the zones and the models of the market report, with the listings and people looking in a zone. Aggregates only, for a plan with market_radar.';

-- A model in a zone: people looking, the last 8 weeks' counts and, per 2-year band, the
-- published prices and how long the listings stay published. null for a model without stats.
create function public.market_radar(p_make text, p_model text, p_zone text default 'todas') returns jsonb
language plpgsql stable security definer set search_path = '' as $$
declare
  v_cfg      jsonb := coalesce((select value from public.app_config where key = 'market_stats'), '{}'::jsonb);
  v_map      jsonb := coalesce((select value from public.app_config where key = 'market_zones'), '{}'::jsonb);
  v_zone     text := case when p_zone is not null and v_map -> 'regions' ? p_zone then p_zone else 'todas' end;
  v_min      integer := greatest(coalesce(public.config_whole_number(v_cfg -> 'min_n' -> 'price', 1, 1000), 8), 3);
  v_min_days integer := greatest(coalesce(public.config_whole_number(v_cfg -> 'min_n' -> 'days', 1, 1000), 5), 3);
  v_min_ppl  integer := greatest(coalesce(public.config_whole_number(v_cfg -> 'min_demand_n', 3, 1000), 3), 3);
  v_ppl_days integer := coalesce(public.config_whole_number(v_cfg -> 'demand_days', 1, 365), 90);
  v_band     integer := coalesce(public.config_whole_number(v_cfg -> 'year_band', 1, 20), 2);
  v_make     text := lower(btrim(p_make));
  v_model    text := lower(btrim(p_model));
  v_week     date;
  v_demand   date;
begin
  if not public.my_plan_feature('market_radar') then
    raise exception 'plan_feature_unavailable' using errcode = '42501';
  end if;
  select max(s.week_start) into v_week from public.market_stats s where s.group_kind = 'model';
  if v_week is null or not exists (select 1 from public.market_stats s
                                    where s.group_kind = 'model' and s.make = v_make and s.model = v_model
                                      and s.zone = 'todas' and s.week_start > v_week - 56) then
    return null;
  end if;
  select max(d.week_start) into v_demand from public.market_demand d where d.week_start > v_week - 21;

  return (
    select jsonb_build_object(
      'make', coalesce(c.make, initcap(v_make)),
      'model', coalesce(c.model, initcap(v_model)),
      'zone', v_zone,
      'week_start', v_week,
      'min_n', jsonb_build_object('price', v_min, 'days', v_min_days, 'people', v_min_ppl),
      -- null when fewer than the minimum look for it: never one or two.
      'people', (select d.people from public.market_demand d
                  where d.week_start = v_demand and d.make = v_make and d.model = v_model and d.zone = v_zone
                    and d.people >= v_min_ppl),
      'people_as_of', (select (max(d.as_of) at time zone 'America/Argentina/Buenos_Aires')::date
                         from public.market_demand d where d.week_start = v_demand),
      'people_days', v_ppl_days,
      'weeks', (
        select coalesce(jsonb_agg(jsonb_build_object('week_start', w.day, 'active', t.active, 'new', t.new, 'gone', t.gone)
                                  order by w.day), '[]'::jsonb)
          from (select v_week - 7 * k as day from generate_series(0, 7) k) w
         cross join lateral (
           select coalesce(sum(s.active_count), 0) as active, coalesce(sum(s.new_count), 0) as new,
                  coalesce(sum(s.gone_count), 0) as gone
             from public.market_stats s
            where s.week_start = w.day and s.group_kind = 'model' and s.make = v_make and s.model = v_model
              and s.zone = v_zone) t
         -- A week the job didn't compute is left out, not a zero.
         where exists (select 1 from public.market_stats s where s.week_start = w.day and s.group_kind = 'model')),
      'bands', (
        select coalesce(jsonb_agg(jsonb_build_object(
                 'year_from', b.year_from, 'year_to', b.year_from + v_band - 1,
                 'active', b.active_count, 'price_n', b.price_n,
                 'median', case when b.price_n >= v_min then b.median_price_usd end,
                 'p25', case when b.price_n >= v_min then b.p25_price_usd end,
                 'p75', case when b.price_n >= v_min then b.p75_price_usd end,
                 'country_median', case when v_zone <> 'todas' and b.price_n >= v_min and a.price_n >= v_min
                                        then a.median_price_usd end,
                 'days', d.days) order by b.year_from desc), '[]'::jsonb)
          from public.market_stats b
          left join public.market_stats a
            on a.week_start = b.week_start and a.group_kind = 'model' and a.make = b.make and a.model = b.model
           and a.year_from = b.year_from and a.zone = 'todas'
          -- Few listings end in one week: the last of the 4 weeks with enough of them.
          left join lateral (
            select jsonb_build_object('median', s.median_days_to_gone, 'n', s.days_n, 'week_start', s.week_start) as days
              from public.market_stats s
             where s.group_kind = 'model' and s.make = b.make and s.model = b.model and s.year_from = b.year_from
               and s.zone = b.zone and s.week_start > v_week - 28 and s.week_start <= v_week
               and s.days_n >= v_min_days and s.median_days_to_gone is not null
             order by s.week_start desc
             limit 1) d on true
         where b.week_start = v_week and b.group_kind = 'model' and b.make = v_make and b.model = v_model
           and b.zone = v_zone and b.active_count > 0))
      from (select 1) one
      left join lateral (select v.make, v.model from public.vehicle_catalog v
                          where lower(v.make) = v_make and lower(v.model) = v_model and v.trim is null
                          limit 1) c on true);
end $$;

comment on function public.market_radar(text, text, text) is
  'TPA-10: the market report of a model in a zone (people looking, weekly counts, published prices and days published per year band). Aggregates only, for a plan with market_radar.';

revoke all on function public.market_zone_of(jsonb, text, text), public.refresh_market_demand(date)
  from public, anon, authenticated;
grant execute on function public.market_zone_of(jsonb, text, text), public.refresh_market_demand(date) to service_role;
revoke all on function public.market_radar_models(text), public.market_radar(text, text, text) from public, anon;
grant execute on function public.market_radar_models(text), public.market_radar(text, text, text) to authenticated;

-- The first snapshot, so the report is born with its demand (nothing on a new database).
select public.refresh_market_demand();

notify pgrst, 'reload schema';
