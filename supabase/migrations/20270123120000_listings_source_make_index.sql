-- The worker's publication_dates() read every listing of a source (58k on
-- Mercado Libre) to keep one make's, ~40 % of all disk reads; with the base
-- past its cache that exhausted the disk budget on 2026-11-30.
-- Applied in production on 2026-11-30 (CONCURRENTLY, outside a transaction).
CREATE INDEX IF NOT EXISTS listings_source_make_seen_idx
    ON public.listings (source, lower(make), last_seen_at) INCLUDE (external_id, published_at)
    WHERE published_at IS NOT NULL;
