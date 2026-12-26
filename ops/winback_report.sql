-- Reactivación, campañas 1 y 5 (winback_seen_car, winback_found; event_key
-- 'winback-2026-12'). Solo lectura, sin direcciones de mail: una fila por tipo.
-- Correr en el editor SQL de Supabase cuando quieras; las ventanas de 7 y 14
-- días se cuentan desde el envío o el clic de cada mail, así que las cifras
-- crecen hasta 14 días después del último envío.
--
-- Cómo se cuenta:
--   clics            clicked_at (el primer clic en /m/<id>), salvo los que caen
--                    a menos de 60 s del envío (los abre el servidor de correo).
--   volvió en 7 días alguna acción propia de la cuenta (eventos de la lista de
--                    abajo) en los 7 días siguientes al clic. Abrir la app sin
--                    hacer nada no deja evento: subestima.
--   pruebas extra    bonus_trial_started con props.email_id de este mail, o la
--                    prueba de 7 días empezada en los 14 días siguientes al envío.
--   «Ya compré»      respuestas 'bought' en email_feedback (solo winback_found).
--   bajas            email_unsubscribed en los 14 días siguientes al envío.
--   pagos            commercial_payments pagados en los 14 días siguientes al
--                    envío (cuentan aunque después se devuelvan).
with mails as (
  select e.id, e.user_id, e.kind, e.status, e.error, e.sent_at,
         case when e.clicked_at > e.sent_at + interval '60 seconds' then e.clicked_at end as clicked_at
    from public.lifecycle_emails e
   where e.event_key = 'winback-2026-12' and e.kind in ('winback_seen_car', 'winback_found')
), per_mail as (
  select m.*,
         m.clicked_at is not null and exists (
           select 1 from public.events v
            where v.user_id = m.user_id
              and v.created_at > m.clicked_at and v.created_at < m.clicked_at + interval '7 days'
              and v.name in ('listing_detail_viewed', 'listing_outbound_clicked', 'listing_saved', 'alert_clicked',
                             'search_profile_created', 'search_profile_updated', 'search_results_viewed',
                             'contact_message_copied', 'plan_selected', 'bonus_trial_started')) as came_back,
         m.sent_at is not null and (
           exists (select 1 from public.events b
                    where b.user_id = m.user_id and b.name = 'bonus_trial_started'
                      and b.props->>'email_id' = m.id::text)
           or exists (select 1 from public.profiles p
                       where p.id = m.user_id
                         and p.bonus_trial_started_at >= m.sent_at
                         and p.bonus_trial_started_at < m.sent_at + interval '14 days')) as extra_trial,
         exists (select 1 from public.email_feedback f
                  where f.lifecycle_email_id = m.id and f.reason = 'bought') as bought,
         m.sent_at is not null and exists (
           select 1 from public.events u
            where u.user_id = m.user_id and u.name = 'email_unsubscribed'
              and u.created_at >= m.sent_at and u.created_at < m.sent_at + interval '14 days') as unsubscribed,
         m.sent_at is not null and exists (
           select 1 from public.commercial_payments c
            where c.user_id = m.user_id
              and c.paid_at >= m.sent_at and c.paid_at < m.sent_at + interval '14 days') as paid
    from mails m
)
select kind,
       count(*) filter (where status = 'sent')                                   as enviados,
       count(*) filter (where status = 'pending')                                as pendientes,
       count(*) filter (where status = 'failed')                                 as fallidos,
       count(*) filter (where status = 'skipped')                                as salteados,
       count(*) filter (where status = 'skipped' and error = 'not_eligible')     as salteado_ya_no_corresponde,
       count(*) filter (where status = 'skipped' and error = 'outside_window')   as salteado_fuera_de_ventana,
       count(*) filter (where status = 'skipped' and error = 'no_contact')       as salteado_sin_contacto,
       count(*) filter (where status = 'skipped' and error = 'no_secret')        as salteado_sin_firma,
       count(*) filter (where status = 'skipped'
                          and coalesce(error, '') not in ('not_eligible', 'outside_window', 'no_contact', 'no_secret'))
                                                                                 as salteado_otro,
       count(*) filter (where status = 'sent' and clicked_at is not null)        as clics,
       count(*) filter (where status = 'sent' and came_back)                     as volvieron_7_dias,
       count(*) filter (where status = 'sent' and extra_trial)                   as pruebas_extra,
       count(*) filter (where bought)                                            as ya_compre,
       count(*) filter (where status = 'sent' and unsubscribed)                  as bajas_14_dias,
       count(*) filter (where status = 'sent' and paid)                          as pagos_14_dias
  from per_mail
 group by kind
 order by kind desc;
