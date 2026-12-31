-- Every plan searches in as many zones as it needs, and Pro gets the total cost
-- estimate too (Juan, 30/12/2026; docs/BACKLOG_TUPROXIMOAUTO_2026-12.md, TPA-01
-- and TPA-02). With the second, «Todo lo de Particular, más:» on Pro's card is true.

-- The trial had 3 (20261115120000). null, not an absent key: absent is «the
-- web's default», which was 3 in the web deployed before this change. Only that
-- 3 is lifted: a cap somebody set from /admin/config stays.
update public.app_config
   set value = jsonb_set(value, '{free,max_locations}', 'null'::jsonb)
 where key = 'plan_limits' and value #> '{free,max_locations}' = '3'::jsonb;

-- PAR-01 left Pro out because PRO-02's margin already counts its transfer; both
-- are on the listing page: the cost for whoever buys it, the margin to resell it.
update public.app_config
   set value = jsonb_set(value, '{pro,total_cost}', 'true'::jsonb)
 where key = 'plan_limits' and jsonb_typeof(value->'pro') = 'object' and not (value->'pro' ? 'total_cost');
