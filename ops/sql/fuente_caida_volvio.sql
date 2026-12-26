-- Autocosmos volvió. Pasos:
--   1. Prender la fuente en /admin/sources.
--   2. Esperar una lectura completa: cada aviso que sigue publicado vuelve a
--      'active' solo y se muestra de nuevo.
--   3. Correr esto: saca la marca. Los que la lectura no encontró quedan como
--      cualquier aviso terminado.
begin;

do $$
begin
  if not exists (select 1 from public.sources
                  where id = 'autocosmos' and enabled and consecutive_failures = 0
                    and last_ok_at > (select max((attributes -> '_source_down' ->> 'at')::timestamptz)
                                        from public.listings
                                       where source = 'autocosmos' and attributes ? '_source_down')) then
    raise exception 'autocosmos todavía no tiene una lectura buena desde la pausa';
  end if;
end $$;

update public.listings set attributes = attributes - '_source_down'
 where source = 'autocosmos' and attributes ? '_source_down';

commit;
