-- TPA-11 (docs/BACKLOG_TUPROXIMOAUTO_2026-12.md): from reading a guide to having a search.
--
-- guide_viewed counts page loads, and robots that run JavaScript load pages too: in December
-- 2026 it counted 1,384 while Vercel, which leaves robots out, saw about 240. So the guides'
-- funnel gets a step only a person gives, and the steps the page now has (its search form is
-- built by tapping, with the model already in it):
--
--   guide_viewed          the page loaded (robots included), as before
--   guide_read            the first touch, mouse move, wheel or key on the page   [new]
--   guide_search_started  the first thing done to the guide's search form         [new]
--   guide_cta_clicked     «Crear mi búsqueda», as before
--   guide_search_created  the search saved within a day of that, written by the web as the
--                         user's own event, like model_finder_search_created      [new]
--
-- 1. log_guide_event(): the two new public names, with the same grants and the same cap per
--    guide (one counter for all its public names).
-- 2. admin_guide_event_counts(): the new steps per guide for /admin/guides. The columns it
--    had keep their names, so the web published before this one reads it the same.
--
-- Rollback: recreate both functions from 20270127120000_guide_prices.sql and
-- 20261205120100_par04_guide_events.sql. Without this migration the new page works and its
-- two new events are lost.

create or replace function public.log_guide_event(p_name text, p_slug_make text, p_slug_model text)
returns void
language plpgsql security definer set search_path = '' as $$
declare
  c_names constant text[] := array['guide_viewed', 'guide_read', 'guide_search_started', 'guide_cta_clicked',
                                   'guide_questions_copied', 'guide_prices_cta_clicked'];
  v_guide record;
  v_cfg jsonb;
  v_minute integer;
  v_hour integer;
begin
  if p_name is null or p_name <> all (c_names) then
    raise exception 'invalid_guide_event' using errcode = '22023';
  end if;
  select g.id, g.make, g.model into v_guide
    from public.model_guides g
   where g.status = 'published' and g.slug_make = p_slug_make and g.slug_model = p_slug_model
   order by g.generation_label nulls first, g.id
   limit 1;
  if not found then
    raise exception 'guide_not_found' using errcode = 'P0002';
  end if;
  select value -> 'events' into v_cfg from public.app_config where key = 'model_guides';
  v_minute := coalesce((v_cfg ->> 'per_guide_minute')::integer, 30);
  v_hour := coalesce((v_cfg ->> 'per_guide_hour')::integer, 300);
  -- One counter per guide (any of its names): past the cap, nothing is written.
  perform pg_advisory_xact_lock(hashtext('public.log_guide_event'), v_guide.id::integer);
  if (select count(*) from public.events e
       where e.name = any (c_names)
         and (e.props ->> 'guide_id') = v_guide.id::text
         and e.created_at > now() - interval '1 minute') >= v_minute
     or (select count(*) from public.events e
          where e.name = any (c_names)
            and (e.props ->> 'guide_id') = v_guide.id::text
            and e.created_at > now() - interval '1 hour') >= v_hour then
    return;
  end if;
  insert into public.events (user_id, name, props)
  values ((select auth.uid()), p_name,
          jsonb_build_object('guide_id', v_guide.id, 'make', v_guide.make, 'model', v_guide.model));
end;
$$;

-- More columns: a function can't change what it returns in place.
drop function public.admin_guide_event_counts(integer);
create function public.admin_guide_event_counts(p_days integer default 30)
returns table (guide_id bigint, viewed bigint, reads bigint, search_started bigint, cta_clicked bigint,
               searches_created bigint, questions_copied bigint)
language sql stable security definer set search_path = '' as $$
  select (e.props ->> 'guide_id')::bigint,
         count(*) filter (where e.name = 'guide_viewed'),
         count(*) filter (where e.name = 'guide_read'),
         count(*) filter (where e.name = 'guide_search_started'),
         count(*) filter (where e.name = 'guide_cta_clicked'),
         count(*) filter (where e.name = 'guide_search_created'),
         count(*) filter (where e.name = 'guide_questions_copied')
    from public.events e
   where e.name in ('guide_viewed', 'guide_read', 'guide_search_started', 'guide_cta_clicked',
                    'guide_search_created', 'guide_questions_copied')
     and e.created_at >= now() - make_interval(days => greatest(1, least(coalesce(p_days, 30), 365)))
     and jsonb_typeof(e.props -> 'guide_id') = 'number'
   group by 1
$$;
comment on function public.admin_guide_event_counts(integer) is
  'PAR-04 and TPA-11: per guide, the steps from loading the page (robots included) to having a search, and the copies of its questions. Service role only.';
revoke all on function public.admin_guide_event_counts(integer) from public, anon, authenticated;
grant execute on function public.admin_guide_event_counts(integer) to service_role;

notify pgrst, 'reload schema';
