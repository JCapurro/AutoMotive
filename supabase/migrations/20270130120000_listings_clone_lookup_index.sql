-- Facebook clones (2026-12-03): the worker's find_clone_of (worker/db/repos/listings.py)
-- looks, for each new listing of app_config.repost.clone_sources, for an earlier one of
-- the same make, model and price. Without this index it reads every listing of the
-- model (7.714 rows for the Peugeot 208) to keep the few with that exact price; with
-- it, those few. The worker works without the index too, only slower.
--
-- NOT applied. Apply in production CONCURRENTLY, outside a transaction and without
-- lock_timeout, before turning clone_sources on (with Juan's OK):
--   CREATE INDEX CONCURRENTLY IF NOT EXISTS listings_make_model_price_idx
--       ON public.listings (lower(make), lower(model), price);
--   insert into supabase_migrations.schema_migrations (version, name)
--   values ('20270130120000', 'listings_clone_lookup_index');
-- Rollback: DROP INDEX CONCURRENTLY IF EXISTS public.listings_make_model_price_idx;
CREATE INDEX IF NOT EXISTS listings_make_model_price_idx
    ON public.listings (lower(make), lower(model), price);
