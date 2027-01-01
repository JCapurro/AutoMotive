# Diccionario de eventos: Meta Ads (Pixel + API de Conversiones) y Google Analytics 4

Generado el 2026-11-06 a partir del código en `web/`; §6 agregado el 2026-12-09. Fuente de verdad: `web/lib/meta-pixel.ts`, `web/lib/google-analytics.ts`, `web/lib/meta-capi.ts`, `web/lib/ad-conversions.ts` y la migración `20270208120000_ad_conversions_outbox.sql`.

## Reglas generales (aplican a todos los eventos)

| Regla | Detalle |
|---|---|
| Consentimiento | Activo por defecto. Solo se apaga si el visitante toca **Rechazar** (cookie `ads_consent=denied`). Con rechazo no sale ningún evento de Meta ni de GA4. |
| Páginas excluidas | `/auth/*` y `/baja` (la URL lleva un secreto): ni Meta ni GA4 corren ahí. |
| Sin ID configurado | Si faltan `NEXT_PUBLIC_META_PIXEL_ID` / `NEXT_PUBLIC_GA4_ID` (local, e2e) no se envía nada. |
| Eventos «encolados» | Algunos eventos de Meta nacen en el servidor (Server Action) y se guardan en la cookie `px_q` (vive 10 min). El navegador los dispara en el siguiente ciclo (cada 2 s), solo con consentimiento. |
| Deduplicación Meta | Cada evento con `eventID` estable (`signup:<user>`, `trial:<user>`, `search:<id>`, `purchase:<checkout>`) para que no cuente doble. |

## 1. Meta Ads (Pixel de navegador)

Estándar = evento estándar de Meta (se puede optimizar campaña). Personalizado = `trackCustom`, solo sirve para audiencias/reportes.

| Evento | Tipo | Cuándo se ejecuta | Dónde (código) | Parámetros |
|---|---|---|---|---|
| `PageView` | Estándar | Al cargar cualquier página (snippet base) y en cada navegación interna (la app no recarga la página). | `components/meta-pixel.tsx` | — |
| `Lead` | Estándar | Cuando una persona **crea cuenta nueva** (no cuando entra a una existente): (a) búsqueda gratis de la landing con solo email, o (b) `/login` con código y el email no tenía cuenta. | `components/landing-search.tsx:143`, `app/login/login-form.tsx:34` | — |
| `CompleteRegistration` | Estándar | Primer ingreso confirmado del usuario (una sola vez por usuario, se detecta por el evento interno `signup_completed`). Vale para email, Google, email-only y código. La recuperación de contraseña **no** cuenta. Encolado desde el servidor. | `lib/signup.ts:24` | `content_name` = método (`email`, `google`, `email_only`, `email_code`); id `signup:<user>` |
| `StartTrial` | Estándar | Cuando el usuario guarda su **primera búsqueda activa** (arranca la prueba gratis de 72 h). Solo si es su única búsqueda (`count === 1`). Encolado. | `app/app/searches/actions.ts:252` | `content_name: "first_search"`; id `trial:<user>` |
| `SearchCreated` | Personalizado | **Cada** búsqueda guardada (la primera también dispara `StartTrial`). Encolado. | `app/app/searches/actions.ts:253` | `mode` = `structured` o `assisted`; id `search:<búsqueda>` |
| `ViewContent` | Estándar | Al abrir el detalle de una publicación en `/app/listings/[id]` (una vez por publicación y notificación). | `components/app/view-tracker.tsx:18` | `content_ids: [listingId]`, `content_type: product` |
| `AddToWishlist` | Estándar | Al **guardar/marcar como favorita** una publicación (botón en las acciones de la publicación). | `components/app/listing-actions.tsx:51` | `content_ids: [listingId]`, `content_type: product` |
| `ListingClick` | Personalizado | Click en **«Ver publicación»** (sale a la web de origen): desde el botón web (`/app/listings/<id>/out`) o desde el link de una alerta (`/r/<id>`). Detectado con un listener global de clicks. | `components/meta-pixel.tsx:99` | `content_ids: [listingId]` |
| `InitiateCheckout` | Estándar | Al **tocar un botón de pago/plan** en tres lugares: planes de `/app/pro`, tope de resultados del plan gratis, y panel de «lo que perdiste» (búsqueda vencida). Todavía no es un pago. | `components/app/pro-plans.tsx:31`, `free-result-limit.tsx:44`, `expired-missed.tsx:37` | `content_ids: [plan]`, `value`, `currency` |
| `Purchase` | Estándar | **Pago aprobado en Mercado Pago** (webhook/conciliación con `status = approved`). Se manda **desde el servidor** (API de Conversiones), no desde el navegador; una sola vez por pago (`commercial_payments.meta_sent_at`); solo si el checkout guardó consentimiento; se descarta si el pago tiene más de 6 días. Renovaciones tienen su propio id. | `lib/meta-capi.ts:60`, llamado desde `lib/mercadopago-server.ts:139` | `value`, `currency`, `content_ids: [oferta]`; id `purchase:<checkout>` (o `purchase:<checkout>:<pago>` en renovaciones) |

