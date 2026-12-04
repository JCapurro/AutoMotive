-- price_lookup_find: a pasted link timed out in production (8 s statement
-- timeout). With `case when p_external_id …` in the where clause the unique
-- index (source, external_id) was only used for `source`, so every lookup read
-- all of that source's listings. One branch per case: by id it is an index
-- hit; by URL it still reads the source's rows, as before. Same result.
--
-- Rollback: recreate the function from 20270203120000_price_lookup.sql.

create or replace function public.price_lookup_find(p_source text, p_external_id text, p_url_key text)
returns bigint
language sql
stable
set search_path = ''
as $$
  select m.id
    from (
      select l.id, l.status, l.last_seen_at
        from public.listings l
        join public.sources s on s.id = l.source
       where p_external_id is not null
         and l.source = p_source
         and l.external_id = p_external_id
         and s.enabled
         and l.source <> 'directo'
      union all
      select l.id, l.status, l.last_seen_at
        from public.listings l
        join public.sources s on s.id = l.source
       where p_external_id is null
         and l.source = p_source
         and s.enabled
         and l.source <> 'directo'
         and lower(regexp_replace(split_part(split_part(l.url, '#', 1), '?', 1),
                                  '^https?://(www\.)?|/+$', '', 'gi')) = lower(p_url_key)
    ) m
   order by (m.status = 'active') desc, m.last_seen_at desc
   limit 1
$$;
