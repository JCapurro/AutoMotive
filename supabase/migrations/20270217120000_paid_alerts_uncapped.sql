-- Los avisos inmediatos de los planes pagos no tienen tope (Juan, 30/12/2026:
-- «los avisos de los planes pagos no tienen que tener tope ninguno»).
-- Particular tenía 10 por día y Pro 50. La prueba sigue con el suyo.
--
-- plan_limits.<plan>.immediate_alerts_per_day: null = sin tope. Hasta acá
-- plan_alert_cap leía null como 0 (solo resumen), así que la función cambia
-- primero, en la misma transacción.
--
-- ORDEN: aplicar con la web que ya entiende null (alertCap en web/lib/pro.ts)
-- desplegada. La anterior muestra null como «solo el resumen diario».
-- El worker no cambia: recibe el entero más grande como tope del día.
create or replace function public.plan_alert_cap(p_access jsonb) returns integer
language sql stable set search_path = '' as $$
  select case
    when jsonb_typeof(p_access->'limits'->'immediate_alerts_per_day') = 'null' then 2147483647
    when p_access->'limits' ? 'immediate_alerts_per_day'
      then case when jsonb_typeof(p_access->'limits'->'immediate_alerts_per_day') = 'number'
                 and (p_access->'limits'->>'immediate_alerts_per_day')::numeric between 0 and 2147483647
                 and (p_access->'limits'->>'immediate_alerts_per_day')::numeric % 1 = 0
            then (p_access->'limits'->>'immediate_alerts_per_day')::numeric::integer
            else 0 end
    when coalesce((p_access->'limits'->>'immediate_alerts')::boolean, false)
      then coalesce((select (value #>> '{}')::integer from public.app_config where key = 'alerts_max_per_user_day'), 10)
    else 0 end
$$;

-- Solo los valores de siempre: un número que haya puesto un admin queda.
update public.app_config
   set value = jsonb_set(value, '{pass,immediate_alerts_per_day}', 'null'::jsonb)
 where key = 'plan_limits' and value #> '{pass,immediate_alerts_per_day}' = '10'::jsonb;
update public.app_config
   set value = jsonb_set(value, '{pro,immediate_alerts_per_day}', 'null'::jsonb)
 where key = 'plan_limits' and value #> '{pro,immediate_alerts_per_day}' = '50'::jsonb;