### Embudo Meta en orden

`PageView` → `Lead` → `CompleteRegistration` → `SearchCreated` / `StartTrial` → `ViewContent` / `AddToWishlist` / `ListingClick` → `InitiateCheckout` → `Purchase`

## 2. Google Analytics 4 (gtag)

Los nombres son los recomendados de GA4 salvo los marcados «propio».

| Evento | Cuándo se ejecuta | Dónde (código) | Parámetros |
|---|---|---|---|
| `page_view` | Carga inicial (viene de `gtag('config')`, con `send_page_view` solo si hay consentimiento) y cada navegación interna del App Router. | `components/google-analytics.tsx` | `page_location`, `page_path` |
| `sign_up` | Misma condición que `Lead` de Meta: cuenta nueva creada desde la landing (email-only) o desde `/login` por código. | `landing-search.tsx:144`, `login-form.tsx:35` | `method`: `email_only` o `email_code` |
| `search` | Al guardar una búsqueda desde el formulario estructurado o el asistido. | `search-form.tsx:503`, `assisted-search.tsx:244` | `search_type`: `structured` / `assisted` |
| `search_created` (propio) | Mismo momento que `search`. Duplica a `search`; sirve para marcarlo como conversión sin mezclarlo con búsquedas de otro tipo. | `search-form.tsx:504`, `assisted-search.tsx:245` | `search_type` |
| `search_relax_applied` (propio) | Al aplicar una sugerencia de «ampliar la búsqueda» (relajar un filtro) en una búsqueda sin resultados. | `components/app/relax-suggestions.tsx:60` | `relax` (clave del filtro), `count` |
| `view_item` | (a) Al abrir el detalle de una publicación; (b) al ver una **guía de modelo** (`/guias/...`). | (a) `view-tracker.tsx:19`, (b) `components/guides/guide-events.ts:25` | (a) `item_id`, `content_type: vehicle_listing`; (b) `items[{item_id: "guide:<marca>/<modelo>", item_category: "guide"}]` |
| `add_to_wishlist` | Al guardar una publicación como favorita. | `listing-actions.tsx:52` | `item_id` |
| `begin_checkout` | Mismos tres botones de plan que `InitiateCheckout` de Meta. | `pro-plans.tsx:32`, `free-result-limit.tsx:45`, `expired-missed.tsx:38` | `currency`, `value`, `items[{item_id, item_name}]` |

### Qué NO existe todavía en GA4

- **`purchase`**: no se envía. El pago solo llega a Meta (API de Conversiones). En GA4 el embudo termina en `begin_checkout`. Si lo querés, hay que enviarlo por Measurement Protocol desde el webhook.
- **Click en «Ver publicación»** (el `ListingClick` de Meta) no tiene equivalente en GA4 (solo se ve como evento de navegación saliente si tenés «mediciones mejoradas» activadas en la propiedad).
- GA4 no tiene evento de inicio de prueba (`StartTrial`) ni de registro completado (`CompleteRegistration`).

