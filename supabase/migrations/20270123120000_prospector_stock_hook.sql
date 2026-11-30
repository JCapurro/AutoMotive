-- Prospección, E4c (spec 2026-11-27 «¿Por qué a este precio?» §5.4): the first message may open with one
-- of the agency's own cars against its look-alikes («auto_de_su_stock»), because agencies answer
-- «no somos compradores» to a buying opportunity (Juan, 30/11/2026). Behind
-- app_config.prospector.stock_hook, off: worker/prospector/run.py reads it.

alter table public.prospect_messages drop constraint if exists prospect_messages_hook_type_check;
alter table public.prospect_messages add constraint prospect_messages_hook_type_check
  check (hook_type is null or hook_type in
    ('auto_de_su_stock', 'oportunidad', 'stock_viejo', 'precio_vs_zona', 'demanda', 'dejaron_de_publicarse'));

insert into public.app_config (key, value)
values ('prospector', '{"stock_hook": false}'::jsonb)
on conflict (key) do update set value = public.app_config.value || '{"stock_hook": false}'::jsonb
 where not (public.app_config.value ? 'stock_hook');
