-- Backfill: une los clones de Facebook ya guardados, como lo hará el worker con
-- app_config.repost.clone_sources = ["facebook"] (db/repos/listings.find_clone_of).
-- NO correr sin el OK de Juan. Va junto con prender clone_sources; el índice de
-- 20270130120000 no hace falta para esto.
--
-- Cada aviso de Facebook sin probable_repost_of, visto por primera vez en los
-- últimos 60 días (app_config.repost.window_days), apunta al primero de su
-- familia (misma marca, modelo, título sin el año del principio, precio y
-- moneda; los km no se contradicen en más de 10 %), o al original de ese
-- primero si ya tenía uno. El primero de cada familia queda como está.
-- comparable_listings() cuenta entonces una sola vez cada familia; los
-- matches.price_ref se rehacen en el re-score nocturno.
--
-- Deshacer: guardar antes los ids (paso 2 los deja en clone_backfill_ids) y
--   update public.listings set probable_repost_of = null
--    where id in (select id from public.clone_backfill_ids);

-- Correr solo el paso 1 para medir; el 2 escribe.

-- 1. Cuántos (solo lectura).
with fb as (
  select l.id, l.first_seen_at, l.mileage_km, l.probable_repost_of,
         lower(l.make) mk, lower(l.model) md, l.price, l.currency,
         btrim(regexp_replace(lower(regexp_replace(btrim(l.title), '\s+', ' ', 'g')), '^(19|20)\d\d\s+', '')) tk
    from public.listings l
   where l.source = 'facebook' and l.make is not null and l.model is not null and l.price > 0
     and l.currency is not null and l.title is not null
     and l.first_seen_at >= now() - interval '60 days'),
link as (
  -- the first earlier member of the family whose km do not contradict
  select distinct on (x.id) x.id, coalesce(o.probable_repost_of, o.id) as original
    from fb x
    join fb o on o.mk = x.mk and o.md = x.md and o.price = x.price and o.currency = x.currency and o.tk = x.tk
   where x.probable_repost_of is null and o.tk <> ''
     and (o.first_seen_at, o.id) < (x.first_seen_at, x.id)
     and (o.mileage_km is null or x.mileage_km is null
          or abs(o.mileage_km - x.mileage_km) <= greatest(o.mileage_km, x.mileage_km) * 0.10)
   order by x.id, o.first_seen_at, o.id)
select count(*) as to_link, count(*) filter (where l.status = 'active') as active_to_link,
       count(distinct original) as families
  from link join public.listings l using (id);


-- 2. Escribir (con OK). Una transacción; revisar el conteo antes del commit.
-- La tabla clone_backfill_ids queda para deshacer; borrarla cuando ya no haga falta.
begin;
create table public.clone_backfill_ids as
with fb as (
  select l.id, l.first_seen_at, l.mileage_km, l.probable_repost_of,
         lower(l.make) mk, lower(l.model) md, l.price, l.currency,
         btrim(regexp_replace(lower(regexp_replace(btrim(l.title), '\s+', ' ', 'g')), '^(19|20)\d\d\s+', '')) tk
    from public.listings l
   where l.source = 'facebook' and l.make is not null and l.model is not null and l.price > 0
     and l.currency is not null and l.title is not null
     and l.first_seen_at >= now() - interval '60 days'),
link as (
  -- the first earlier member of the family whose km do not contradict
  select distinct on (x.id) x.id, coalesce(o.probable_repost_of, o.id) as original
    from fb x
    join fb o on o.mk = x.mk and o.md = x.md and o.price = x.price and o.currency = x.currency and o.tk = x.tk
   where x.probable_repost_of is null and o.tk <> ''
     and (o.first_seen_at, o.id) < (x.first_seen_at, x.id)
     and (o.mileage_km is null or x.mileage_km is null
          or abs(o.mileage_km - x.mileage_km) <= greatest(o.mileage_km, x.mileage_km) * 0.10)
   order by x.id, o.first_seen_at, o.id)
select id, original from link;
update public.listings l set probable_repost_of = b.original
  from public.clone_backfill_ids b where l.id = b.id and l.probable_repost_of is null;
-- select count(*) from public.clone_backfill_ids;  -- debe dar el to_link del paso 1
-- commit;  (o rollback;)