## 3. Equivalencias Meta ↔ GA4

| Momento del usuario | Meta | GA4 |
|---|---|---|
| Ve una página | `PageView` | `page_view` |
| Crea cuenta | `Lead` (+ `CompleteRegistration` al confirmar) | `sign_up` |
| Guarda una búsqueda | `SearchCreated` (+ `StartTrial` la primera) | `search` + `search_created` |
| Ve una publicación | `ViewContent` | `view_item` |
| Ve una guía de modelo | — | `view_item` (`item_category: guide`) |
| Guarda favorita | `AddToWishlist` | `add_to_wishlist` |
| Sale a la publicación original | `ListingClick` | — |
| Toca un plan para pagar | `InitiateCheckout` | `begin_checkout` |
| Paga | `Purchase` (servidor) | — |
| Amplía una búsqueda sin resultados | — | `search_relax_applied` |

## 4. Cómo verificar que dispara cada uno

- **Meta**: extensión *Meta Pixel Helper* en Chrome, o Administrador de eventos → Probar eventos. Para `Purchase` usar `META_CAPI_TEST_CODE` (pestaña «Probar eventos»).
- **GA4**: Admin → DebugView (con la extensión *GA Debugger* o `?debug_mode=1`) o informe Tiempo real.
- Recordá que `Lead`, `CompleteRegistration`, `StartTrial` y `SearchCreated` pueden tardar hasta ~2 s en aparecer tras la acción (cola por cookie).

## 5. Eventos internos

La tabla `events` de Supabase guarda eventos propios (por ejemplo `signup_completed`, `seller_filter_set`, `guide_viewed`, `guide_read`, `guide_search_started`, `guide_cta_clicked`, `guide_search_created`, `guide_questions_copied`, `listing_detail_viewed`, `saved_compared`). Sirven para métricas internas. Los que figuran en §6 además salen a Meta, X y GA4 desde el servidor; el resto no.

## 6. Eventos del servidor (API de Conversiones, Conversion API de X, Measurement Protocol de GA4)

Nacen en el servidor o fuera del navegador (un clic en un mail, un evento del worker), así que el píxel no los ve. Camino:

`events` (web, worker o base) → trigger → `ad_conversions_outbox` → el worker cada minuto (solo si hay pendientes) → `POST /api/ads/drain` (web) → Meta / X / GA4.

| Meta | X (clave de `X_EVENTS`) | GA4 | Viene de (`events`) | `action_source` | event_id | Datos |
|---|---|---|---|---|---|---|
| `Reengaged` («Volvió») | `reengaged` | `reengaged` | Una acción de la persona con la cuenta de más de 24 h (lista abajo) | `email` si fue un clic en mail, si no `website` | `reengaged:<user>:<fecha ART>` (uno por día) | `trigger` (la acción), `days_since_signup` |
| `SearchEdited` | `searchEdited` | `search_edited` | `search_profile_updated` (no la creación) | `website` | `search_edited:<user>:<búsqueda>:<fecha>` | `search_id`, `filters_changed`, `days_since_signup` |
| `AlertClicked` | `alertClicked` | `alert_clicked` | `alert_clicked` (link `/r/<id>`) | `email` | `alert_clicked:<evento>` | `content_ids: [aviso]`, `alert_kind`, `channel` |
| `EmailClicked` | `emailClicked` | `email_clicked` | `lifecycle_email_clicked` (link `/m/<id>`) | `email` | `email_clicked:<mail>` | `email_kind` (qué mail) |
| `TrialEnded` | — (nunca) | `trial_ended` | `trial_ended` (worker) | `system_generated` | `trial_ended:<user>` | `days_since_signup` |
| `PhoneAdded` | `phoneAdded` | `phone_added` | `phone_added` | `website` | `phone_added:<user>` | `via` |
| `Contact` (estándar) | `contact` | `contact_seller` | `contact_message_copied` (copió el mensaje al vendedor) | `website` | `contact:<user>:<aviso>` | `content_ids: [aviso]` |
| `SubscriptionCanceled` | — (nunca) | `subscription_canceled` | `billing_checkouts`: Pro mensual que estaba `authorized`/`paused` pasa a `cancelled` | `system_generated` | `subscription_canceled:<checkout>` | `content_ids: [pro_monthly]`, `value`, `currency` |

