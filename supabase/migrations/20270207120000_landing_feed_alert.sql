-- Home «Cómo funciona», step 3: one alert as it arrives, from a real listing.
--
-- landing_feed() gains `alert`: one listing flagged «high» in the last 24 h,
-- held to the same bar as the hero's rows (solid price reference, no serious
-- flag), with the first two seller questions its match carries
-- (matches.question_origins, the alert email's order) minus the ones every
-- seller gets (greeting, available, holder: intelligence/seller_questions.py
-- GENERIC_KEYS). A listing the hero's list already shows is used only when no
-- other one qualifies, and one of a model the list shows only after the rest:
-- a repost of a listed car (same car, another id) would read as a repeat.
-- Null when none has two such questions: the page then shows its fixed
-- example, labelled «Ejemplo».
--
-- Nothing of the seller and nothing that is Pro-only (margin, contact
-- message) leaves the function. `rows` and `models` are unchanged.

create or replace function public.landing_feed()
returns jsonb
language sql stable security definer set search_path = '' as $$
  with flagged as (
    select distinct on (l.id)
           l.id, l.make, l.model, l.trim, l.year, l.mileage_km, l.price_usd, l.price_partial,
           l.source, l.location_text, l.first_seen_at, m.price_ref, m.red_flags, m.question_origins
      from public.listings l
      join public.matches m on m.listing_id = l.id
     where l.first_seen_at > now() - interval '24 hours'
       and l.status = 'active'
       and l.source <> 'directo'
       and m.level = 'high'
     order by l.id, m.score desc
  ), sound as (
    select f.*
      from flagged f
     where f.make is not null and f.model is not null and f.year is not null
       and f.mileage_km is not null and f.price_usd is not null
       and f.price_partial is not true
       and jsonb_typeof(f.price_ref -> 'n') = 'number'
       and jsonb_typeof(f.price_ref -> 'median') = 'number'
       and jsonb_typeof(f.price_ref -> 'diff_pct') = 'number'
       and (f.price_ref ->> 'n')::numeric >= 8
       and (f.price_ref ->> 'median')::numeric > f.price_usd
       and (f.price_ref ->> 'diff_pct')::numeric between 8 and 30
       and not exists (
         select 1
           from jsonb_array_elements(case when jsonb_typeof(f.red_flags) = 'array' then f.red_flags else '[]'::jsonb end) flag
          where coalesce(flag ->> 'id', '') not in ('no_service', 'no_owners', 'short_description', 'no_timing_belt')
       )
  ), solid as (
    select distinct on (s.make, s.model) s.*
      from sound s
     order by s.make, s.model, s.first_seen_at desc
  ), shown as (
    select * from solid order by first_seen_at desc limit 4
  ), asked as (
    select s.id,
           (select jsonb_agg(q.value ->> 'text' order by q.n)
              from jsonb_array_elements(case when jsonb_typeof(s.question_origins) = 'array' then s.question_origins else '[]'::jsonb end)
                   with ordinality q(value, n)
             where jsonb_typeof(q.value -> 'text') = 'string'
               and btrim(q.value ->> 'text') <> ''
               and coalesce(q.value ->> 'key', '') not in ('greeting', 'available', 'holder')) as questions
      from sound s
  ), alert as (
    select s.*, jsonb_path_query_array(a.questions, '$[0 to 1]') as questions
      from sound s
      join asked a on a.id = s.id
     where jsonb_array_length(coalesce(a.questions, '[]'::jsonb)) >= 2
     order by (s.id in (select id from shown)),
              ((s.make, s.model) in (select sh.make, sh.model from shown sh)),
              s.first_seen_at desc
     limit 1
  ), models as (
    select sp.filters ->> 'make' as make, sp.filters ->> 'model' as model, count(distinct sp.user_id) as people
      from public.search_profiles sp
     where sp.created_at > now() - interval '30 days'
       and coalesce(sp.filters ->> 'make', '') <> ''
       and coalesce(sp.filters ->> 'model', '') <> ''
     group by 1, 2
    having count(distinct sp.user_id) >= 3
     order by people desc, 1, 2
     limit 10
  )
  select jsonb_build_object(
    'flagged_24h', (select count(*) from flagged),
    'rows', coalesce((
      select jsonb_agg(jsonb_build_object(
               'make', s.make, 'model', s.model, 'trim', s.trim, 'year', s.year,
               'km', s.mileage_km, 'usd', round(s.price_usd),
               'median', round((s.price_ref ->> 'median')::numeric),
               'n', (s.price_ref ->> 'n')::numeric,
               'where', s.location_text, 'source', s.source, 'seen_at', s.first_seen_at
             ) order by s.first_seen_at desc)
        from shown s), '[]'::jsonb),
    'alert', (
      select jsonb_build_object(
               'make', a.make, 'model', a.model, 'trim', a.trim, 'year', a.year,
               'km', a.mileage_km, 'usd', round(a.price_usd),
               'median', round((a.price_ref ->> 'median')::numeric),
               'n', (a.price_ref ->> 'n')::numeric,
               'where', a.location_text, 'source', a.source, 'seen_at', a.first_seen_at,
               'questions', a.questions)
        from alert a),
    'models', coalesce((
      select jsonb_agg(jsonb_build_object('make', mo.make, 'model', mo.model) order by mo.people desc, mo.make, mo.model)
        from models mo), '[]'::jsonb)
  );
$$;

comment on function public.landing_feed() is
  'Landing hero: listings flagged «high» in the last 24 h (count and up to four solid ones), one of them as an alert with two seller questions (step 3 of «Cómo funciona»), and the most searched models. Service role only; the web caches it.';

revoke all on function public.landing_feed() from public, anon, authenticated;
grant execute on function public.landing_feed() to service_role;
