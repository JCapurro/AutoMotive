-- Pausa Autocosmos y esconde sus avisos activos. Necesita la migración
-- 20270213120000_source_down.sql. Se deshace con fuente_caida_deshacer.sql.
begin;

do $$
declare
  v_before jsonb;
  v_n integer;
begin
  if pg_get_viewdef('public.match_cards'::regclass) not like '%_source_down%' then
    raise exception 'falta la migración 20270213120000_source_down';
  end if;

  select jsonb_build_object('enabled', enabled, 'crawl_interval_seconds', crawl_interval_seconds)
    into v_before from public.sources where id = 'autocosmos' for update;
  if (v_before ->> 'enabled')::boolean is distinct from true then
    raise exception 'autocosmos no está prendida: revisar antes de seguir';
  end if;
  update public.sources set enabled = false where id = 'autocosmos';
  insert into public.admin_config_audit (target_type, target_key, actor_id, actor_email, before_value, after_value)
  values ('sources', 'autocosmos', 
          -- quien figura en el registro: el mismo admin de la fila 40
          (select actor_id from public.admin_config_audit where id = 40),
          coalesce((select split_part(actor_email, ' ', 1) || ' ' from public.admin_config_audit where id = 40), '') || '(Claude por SQL con OK de Juan: pausa, dominio autocosmos.com.ar vencido el 19/11/2026 (sin DNS desde el 19/12))',
          v_before, v_before || '{"enabled": false}');

  update public.listings
     set status = 'gone',
         attributes = coalesce(attributes, '{}'::jsonb)
                      || jsonb_build_object('_source_down', jsonb_build_object('at', now(), 'reason', 'dominio vencido'))
   where source = 'autocosmos' and status = 'active';
  get diagnostics v_n = row_count;
  if v_n not between 6000 and 8000 then
    raise exception 'se esperaban unos 7.048 avisos y son %: no se cambia nada', v_n;
  end if;
  raise notice 'avisos escondidos: %', v_n;
end $$;

commit;