**Acciones que cuentan como «Volvió»** (`public.ad_reengage_actions()`): `listing_detail_viewed`, `search_results_viewed`, `search_profile_updated`, `alert_clicked`, `lifecycle_email_clicked`, `listing_outbound_clicked`, `search_zone_widened`, `search_created`, `trial_offer_viewed`, `risk_checklist_viewed`, `total_cost_expanded`, y también `listing_saved`, `listing_shared`, `listing_status_changed`, `listing_discarded`, `contact_message_copied`, `price_history_expanded`, `seller_questions_generated`, `risk_checklist_copied`, `checkout_started`, `trial_offer_plan_selected`, `quota_plan_selected`, `in_moment_offer_clicked`. Nunca los que genera el sistema (`lifecycle_email_sent`, `alert_sent`, `trial_ended`, `search_paused_by_plan`, `free_trial_started`…).

**Identificadores.** `ad_identity` guarda por usuario lo último que vio la web: consentimiento, `_fbp`, `_fbc`, `twclid`, `client_id` de `_ga`, IP y user agent. Se actualiza después de cada evento de la lista de arriba (vía `track()`), en el registro, y en los clics de `/r/<id>` y `/m/<id>` (para el dueño del mail, salvo que el navegador tenga la sesión de otra cuenta). Un dato que falta en un pedido (el mail del celular no tiene `_fbp`) no borra el guardado.

- **Meta**: `external_id` = SHA-256 del id de usuario, más `fbp`, `fbc`, IP y user agent. Email y celular hasheados (SHA-256) **solo** con `app_config.ads.send_hashed_contact = true` (apagada). Un evento `website` sin user agent sale como `system_generated`.
- **X**: `twclid`, o IP + user agent juntos. Nunca email ni teléfono. Sin ID `tw-…` en `X_EVENTS` no se manda; los `system_generated` no se mandan nunca (X no tiene con qué reconocerlos).
- **GA4**: `client_id` guardado y `user_id`. Sin `client_id` no se manda. GA4 acepta eventos de hasta 72 h.

**Consentimiento.** «Activo salvo Rechazar». Si lo último guardado del usuario es `denied`, no se encola nada y lo ya encolado no sale a ninguna plataforma; además se borra lo guardado en `ad_identity`.

**Reintentos y vencimiento.** Cada plataforma se marca aparte (`meta_sent_at`, `x_sent_at`, `ga_sent_at`, `outcome`). Un error 5xx, 408, 429 o de red se reintenta hasta 5 veces (2, 4, 8, 16 min); un 4xx no. Lo que pasa de 6 días se cierra como `expired` (Meta rechaza más de 7). Las filas cerradas se borran a los 30 días.

**Prendido.** Cada plataforma está apagada mientras falta su llave: `META_CAPI_TOKEN` (Meta), `X_PIXEL_TOKEN` + el ID de cada evento en `X_EVENTS` (X), `NEXT_PUBLIC_GA4_ID` + `GA4_API_SECRET` (GA4). La ruta necesita `ADS_DRAIN_SECRET`, igual en Vercel y en el `.env` del VPS.

**Cómo verificar.** Meta: con `META_CAPI_TEST_CODE` en Vercel, Administrador de eventos → Probar eventos. GA4: DebugView no muestra eventos del Measurement Protocol sin `debug_mode`; mirar Tiempo real o el informe de eventos al día siguiente. Cola: `select event_name, outcome, attempts, done_at from ad_conversions_outbox order by id desc limit 20`.
