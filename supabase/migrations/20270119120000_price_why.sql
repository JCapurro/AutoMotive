-- «¿Por qué a este precio?» (docs/superpowers/specs/2026-11-27-por-que-a-este-precio-design.md §5.3–§5.5,
-- entrega E3; Juan, 29/11/2026: lo ven todos, también en la prueba).
--
-- app_config.price_why: four switches, all off. With every switch off nothing changes.
--
--   detail   the block on the listing page (web/lib/price-why.ts), in place of
--            «Qué puede influir en el precio»;
--   card     one line on the result cards;
--   email    one line in the opportunity email (worker/intelligence/price_why.py);
--   effects  the daily fair-value fit also stores how much cheaper the listings that
--            declare each signal are published (fair_value_runs.stats.effects,
--            worker/intelligence/price_signals.py). It reads the title and the
--            description of each enabled model's pool once a day.
--
-- Turn on `effects` first: the block tells an effect only once a run has stored it.
--
-- Rollback: set the switches to false (the row stays), or
--   delete from public.app_config where key = 'price_why';

insert into public.app_config (key, value)
values ('price_why', '{"detail": false, "card": false, "email": false, "effects": false}'::jsonb)
on conflict (key) do nothing;
