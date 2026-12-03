import type { Metadata } from "next";

import { ConfigEditor } from "@/components/admin/config-editor";
import { PageHeader } from "@/components/admin/ui";
import { requireAdmin } from "@/lib/admin";
import { visibleConfigRows } from "@/lib/admin-config";
import { costReviewItem, costReviewState } from "@/lib/admin-dashboard";
import { when } from "@/lib/admin-format";
import { createAdminClient } from "@/lib/supabase/admin";

export const metadata: Metadata = { title: "Configuración" };
const NAMES: Record<string, string> = { pro_offer: "Precios y oferta", plan_limits: "Límites por plan", lifecycle_emails: "Emails del plan", cost_estimator: "Costo total (PAR-01)", dealer_margin: "Margen estimado (PRO-02)" };
// Keys with a guided form: their hint lives in the form.
const GUIDED = new Set(["pro_offer", "plan_limits", "lifecycle_emails"]);

// What each app_config key rules (Apéndice A). Unknown keys still show up.
const HINTS: Record<string, string> = {
  plan_limits: "Límites por plan: max_profiles (búsquedas activas), max_visible_results (resultados por búsqueda; sin valor = todos) e immediate_alerts_per_day (avisos inmediatos por día, hora argentina; el resto va al resumen). Funciones: threshold_alerts (umbral de oportunidad por búsqueda), model_less_search (búsqueda por carrocería, sin modelo; los admins la tienen siempre) y total_cost (costo total estimado de PAR-01 en ficha, tarjetas y email de oportunidad; con false se apaga sin deploy), seller_filter (filtro estricto de vendedor de PRO-01; sin él, el tipo guardado es una preferencia) y contact_email (bloque «Mensaje listo para mandar» en el email de oportunidad), true para darlas. La web muestra estos mismos valores. Con enforced = false solo se mide plan_limit_hit; con true se aplican.",
  body_type_targets: "Rastreo de las búsquedas por carrocería, sin modelo (docs/CARROCERIA.md): sources (las fuentes con un target por carrocería; además cada collector declara las carrocerías que sabe buscar) e interval_seconds (cada cuántos segundos corre cada uno).",
  validation_criteria: "Umbrales de los 6 criterios del §53 (v_validation_criteria) y el objetivo de activación.",
  pro_cta: "Cuándo se ofrece ver planes: alertas clickeadas o límites alcanzados (§52).",
  pro_offer: "Oferta en ARS por 30 días y versión. Las nuevas confirmaciones usan estos importes; los pagos anteriores conservan su precio.",
  agency_founders: "Precio fundador de Pro por link privado (/fundador/<code>): lugares (slots), meses de precio fijo (months), precio por mes en ARS (amount) y el código del link (code). Cambiar code invalida el link anterior; slots 0 lo cierra. Solo los checkouts del link toman un lugar.",
  commercial_pilot: "Habilitar desde Cobros para iniciar las pruebas existentes y aplicar límites en la misma operación.",
  lifecycle_emails: "Mails del plan (docs/MAILS_DE_PLAN.md). enabled (false los apaga todos), kinds (cada tipo prendido o apagado: trial_no_matches, prueba sin coincidencias a las 24 h; trial_ended, fin de la prueba; pass_expiring y pass_expires_today, vencimiento de Particular; count_after_expiry, conteo a los 7, 14 y 21 días de vencer, que apagado también deja de rastrear una vez por día los modelos de las búsquedas vencidas; search_activated, bienvenida a los 45 minutos de la primera búsqueda; trial_complete, prueba completa, una hora después de que la prueba llegó a sus 50 publicaciones, solo con trial_reserve.notice_since, apagado hasta prenderlo), send_from / send_until (horario de envío, hora argentina, HH:MM), window_hours (pasado ese plazo ya no se manda; mayor que la noche fuera de horario) y max_per_day (tope de mails por día entre todos los tipos; Resend gratis permite 100 por día entre alertas y estos mails).",
  collector_failure_alert_after: "Fallas seguidas de una fuente antes de avisar por Telegram al admin.",
  alerts_max_per_user_day: "Tope diario de alertas inmediatas mientras plan_limits no se aplica (piloto); con límites, cada plan usa su immediate_alerts_per_day.",
  score_weights: "Pesos del Opportunity Score (sección 6.3).",
  level_thresholds: "Umbrales de 🔥 / 🟢 / 🟡 (sección 6.4).",
  comparables: "Cascada de comparables (sección 6.2).",
  digest_hour: "Hora del digest diario (ART).",
  price_drop_min_pct: "Baja mínima para alertar «Bajó de precio».",
  price_track:
    "Bajas de precio por aviso (PAR-03). min_drop_pct: baja mínima en % para contarla en tarjeta, ficha y emails (distinta de price_drop_min_pct, que decide si se avisa).",
  llm_limits: "Jobs del LLM por usuario y hora. model_guide: la generación de guías con IA (apagada hasta que Juan apruebe proveedor y tope), sus topes por día y mes y cuántas preguntas de la guía suma un aviso (hasta 3).",
  model_guides: "Guías (PAR-04): pilot, los ids de las guías del piloto; events, el tope de eventos públicos por guía.",
  cost_estimator:
    "Parámetros del costo total estimado (PAR-01). Cada bloque necesita source y as_of. as_of de la raíz: fecha en que revisaste todo; se muestra como «parámetros al dd/mm». Porcentajes en %, montos en ARS, rangos {min, max}. Sin un bloque válido, ese concepto se muestra como faltante.",
  dealer_margin:
    "Margen bruto estimado contra la mediana de agencias (PRO-02, solo Pro). reconditioning: acondicionamiento en % del precio de compra (pct) con un mínimo en USD (min_usd); transfer.enabled: descontar la transferencia de PAR-01 (arancel, sellos y formularios, solo con la localidad de la búsqueda). as_of y source: cuándo y quién lo decidió. Sin un bloque válido, el margen dice que no lo descuenta. plausible_ratio (opcional, por defecto {\"min\": 0.4, \"max\": 3}): con un precio del aviso por encima de max × la mediana de agencias (pesos cargados como dólares) o por debajo de min × la mediana (anticipo o cuota no detectados) no se muestra margen. Los matches lo toman en el próximo rescore.",
  red_flags: "Señales «Conviene verificar» (sección 6). much_cheaper_pct: desde cuánto % debajo de publicaciones comparables sale la señal de precio; much_cheaper_verify_pct (PAR-02, 35): desde ahí el texto pide verificar todo antes de señar; anticipo_pct: desde ahí pide verificar que el precio no sea un anticipo. Tiene que valer much_cheaper_pct < much_cheaper_verify_pct <= anticipo_pct. Solo cambia el texto, no el score ni las alertas; los matches lo toman en el próximo rescore. order (PAR-02): prioridad de las señales en el email, que muestra las 2 primeras; ids conocidos sin repetir (los que falten van al final).",
  risk: "Checklist «Antes de señar» de la ficha (PAR-02). checklist_enabled: con false el bloque desaparece sin deploy. links: los links oficiales (dnrpa, vtv, form_08, y listas patentes e infracciones por jurisdicción), cada uno {\"label\": \"...\", \"url\": \"https://...\"} o null; solo https://, sin usuario ni contraseña, hasta 300 caracteres. Sin links el bloque se muestra sin ellos. Duplicados y fotos (PAR-02 resto): signals.{private_many_listings, cross_source_photos, cross_source_data, duplicate_photos} = on (se muestra), shadow (se guarda sin mostrar) u off; cross_source (km_tol_pct 3, price_tol_pct 5, data_min_km 10000, data_max_dist_km 50; photo_conflict_km_pct 10 y photo_conflict_price_pct 15: cuánto tienen que diferir km o precio de dos avisos con la misma foto para ser «otros datos»); photo_hash_count (3 fotos) y phash_max_distance (6 bits); photo_hash.enabled (false: no descarga nada; prenderlo descarga fotos de terceros), daily_image_cap (600 por día), max_attempts (2), max_bytes, timeout_seconds, per_host_interval_seconds, common_min_sellers (3) y skip_sources (ids de fuente: facebook, onlycarsusados y sc_clasificados, que son Instagram; las imágenes de Facebook e Instagram nunca se descargan). Revisar la sombra con python -m tools.risk_duplicates --dry-run --report.",
  score_model_f3:
    "Fórmula f3 «precio × encaje» (docs/superpowers/specs/2026-11-08-recalibracion-score-design.md). En sombra, f2 sigue decidiendo scores, niveles, alertas y mails: f3 se calcula al lado, se guarda en matches.score_breakdown.shadow_f3 y en match_decisions, y la web no la muestra. mode: off apaga el cálculo y el registro (el rollback, sin deploy; sin mode también es off); shadow calcula y registra; live todavía no está implementado y se comporta como shadow. deal: la curva de precio (d_floor < d_ceil, entre 5 y 30; d_mult; banda creíble de cred_min a cred_max, menor que 50; r_model y r_noyear, confiabilidad; kavak_offset, puntos que se le restan a Kavak). fit: el encaje de las preferencias (unknown sin dato, fail no cumplida, con fail <= unknown; trim_other, otra versión; unknown_hard, descuento por filtro sin dato, solo en el score; price_target_at_max). levels: los cortes de 🔥 (x_high, y_high, c_high al menos 0,6·x_high + 0,4·y_high, n_min_high), 🟢 (x_good, y_deal, y_good, fair_min_d) y 🟡 (y_min, low_d). rules: seller_cap, agency_voice, placeholder y pro_deal_d, true/false. Los números van sin comillas; una clave mal escrita no se guarda. Si movés un parámetro, la medición de la sombra vuelve a empezar desde ese día (python -m tools.shadow_report lo avisa). Los matches ya guardados lo toman en el próximo rescore.",
  fair_value:
    "Valor justo por auto (docs/superpowers/specs/2026-11-20-valor-justo-design.md). Una curva de precio por modelo (año, versión, caja y km) que el worker ajusta una vez por día. En sombra no cambia ningún score, nivel, alerta ni texto: se guarda al lado en matches.score_breakdown.shadow_fair_value, y f2 sigue decidiendo con los comparables de hoy. mode: off apaga el ajuste y el cálculo (el rollback, sin deploy; sin mode también es off); shadow ajusta y guarda; live todavía no está implementado y se comporta como shadow. min_listings (avisos del modelo para habilitar su curva, 150), min_year_n (8) y min_trim_n (15): avisos mínimos de un año, una versión o una caja; price_trim.low y high: recorte de precios absurdos, veces la mediana del año (0,45 y 2,2); km_range.min y max: los km que entran en la pendiente; km_slope_min (−0,35); max_passes (4); cohort_sample (avisos por modelo para medir el error, 300); disable_margin (1,05: una curva habilitada se apaga recién cuando su error pasa ese múltiplo del de hoy); schedule.hour (hora argentina del ajuste, 03:30, antes del rescore). Los números van sin comillas; una clave mal escrita no se guarda. Si movés un parámetro, la medición vuelve a empezar ese día (python -m tools.fair_value_report).",
  seller_classification:
    "Vendedor v2 (F-02). enabled: prende la inferencia «posible agencia». min_listings: avisos del mismo vendedor y fuente (6). window_days: ventana en días (30). Se aplica en la ingesta y en el nocturno.",
  low_results: "Bot de pocos resultados (docs/POCOS_RESULTADOS.md). enabled, max_results (umbral de resultados, 3), min_age_hours (antigüedad mínima de la búsqueda, 24), recheck_days (rehacer con los mismos filtros, 7), max_per_tick (llamadas al LLM por pasada, 10) y notify (avisar por Telegram/email).",
  unmet_demand: "Demanda insatisfecha (/admin/demand). enabled: con true, una vez por noche el worker recalcula qué búsquedas encuentran poco o nada y qué las destrabaría; nace apagado y la página solo lee lo que dejó. max_results (resultados o menos para contar la búsqueda, 3), min_age_hours (antigüedad mínima de la búsqueda, 24), batch_size (búsquedas por tanda, 100), pause_seconds (pausa entre tandas para no frenar la recolección, 2) y hour (hora argentina del cálculo, 04:30).",
  trial_reserve: "Prueba gratis (docs/PRUEBA_HONESTA.md). enabled: con true, de los resultados de la prueba (plan_limits.free.max_total_results) como máximo backfill_max son publicaciones que ya estaban al crear la búsqueda, y el resto queda para autos nuevos durante la prueba. Con false vuelve la regla de antes: entra lo primero que aparece hasta llenar el cupo. No quita resultados ya admitidos; al apagarla, lo que quedó afuera puede entrar en el próximo re-score. Cambia lo que dicen Planes y Términos sobre la prueba. Opcionales, solo con enabled true (docs/PRUEBA_COMPLETA.md): random_stock, con true los ya publicados de la primera revisión se eligen al azar en lugar de los más nuevos; notice_since, fecha y hora ISO: con él la prueba se cuenta como sus 50 publicaciones, al completarlas se abre el cartel de prueba completa y el mail trial_complete va a pruebas empezadas desde ese momento. Para volver atrás, sacar los dos campos.",
  landing_hero: "Portada nueva (design/variants/landing). enabled: con true, share % de los visitantes sin sesión ven la portada nueva (modelos, precio y zona para tocar, y los autos marcados en las últimas 24 h) y el resto la de siempre; con false todos ven la de siempre, sin deploy. Cada visitante ve siempre la misma. share: de 0 a 100 (50 reparte mitad y mitad; 100 la muestra a todos). events_per_minute: tope de eventos anónimos de la portada por minuto. Para comparar: eventos landing_viewed, landing_search_started y landing_dialog_opened (props.variant a = de siempre, b = nueva) y signup_completed (props.hero).",
  near_zone:
    "Aviso de auto cerca de la zona (docs/AVISO_CERCA_DE_ZONA.md). enabled: con true, una búsqueda con pocos resultados recibe un email cuando aparece un auto nuevo que cumple todo menos la zona. max_results (hasta cuántos resultados, 3), max_extra_km (hasta cuántos km pasado el radio, 100), max_age_days (antigüedad máxima de la publicación, 3), cooldown_days (días entre avisos de una misma búsqueda, 3), max_per_tick (emails por pasada, 10), send_from y send_until (horario argentino).",
  trim_soft_cap:
    "Trim blando (docs/TRIM_BLANDO.md). enabled: con true, en una búsqueda que nombra versión sin exigirla (sin «solo esta versión»), un auto de otra versión no alerta: su nivel máximo es «coincide». Sigue en la lista, después de los de la versión pedida y con la etiqueta «Otra versión». Una versión sin dato no se toca, ni una búsqueda estricta. Con false (el rollback, sin deploy) vuelve todo como estaba; los matches ya guardados lo toman en el próximo rescore nocturno.",
  opportunity_gate:
    "Oportunidad creíble (docs/OPORTUNIDAD_CREIBLE.md). enabled: con true, el tipo «oportunidad» (🔥) de un aviso exige al menos min_pct % de descuento (15) contra publicaciones comparables y al menos min_n comparables (10). Lo que no llega se avisa igual, como «nuevo auto» con el texto de siempre: no se pierde ninguna alerta, solo cambia el tipo. No toca a quién se avisa, cuándo ni cuántos, ni los umbrales Pro de cada búsqueda (un aviso que alcanza uno conserva su tipo). Con false (el rollback, sin deploy) vuelve todo como estaba.",
  fx_restate:
    "Dólar de hoy (docs/DOLAR_DE_HOY.md). enabled: con true, el worker consulta el blue cada refresh_minutes (60) y actualiza la cotización de hoy; cuando se movió al menos min_change_pct % (0,5) desde la última aplicada y pasaron al menos min_hours (20) desde entonces, o se movió urgent_change_pct % (2) sin esperar, pone el price_usd de los avisos en pesos activos o vistos en los últimos window_days (45) al valor de hoy (reconvertir reescribe casi todos esos avisos: por eso no se hace más de una vez por día salvo un salto grande), sin tocar el precio en pesos, sin alertas ni snapshots. Los avisos nuevos salen con la cotización más reciente. El re-score de las 04:00 ya lee los valores nuevos. Con false deja de reconvertir (lo ya convertido queda); para volver atrás, apagarlo y correr en el servidor `python -m tools.fx_restate --restore`.",
  price_why:
    "¿Por qué a este precio? (docs/superpowers/specs/2026-11-27-por-que-a-este-precio-design.md). Nace todo apagado y cada parte se prende sola, sin deploy. effects: con true, el ajuste del valor justo de las 03:30 mide cuánto más baratos se publican los avisos que declaran detalles, algo pendiente, urgencia o GNC y lo guarda en fair_value_runs; prenderlo primero, antes que el resto. detail: el bloque en la ficha de un auto que está abajo de publicaciones comparables (lo que dice el vendedor, con su cita, y qué preguntarle si el aviso no dice por qué). card: la línea corta en las tarjetas. email: la línea en el mail de oportunidad. agency: en el panel de agencias, la ficha del auto y «Ver el mercado» suman cuántos parecidos declaran detalles o algo pendiente, su mediana sin ellos, y qué dice el aviso de la agencia (fotos y descripción). Con false vuelve lo de antes.",
  price_check:
    "¿Está bien de precio? (docs/PLAN_ESTA_BIEN_DE_PRECIO.md). Nace apagado. enabled: con true, la página pública /precio/<código> de un aviso responde sin registro (precio publicado contra autos parecidos, días publicado, cambios de precio y «Avisame si aparece uno mejor»); con false responde 404. share: con true (y enabled), la ficha suma «Mandar por WhatsApp» con el link firmado de esa página. events_per_minute: tope de eventos anónimos de la página por aviso y minuto (30). max_gap_pct: regla de cordura; si el precio queda a más de ese % de la mediana de los parecidos, arriba o abajo, la página no compara y dice «Todavía no podemos comparar este precio con autos parecidos.» (40; 0 la apaga). Existe porque comparables() a veces la domina un mismo aviso de Facebook clonado; la ficha con sesión no la usa.",
  zone_notice: "Aviso de zona (docs/AVISO_ZONA.md). enabled: con false, el aviso «En tu zona hay solo N publicaciones» desaparece sin deploy de la página de resultados y de la tarjeta del modo asistido, y donde corresponda vuelve la tarjeta del bot de pocos resultados. Una zona que alguien dejó así sigue sin la tarjeta del bot y sin su aviso por mail o Telegram.",
  color_vision: "Color por foto (docs/PLAN_FILTRO_COLOR.md). enabled: con false no se mira ninguna foto (el color de fuente y de texto sigue); daily_cap: tope de llamadas a la IA por día (3000), con contador persistente; min_confidence: confianza mínima para guardar el color principal (alta, media o baja; por debajo queda sin color pero con los candidatos); skip_sources: ids de fuente cuyas fotos no se miran.",
  email_only_signup: "Búsqueda gratis solo con email (docs/AUTENTICACION.md). enabled (con false, el pop-up de la portada avisa que por ahora no se pueden crear búsquedas nuevas), per_ip_hour y per_day (cuentas nuevas), links_per_user_hour y links_per_ip_hour (links para entrar), lookups_per_ip_hour (búsquedas de cuenta) y alert_sessions_per_user_hour (sesiones por cuenta y hora que pueden iniciar los links firmados de los emails; sin la clave, 10; 0 las apaga).",
};

