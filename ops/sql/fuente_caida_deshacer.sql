-- Vuelve todo a como estaba antes de fuente_caida_ocultar.sql: la fuente
-- prendida y los avisos marcados, activos y sin marca.
begin;

with prev as (
  select jsonb_build_object('enabled', enabled, 'crawl_interval_seconds', crawl_interval_seconds) as v
    from public.sources where id = 'autocosmos' for update
), changed as (
  update public.sources set enabled = true where id = 'autocosmos' returning id
)
insert into public.admin_config_audit (target_type, target_key, actor_id, actor_email, before_value, after_value)
select 'sources', 'autocosmos', 
       -- quien figura en el registro: el mismo admin de la fila 40
       (select actor_id from public.admin_config_audit where id = 40),
       coalesce((select split_part(actor_email, ' ', 1) || ' ' from public.admin_config_audit where id = 40), '') || '(Claude por SQL con OK de Juan: se deshace la pausa por dominio vencido)', prev.v, prev.v || '{"enabled": true}'
  from prev, changed;

update public.listings
   set status = 'active', attributes = attributes - '_source_down'
 where source = 'autocosmos' and attributes ? '_source_down';

commit;
