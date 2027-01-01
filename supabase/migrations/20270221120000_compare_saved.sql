-- TPA-13 (docs/BACKLOG_TUPROXIMOAUTO_2026-12.md): 2 to 4 saved cars side by side,
-- /app/saved/comparar, for the plans with the new key plan_limits.<plan>.compare_saved.
--
-- It is born on in Particular and Pro. The trial doesn't have the key: it sees what comparing
-- does and which plans have it. The web published before this one ignores the key, so nothing
-- changes until the new one is out. Each plan's key is turned on and off in /admin/config.
--
-- The page reads only what the account could already read (its saved listings, its matches and
-- listing_price_tracks), so there is no new function or grant: my_plan_feature decides.
--
-- Rollback: turn the key off in the plans, or delete it from both.

update public.app_config
   set value = jsonb_set(value, '{pass,compare_saved}', 'true'::jsonb, true)
 where key = 'plan_limits' and jsonb_typeof(value -> 'pass') = 'object' and not (value -> 'pass') ? 'compare_saved';

update public.app_config
   set value = jsonb_set(value, '{pro,compare_saved}', 'true'::jsonb, true)
 where key = 'plan_limits' and jsonb_typeof(value -> 'pro') = 'object' and not (value -> 'pro') ? 'compare_saved';