/** PAR-01: the same review notice as the dashboard, on the key's card. */
function CostReviewNotice({ value }: { value: unknown }) {
  const item = costReviewItem(costReviewState(value));
  if (!item) return null;
  return (
    <p role="status" data-testid="cost-estimator-review" className="rounded-md bg-muted p-3 text-sm">
      <b>{item.title}.</b> {item.detail}
    </p>
  );
}

// sección 10, "Config": business rules, editable without a deploy.
export default async function ConfigPage() {
  await requireAdmin();
  const admin = createAdminClient();
  const [{ data, error }, { data: history, error: historyError }] = await Promise.all([
    admin.from("app_config").select("*").order("key"),
    admin.from("admin_config_audit").select("*").order("created_at", { ascending: false }).order("id", { ascending: false }).limit(100),
  ]);
  const rows = visibleConfigRows(data ?? []).sort((a, b) => Number(b.key in HINTS) - Number(a.key in HINTS));
  return (
    <>
      <PageHeader title="Configuración" description="Revisá los cambios antes de guardarlos. Cada operación registra quién la hizo, su fecha y los valores anteriores. La web los toma en la próxima lectura; el worker, al renovar su caché (aproximadamente un minuto)." />
      {error ? <p role="alert" className="rounded-lg border border-destructive p-4 text-sm text-destructive">No pudimos leer la configuración. Recargá la página para volver a intentar.</p> : null}
      {historyError ? <p role="alert" className="text-sm text-destructive">No pudimos leer el historial. Los guardados solo se completan si también se registra su auditoría.</p> : <p className="text-xs text-muted-foreground">El historial muestra los últimos 100 cambios de configuración y fuentes, con hasta 5 por formulario. Fechas en hora argentina.</p>}
      <ul className="grid gap-4 lg:grid-cols-2">
        {rows.map((row) => (
          <li key={`${row.key}-${row.updated_at}`} id={row.key} className={`min-w-0 space-y-3 rounded-xl bg-card p-4 ring-1 ring-foreground/10 ${row.key in NAMES ? "lg:col-span-2" : ""}`}>
            <div className="flex items-baseline justify-between gap-2">
              <h2 className="text-base font-semibold">{NAMES[row.key] ?? row.key}</h2>
              <span className="text-xs text-muted-foreground">{when(row.updated_at)}</span>
            </div>
            {HINTS[row.key] && !GUIDED.has(row.key) ? <p className="text-xs text-muted-foreground">{HINTS[row.key]}</p> : null}
            {row.key === "cost_estimator" ? <CostReviewNotice value={row.value} /> : null}
            {row.key === "commercial_pilot" ? <p className="text-sm">Administrar desde <a className="underline" href="/admin/billing">Cobros</a>.</p> : <ConfigEditor configKey={row.key} value={row.value} history={(history ?? []).filter((entry) => entry.target_type === "app_config" && entry.target_key === row.key).slice(0, 5)} />}
          </li>
        ))}
      </ul>
      {(history ?? []).some((entry) => entry.target_type === "sources") ? <details className="rounded-xl bg-card p-4 ring-1 ring-foreground/10"><summary className="cursor-pointer font-medium">Historial de fuentes</summary><ol className="mt-4 space-y-4">{(history ?? []).filter((entry) => entry.target_type === "sources").map((entry) => <li key={entry.id} className="space-y-1 text-sm"><p><a href="/admin/sources" className="font-medium underline">{entry.target_key}</a> · {entry.actor_email ?? entry.actor_id} · {when(entry.created_at)}</p><p className="break-words text-xs text-muted-foreground">Antes: {JSON.stringify(entry.before_value)}</p><p className="break-words text-xs">Después: {JSON.stringify(entry.after_value)}</p></li>)}</ol></details> : null}
    </>
  );
}
