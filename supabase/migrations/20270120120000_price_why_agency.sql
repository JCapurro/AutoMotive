-- «¿Por qué a este precio?» para agencias (docs/superpowers/specs/2026-11-27-por-que-a-este-precio-design.md
-- §5.3 paso 2 y §5.4, entrega E4b).
--
-- app_config.price_why.agency: with true, the stock item and «Ver el mercado» pages of the agency panel
-- show «Lo que declaran los avisos»: how many of the car's look-alikes declare details or something
-- pending, their median without them, and what the agency's own ad says (web/lib/dealer-condition.ts).
-- Starts off. It only adds the key: the other four switches keep their value.
--
-- Rollback: set price_why.agency to false.

update public.app_config
   set value = value || '{"agency": false}'::jsonb
 where key = 'price_why' and not (value ? 'agency');

insert into public.app_config (key, value)
values ('price_why', '{"detail": false, "card": false, "email": false, "effects": false, "agency": false}'::jsonb)
on conflict (key) do nothing;
