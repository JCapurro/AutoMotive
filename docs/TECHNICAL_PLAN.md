# Automotive — Plan técnico del MVP

- **Basado en:** [PRD v1.0](PRD.md). Convención: **§N** siempre es una sección del PRD; las secciones de este documento se citan como "sección N" (y en la columna *Plan* de la trazabilidad, solo el número).
- **Estado:** F0–F6 implementadas (worker sobre Supabase Postgres, ingesta por crawl targets, matching con razones, Opportunity Score, motor de notificaciones, web MVP en `web/`, modo asistido con `claude -p`, backoffice `/admin` con el inspector, vistas de métricas y CTA Pro con lista de espera). Sigue F7 (puesta en producción para el piloto, §51); mientras tanto corre en local. Planificada: F8 (barrido por recencia: la captura deja de depender de los modelos buscados).
- **Decisiones tomadas:**
  - Web con **Next.js + Supabase**.
  - Base de datos: **Postgres (Supabase)**, que reemplaza a SQLite.
  - Lenguaje natural con **`claude -p`** durante el piloto, detrás de una interfaz que permita pasar a un **LLM local** en el lanzamiento.

---

## 1. Punto de partida y gaps

Hoy AutoMotive es un bot de Telegram en Python que resuelve el caso "alerta por filtros" de punta a punta:

| Capacidad del PRD | Qué existe hoy | Gap |
|---|---|---|
| Collectors (§41, capa 1) | `scrapers/mercadolibre.py`, `facebook.py`, `v6.py`, `kavak.py` (Playwright). `autocosmos.py` existe pero no está en `REGISTRY` | Se scrapea **por alerta** (`scheduler._run_alert` + `_expand_filters`): el costo crece con la cantidad de usuarios. Las cards no traen descripción, versión, tipo de vendedor ni imágenes completas. |
| Normalización (§41, capa 2) | `normalize.py`, `price_check.py`, `scrapers/_dates.py`, `geo.py`, `fx.py` | `normalize_model` se queda con las 2 primeras palabras, así que mezcla modelo y versión ("fiesta kinetic"). ML completa marca y modelo **desde el filtro** y no desde el aviso. No hay catálogo de versiones. |
| Persistencia de listings (§14) | `listings_cache` en SQLite (`db.upsert_listings`) | No hay `first_seen_at` global ni historial: el upsert pisa precio y km. No guarda descripción, imágenes ni estado. |
| Detección de nuevo (§15) | `seen_listings` **por alerta** + bootstrap silencioso | No distingue "actualizada" ni "re-publicada". No hay bajas de precio. |
| Matching (§16) | `BaseScraper.matches_filters` | Es booleano y no deja razones. Rechaza avisos en otra moneda en vez de convertirlos (`mon != item.moneda`). No hay soft preferences. |
| Opportunity Score (§17–20) | `opportunity.evaluate`: match binario por % bajo la mediana (`db.comparables`) | No hay score 0–100, ni componentes, ni niveles, ni explicación. |
| Notificaciones (§21–22, §32) | `scheduler._format_notification` + `bot.send_message` | Está acoplado a Telegram dentro del scheduler. Tiene un solo tipo de alerta, no hay digest, tope ni log de envíos. |
| Usuarios, web, estados, métricas (§26–39) | Wizard de Telegram (`bot/handlers.py`) | No hay usuarios, web, estados, favoritos, OwnedVehicle, tracking ni backoffice. |
| Observabilidad (§46) | Logs a stdout | No hay registro de corridas ni errores consultables. |

Lo que **se reutiliza tal cual o con cambios chicos**:

- los parsers de cada scraper y `_browser.py`;
- `annotate_partial_price`, `keyword_partial`, `statistical_partial` e `is_suspicious_discount`;
- `geo.filter_listings_by_radius`, `haversine_km`, la tabla local de ciudades y el geocode cache;
- `fx.usd_ars_rate`;
- `parse_relative_date`;
- la lógica de recencia (`scheduler._is_recent`);
- `tools/scraper_cli.py`;
- los tests existentes.

---

## 2. Arquitectura objetivo

Son las cinco capas del §41, repartidas en dos runtimes que comparten Postgres:

```
┌──────────────────────────┐        ┌──────────────────────────────────────────┐
│ Web — Next.js (Vercel)   │◀──────▶│ Supabase                                 │
│ landing, app, admin      │ RLS    │  Postgres · Auth (magic link) · Realtime │
└──────────────────────────┘        └──────────────────────────────────────────┘
                                                   ▲ psycopg (rol de servicio)
┌──────────────────────────────────────────────────┴───────────────────────────┐
│ Worker Python (host siempre prendido: Playwright + sesiones FB/ML)           │
│                                                                              │
│  crawl loop ─▶ collectors ─▶ normalization ─▶ upsert + snapshots             │
│                                                     │                        │
│                                                     ▼                        │
│                               intelligence (matching · comparables · score · │
│                                             red flags)                       │
│                                                     │                        │
│                                                     ▼                        │
│                                notification engine ─▶ Telegram / email / web │
│                                                                              │
│  llm_jobs loop ─▶ LLMProvider (claude -p hoy · LLM local mañana)             │
│  telegram bot   ─▶ vinculación de cuenta + acciones inline                   │
└──────────────────────────────────────────────────────────────────────────────┘
```

Principios:

1. **El worker solo hace conexiones salientes**: Postgres, fuentes, APIs de Telegram y email. La web nunca le habla directo: se comunican por tablas (`llm_jobs`, `search_profiles.rematch_requested_at`, `notifications`). Así el worker puede correr en la PC actual o en un VPS sin exponer puertos.
2. **Los datos tienen un único dueño por capa**:
   - collectors y normalización escriben `listings` y `listing_snapshots`;
   - intelligence escribe `matches`;
   - el notification engine escribe `notifications`;
   - la web escribe `search_profiles`, `user_listing_interactions`, `owned_vehicles` y `events`.
3. **Todo lo del §44 es determinístico**: el LLM solo propone y el usuario confirma.
4. **La app mobile futura (§55) usa el mismo Supabase**: Auth, RLS y Realtime. Cambiar de cliente no toca el worker.
5. **Región de Supabase:** `sa-east-1` (São Paulo), por latencia desde Argentina.

---

## 3. Estructura del repo

Monorepo. El Python actual se mueve a `worker/` con `git mv` para no perder el historial.

```
worker/
  collectors/        ← scrapers/*.py (+ _browser.py, _dates.py); Listing ampliado; fetch_detail() por fuente
  normalization/     ← normalize.py, price_check.py, geo.py, fx.py; vehicle.py (make/model/trim vía catálogo); transmission.py
  intelligence/      matching.py, comparables.py, scoring.py, levels.py, red_flags.py, seller_questions.py
  notifications/     engine.py, digest.py, templates.py, channels/{base,telegram,email,web}.py
  llm/               provider.py (interfaz), claude_cli.py, local.py (futuro), schemas.py, prompts/
  bot/               telegram.py (/start <code>, callbacks inline); el wizard se retira en F4
  db/                pool.py (psycopg), repos/{listings,profiles,matches,notifications,runs,config}.py
  pipeline/          crawl.py (targets + cadencia), ingest.py (upsert/snapshots/dedupe), enrich.py, rematch.py, watchlist.py
  tools/             scraper_cli.py, migrate_sqlite.py, explain_match.py
  tests/
  main.py            orquesta los loops asyncio
  pyproject.toml
supabase/
  config.toml
  migrations/        SQL versionado (supabase CLI)
  seed.sql           sources, app_config, vehicle_catalog inicial
  tests/             tests de RLS/SQL (pgTAP)
web/
  app/               rutas (ver sección 9)
  lib/supabase/      clientes server/browser/admin
  components/
  types/database.ts  generado con `supabase gen types typescript`
docs/
  PRD.md, TECHNICAL_PLAN.md
```

**Mapa de migración de módulos:**

| Hoy | Mañana | Cambio |
|---|---|---|
| `db.py` (SQLite) | `worker/db/` | psycopg 3 con `AsyncConnectionPool`. Las funciones mantienen su nombre donde tiene sentido (`comparables`, `upsert_listings`). |
| `scheduler.py` | `worker/pipeline/crawl.py` + `worker/notifications/engine.py` | `_expand_filters` pasa a derivar **crawl targets**. `_format_notification` pasa a `templates.py`. `_is_recent` se mantiene. |
| `opportunity.py` | `worker/intelligence/{comparables,scoring}.py` | El match binario pasa a ser el score 0–100. El gate anti-anticipo se conserva. |
| `bot/handlers.py`, `bot/catalog.py` | `worker/bot/telegram.py` | El wizard sigue hasta F4. Después el bot solo vincula la cuenta y resuelve acciones inline. `catalog.py` pasa a ser el seed de `vehicle_catalog`. |
| `config.py` + `.env` | `worker/config.py` (infra) + tabla `app_config` (reglas de negocio) | Ver el Apéndice A. |

---

## 4. Modelo de datos (Postgres / Supabase)

Mapea el §40.

- Todas las fechas son `timestamptz` en UTC y se muestran en `America/Argentina/Buenos_Aires`.
- Los IDs de dominio son `bigint identity`. Los usuarios usan el `uuid` de `auth.users`.

### 4.1 Tablas

| Tabla | Propósito | Campos clave |
|---|---|---|
| `profiles` | User (§40), 1:1 con `auth.users` | email, phone, `telegram_chat_id`, `telegram_link_code`, `plan` (free/pro/pass), `plan_expires_at` (Search Pass §34), `role` (user/admin), default_origin (lat/lon/label), created_at |
| `sources` | Fuentes y su cadencia (§42) | id (`mercadolibre`…), enabled, `crawl_interval_seconds`, priority, last_ok_at, consecutive_failures |
| `vehicle_catalog` | VehicleDefinition (§40) | make, model, trim, aliases[], year_from/year_to, transmissions[], fuels[] |
| `search_profiles` | SearchProfile (§13) | user_id, name, `filters` (hard), `preferences` (soft), `raw_query`, origin + `radius_km`, `notification_frequency`, `notify_min_level`, channels[], enabled, `bootstrapped_at`, `rematch_requested_at` |
| `crawl_targets` | Agrupación de profiles por (source, make, model) | query jsonb (rango más amplio, más `year_band`: los años de referencia que lee de más), last_run_at, next_run_at, active, first_run_done |
| `listings` | Listing canónico (§14) | `UNIQUE(source, external_id)` y el resto de la sección 4.2 |
| `listing_snapshots` | ListingSnapshot / histórico (§31) | Una fila **solo cuando cambia algo**: price, price_usd, fx_rate, mileage_km, attrs_hash, `change_kind` |
| `matches` | Match (§40) | `UNIQUE(search_profile_id, listing_id)`, score, level, `score_breakdown`, `match_reasons`, `price_ref`, red_flags, is_backfill, scoring_version |
| `user_listing_interactions` | Estados (§26), descarte (§27), watchlist (§30) | PK (user_id, listing_id), `status`, `saved`, `rejection_reason`, note |
| `owned_vehicles` | OwnedVehicle (§39) | user_id, listing_id, search_profile_id, snapshot del vehículo, purchase_price/currency/date, `automotive_influence` |
| `notifications` | Log de alertas (§21–22) | user_id, match_id, listing_id, `kind`, channel, status, dedupe_key, payload, sent_at, opened_at, clicked_at |
| `events` | Tracking (§35–38) | user_id, name, props, created_at |
| `llm_jobs` | Cola de trabajos del LLM (§43) | user_id, kind, input, output, status, error, provider, latency_ms |
| `collector_runs` | Observabilidad (§46) | source, target_id, started/finished, status, found/new/updated, error |
| `pipeline_errors` | Errores de normalización y notificación (§46) | stage, ref, error, created_at |
| `app_config` | Pesos, umbrales y límites configurables (§18, §20, §33) | key, value jsonb, updated_at |
| `geocode_cache`, `fx_rates` | Soporte | Igual que hoy / cotización diaria (blue y oficial) |

### 4.2 DDL de las tablas centrales (boceto)

```sql
create type listing_status     as enum ('active','gone');
create type match_level        as enum ('high','good','match','low');
create type notify_frequency   as enum ('immediate','daily');
create type interaction_status as enum ('new','seen','interested','discarded',
                                        'contacted','visit_scheduled','purchased');
create type rejection_reason   as enum ('too_expensive','too_many_km','wrong_trim','location',
                                        'automatic','seller','apparent_condition',
                                        'documentation','other');

create table listings (
  id                   bigint generated always as identity primary key,
  source               text not null references sources(id),
  external_id          text not null,
  url                  text not null,
  title                text not null,
  description          text,
  make text, model text, trim text, year int,
  price                numeric, currency text check (currency in ('USD','ARS')),
  price_usd            numeric,
  mileage_km           int,
  transmission         text,              -- 'manual' | 'automatic' | null
  fuel                 text,
  location_text        text, lat double precision, lon double precision,
  seller_name          text, seller_type text,   -- 'private' | 'dealer' | null
  images               jsonb not null default '[]',
  attributes           jsonb not null default '{}',
  published_at         timestamptz,
  first_seen_at        timestamptz not null default now(),
  last_seen_at         timestamptz not null default now(),
  status               listing_status not null default 'active',
  price_partial        boolean not null default false,
  price_partial_reason text,
  normalization_confidence real,
  fingerprint          text,
  probable_repost_of   bigint references listings(id),
  enriched_at          timestamptz,
  unique (source, external_id)
);
create index on listings (make, model, year);
create index on listings (fingerprint);
create index on listings (first_seen_at desc);

create table listing_snapshots (
  id          bigint generated always as identity primary key,
  listing_id  bigint not null references listings(id) on delete cascade,
  observed_at timestamptz not null default now(),
  price numeric, currency text, price_usd numeric, fx_rate numeric,
  mileage_km  int,
  attrs_hash  text not null,
  change_kind text not null   -- new | price | mileage | description | images | attrs
);
create index on listing_snapshots (listing_id, observed_at desc);

create table search_profiles (
  id                     bigint generated always as identity primary key,
  user_id                uuid not null references profiles(id) on delete cascade,
  name                   text not null,
  filters                jsonb not null,
  preferences            jsonb not null default '{}',
  raw_query              text,
  origin_lat double precision, origin_lon double precision, radius_km real,
  notification_frequency notify_frequency not null default 'immediate',
  notify_min_level       match_level not null default 'good',
  channels               text[] not null default '{telegram,web}',
  enabled                boolean not null default true,
  bootstrapped_at        timestamptz,
  rematch_requested_at   timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table matches (
  id                bigint generated always as identity primary key,
  search_profile_id bigint not null references search_profiles(id) on delete cascade,
  listing_id        bigint not null references listings(id) on delete cascade,
  score             smallint not null check (score between 0 and 100),
  level             match_level not null,
  score_breakdown   jsonb not null,
  match_reasons     jsonb not null,
  price_ref         jsonb,
  red_flags         jsonb not null default '[]',
  is_backfill       boolean not null default false,
  scoring_version   text not null,
  generated_at      timestamptz not null default now(),
  updated_at        timestamptz not null default now(),
  unique (search_profile_id, listing_id)
);
create index on matches (search_profile_id, score desc, generated_at desc);

create table user_listing_interactions (
  user_id          uuid not null references profiles(id) on delete cascade,
  listing_id       bigint not null references listings(id) on delete cascade,
  status           interaction_status not null default 'new',
  saved            boolean not null default false,
  rejection_reason rejection_reason,
  note             text,
  updated_at       timestamptz not null default now(),
  primary key (user_id, listing_id)
);
```

### 4.3 Forma de `filters` y `preferences`

Hay **un vehículo por Search Profile**, siguiendo el §13 ("múltiples búsquedas" antes que una sola compleja). Si el usuario escribe "Fiesta Titanium… también Polo Highline", el modo asistido propone **dos profiles**.

```jsonc
// filters: hard filters (§16). Si alguno da "fail", no hay match.
{
  "make": "Ford", "model": "Fiesta",
  "trims": ["Titanium"], "trim_strict": false,  // con trim_strict=false, la versión es soft
  "year_min": 2016, "year_max": 2018,
  "price_max": 11500, "currency": "USD",         // se compara convirtiendo con fx, no descartando
  "km_max": 150000,
  "transmission": "manual",
  "fuel": null,
  "sources": ["mercadolibre", "facebook", "v6", "kavak"]
}
// preferences: soft (§16). Alimentan el score.
{
  "km_target": 120000, "price_target": 10500,
  "preferred_trims": ["Titanium"], "seller_type": "private",
  "colors": [], "max_distance_km": 30
}
```

La ubicación va en columnas propias (`origin_*`, `radius_km`) porque la usa `geo.py`. "AMBA" es un preset: centro en CABA y 60 km.

### 4.4 RLS y seguridad

- `search_profiles`, `user_listing_interactions`, `owned_vehicles`, `notifications`, `events` y `llm_jobs`: el usuario accede solo a sus propias filas (`user_id = auth.uid()`).
- `matches`: el usuario los lee a través de sus profiles (`exists (select 1 from search_profiles sp where sp.id = search_profile_id and sp.user_id = auth.uid())`). Solo el worker los escribe.
- `listings` y `listing_snapshots`: cualquier usuario autenticado los lee. Solo el worker los escribe.
- `app_config`, `collector_runs`, `pipeline_errors` y `crawl_targets`: sin acceso desde el cliente. El admin los lee del lado del servidor con la service role, después de chequear `profiles.role = 'admin'`.
- Límites del plan (§33): un trigger `before insert` en `search_profiles` lee `app_config.plan_limits` y solo actúa si `plan_limits.enforced = true`. Durante el piloto queda apagado, pero se registra el evento `plan_limit_hit` para medir.

### 4.5 Migración desde SQLite (`worker/tools/migrate_sqlite.py`)

1. `listings_cache` → `listings`, más un snapshot `new` por cada fila. `first_seen_at` sale de `scraped_at`, que es lo mejor que tenemos.
2. `alerts` → `search_profiles`: una fila por combinación (marca, modelo) que exista en el catálogo. Se toma un mapeo `telegram_user_id → email` por argumento y se crean los usuarios con la Admin API de Supabase.
3. `seen_listings` → `matches` con `is_backfill = true`, así no se vuelve a notificar lo ya visto.
4. `geocode_cache` se copia tal cual.

El script es idempotente y tiene modo `--dry-run`.

---

## 5. Pipeline de ingesta (§14, §15, §42)

### 5.1 Crawl targets

- **Derivación:** `crawl_targets` se recalcula en cada tick a partir de los `search_profiles` habilitados. Agrupa por `(source, make, model)` y toma el rango más amplio: año mínimo y máximo, `km_max` más alto (o ninguno) y **sin filtro de precio en origen**, porque los precios se convierten de moneda después.
- **Banda de años de referencia** (`REFERENCE_YEAR_BAND`, 1 por defecto; 0 la apaga). Los comparables usan año ±1 (6.2), y un target que lee exactamente los años de sus búsquedas corta el pool en los bordes: en el año mínimo infla la referencia (Ka +2,4 %, Fiesta +2,6 %, Mondeo +3,0 %) y en el máximo la desinfla. El target conserva el rango de sus búsquedas y agrega `query.year_band`, y el colector lee un año más de cada lado (`crawl.scraper_filters`):
  - siempre en las fuentes que leen todo su stock (deruedas, rosariogarage, autocosmos, kavak y v6);
  - en Mercado Libre solo en las lecturas de una pasada por "Publicados hoy" (`_recency.one_request_read`, la misma regla que usa el colector); nunca en la primera corrida ni después de un hueco, que fechan cada aviso abriendo su ficha;
  - nunca en Facebook (`YEAR_BAND = False`: una tarjeta sin fecha guardada que los datos de la página de búsqueda tampoco fechan cuesta una ficha de 30 s dentro del tope `RECENT_FB_MAX_DATE_FETCHES`, y con `FB_FEED_DATES=0` todas), ni en targets `count_only` o de inventario.

  Las filas de la banda alimentan `comparables()`. Nunca matchean las búsquedas del target (el matching usa los años exactos). En las fuentes sin ventana de publicación nunca son noticia para esas búsquedas ni cuentan en 2.5 para el target (regla `band`, 5.7). Para cualquier otra búsqueda (una sin modelo, otro target de la misma fuente) son noticia como cualquier aviso, con dos excepciones (5.7). La primera lectura de la banda es backfill para las búsquedas del lote (las sin modelo), salvo lo que cubre otro target; a las búsquedas de otro target que lee esos avisos les siguen llegando como alta. El escalón de banda (la banda ya leída que vuelve de golpe) es backfill para todas. En Mercado Libre, una fila de banda de "Publicados hoy" es una novedad real, y en v6 también si su `published_at` es reciente. Se enriquecen si no traen caja (5.5). Agregar la banda no reinicia el bootstrap (no cambia la política de publicación ni sube `POLICY_VERSION`). Subir `comparables.year_tol` **no** ensancha el crawl: el sesgo volvería en parte.

  Al desplegar, `comparables()` (fase 1, 6.2) ya cuenta la banda como cubierta por el target antes de su primera lectura con banda: hasta esa corrida (una como máximo, unos 60 min en deruedas y rosariogarage, las únicas `confirm_sources` con banda) salen del pool las filas de esos años vistas por última vez más de 36 h antes de la última corrida. Las que siguen publicadas vuelven con esa lectura.
- **Por qué:** el costo pasa a depender de cuántos modelos se buscan y no de cuántos usuarios hay. Esto también habilita al revendedor del §9, que busca muchos modelos.
- **Búsquedas vencidas (mail 2.5):** durante las 3 semanas posteriores al vencimiento solo se cuentan. Usan los targets de las búsquedas activas tal como están; si un modelo no lo pide ninguna búsqueda activa, queda un target `count_only` que corre una vez por día. Ver [MAILS_DE_PLAN.md](MAILS_DE_PLAN.md#el-rastreo-de-esas-3-semanas).
- **Cadencia:** `next_run_at = last_run_at + sources.crawl_interval_seconds`. Valores iniciales:

  | Fuente | Intervalo |
  |---|---|
  | MercadoLibre | 5–10 min |
  | V6 y Kavak | 30 min |
  | Facebook | 45–60 min (anti-bot) |

  Más adelante, el plan Pro puede bajar el intervalo de los targets de sus usuarios (§52).
- **Concurrencia:** fuentes distintas corren en paralelo, como hoy con `asyncio.gather`. Dentro de una misma fuente, los targets van en serie y con jitter.

### 5.2 Normalización

Por cada `Listing` que devuelve un collector:

1. **make, model y trim**: se sacan del título y los atributos, con match contra `vehicle_catalog` (aliases + `rapidfuzz`, que ya está en `requirements.txt`). Si no se puede resolver, se usa el make/model del target, pero con `normalization_confidence` más baja. Así se corrige el problema actual de ML, que copia el filtro.
2. **transmisión y combustible**: por regex sobre el título y los atributos ("manual", "MT", "6MT", "AT", "CVT", "automática", "Tiptronic"…).
3. **precio**: `keyword_partial` como hoy, más `price_usd` con `fx.usd_ars_rate()`. La cotización del día se guarda en `fx_rates`.
4. **ubicación**: `geo.geocode_location` con cache, igual que hoy.
5. **published_at**: los parsers actuales (`parse_relative_date`).

### 5.3 Upsert, snapshots y detección de cambios

```
upsert (source, external_id):
  insert  → first_seen_at = last_seen_at = now(); snapshot change_kind='new'; evento listing_new
  update  → last_seen_at = now(); status = 'active'
            if price o mileage o hash(description) o hash(images) o hash(attrs clave) cambió:
                snapshot con change_kind; evento listing_updated
                if price_usd bajó ≥ app_config.price_drop_min_pct: evento price_drop
```

- Todo se hace en una transacción por batch.
- Los eventos (`listing_new`, `listing_updated`, `price_drop`) son una cola en memoria dentro del mismo ciclo del worker. Alimentan matching y notificaciones sin polling adicional.

### 5.4 Re-publicaciones (§15, heurística imperfecta aceptada)

- `fingerprint = hash(make, model, year, round(km, -3), seller_name normalizado, location normalizada)`.
- Cuando entra un listing nuevo: si existe otro con el mismo fingerprint en los últimos 60 días y su precio difiere menos de 10%, se completa `probable_repost_of`.
- El match se genera igual, pero la alerta dice "re-publicado" y **no** cuenta como oportunidad nueva.
- Se excluye de los comparables para no contar dos veces el mismo auto, mientras su original cuente (6.2).
- **Reaparición en una fuente sin fecha** (`worker/pipeline/news.py`). El fingerprint falla cuando la tarjeta no trae la ubicación de la copia ya enriquecida (rosariogarage). Por eso un alta se compara también con las copias de la misma fuente que **no** vinieron en esta lectura completa: misma marca, modelo, año y vendedor, km ±100, versión compatible (la misma, o una es la otra más palabras: XLS y XLS Pack, nunca LT y LTZ) y caja compatible, precio ±10 %, vista en los últimos 60 días, más la misma foto en autocity y carone y la misma patente en gruporandazzo. Sin vendedor pide el mismo km y, además, que la copia vieja se haya visto hasta 72 h antes o tenga el mismo título: los particulares redondean el km. Solo corre en las fuentes cuyas lecturas son completas, las de `app_config.comparables.confirm_sources`: usadossantafe corta sin avisar. kavak ya pagina y rosariogarage marca como incompleta la lectura que llega a su tope, pero entran a `confirm_sources` recién con el OK de Juan (6.2). autocosmos también queda afuera: una página que falla deja la corrida incompleta, pero el tope de 20 páginas y una página sin tarjetas nuevas todavía cierran una lectura que se toma por completa (6.2). Si coincide, va a backfill y queda marcada en `attributes._not_news` (reason `reappearance`, `prev_id`). Una baja de 3 % o más (`price_drop_min_pct`) pasa igual, con la etiqueta "re-publicado" (`attributes._republished`). `probable_repost_of` se escribe recién con `NEWS_LINK_REPOST=1`, cuando los comparables cuenten la copia viva, y apunta a la copia inmediatamente anterior, no a la raíz: `comparable_listings` cuenta un repost mientras no cuente la copia a la que apunta, así que cada cadena cuenta una sola vez.

### 5.5 Enrichment de la ficha

- **Solo** para listings que generan al menos un match y no tienen `enriched_at`.
- También las filas de la banda de años de referencia (5.1) que no traen caja: los comparables las necesitan en los niveles de versión y caja. Van al final de la cola de su fuente y se leen **sin** el LLM (`DescriptionLLM.refine`), así que no gastan ni compiten por `description_facts.llm_daily_cap`.
- Cada collector implementa `fetch_detail(url)` para traer descripción, versión, transmisión, tipo de vendedor, imágenes y atributos.
- Tiene una cola propia con rate limit por fuente.
- Al terminar se **re-evalúa el match**, porque la transmisión o la versión pueden pasar de `unknown` a un valor concreto, y se recalculan los red flags.

### 5.6 Watchlist refresher (§30)

Que un aviso no aparezca en el listado **no prueba** que se haya ido: solo se leen las primeras 96 publicaciones, ordenadas por más nuevas. Por eso hay un loop diario que:

1. recorre los listings con `saved = true` o con estado `interested`, `contacted` o `visit_scheduled`;
2. llama a `fetch_detail`;
3. si la publicación dio 404, está pausada o vendida, marca `status = 'gone'` y emite `listing_gone` (un aviso vendido de autocosmos sigue respondiendo 200 con el auto: `parse_detail` lo reconoce por la marca `m-vendido` o el texto «Este auto ya fue vendido» dentro del aviso);
4. si no, compara contra el último snapshot, con la misma lógica de la sección 5.3.

Además, cuando la publicación lleva X días publicada (`app_config.watchlist_stale_days`), emite un evento informativo.

La misma pasada revisa los listings con un match (nivel mayor que `low`) que el crawl dejó de ver: pasaron las páginas que lee la búsqueda, así que solo la ficha dice si bajaron de precio o terminaron. Entran si no se vieron en `unseen_hours`, a lo sumo cada `recheck_hours`, con hasta `per_source` por pasada y fuente, y solo los vistos por primera vez hace menos de `max_age_days` (`app_config.watchlist_matched`). No emiten el evento "lleva X días".

### 5.7 Bootstrap (evita el diluvio inicial; se conserva la idea actual)

- **Profile nuevo o editado:** la web marca `rematch_requested_at`. El worker corre el matching contra `listings` activos de los últimos 30 días y crea `matches` con `is_backfill = true`, que **no se notifican**. El usuario ve resultados en la web enseguida ("first value", §36).
- **Target nuevo:** la primera corrida (`first_run_done = false`) no notifica. Los matches de esa corrida también quedan como backfill.
- **Recencia:** se mantiene `RECOMMENDED_MAX_AGE_DAYS` cuando la fuente expone `published_at` (`_is_recent`).
- **Fuentes sin fecha** (todas menos Mercado Libre y Facebook; `worker/pipeline/news.py`). Ahí "nuevo" es "un ID que nunca vimos", así que el stock viejo puede parecer novedad. Después del ingest, `news.classify` manda a backfill, para todas las búsquedas, las altas que no son noticia y las marca en `listings.attributes._not_news` {reason, run_id, target_id, prev_id}:
  - **escalón** (`NEWS_GUARD_STEP`): 5 altas o más, y altas×2 ≥ el mayor `found` de las 3 corridas ok anteriores que leyeron algo (no en targets de inventario). Si todas las corridas ok del target leyeron 0 (nunca cargó), la base es 0: su stock entero es un escalón y sus primeros 1 a 4 autos son noticia. Las filas que el prefiltro readmite (`prefilter_rejected`) no cuentan y van a backfill;
  - **envolvente** (`NEWS_GUARD_ENVELOPE`): cada lectura completa de un target por modelo guarda en `crawl_targets.query._read` el año y km que se le mandaron al colector (`news.read_envelope`; no en ML, FB, carrocería ni inventario). Un alta de la corrida siguiente que cae fuera de ese `_read` es stock que una búsqueda más amplia trae ahora (kavak Fiesta 05/10). El `_read` es el de la query reclamada: si la búsqueda se amplía durante la lectura, lo nuevo sigue afuera en la próxima. Una lectura incompleta no lo actualiza. `sync_targets` lo conserva y no reescribe la fila si solo cambia `_read`. No se marca lo que otro target activo y ya bootstrappeado de la misma fuente habría guardado si fuera viejo (`news._covered`): es novedad para todas las búsquedas. Uno que lee todo el stock de su carrocería (o de inventario) lo cubre si cae dentro de los años y km que su última lectura completa le mandó al colector (`query._covers`, `news.read_covers`, banda incluida; inventario `{}`), porque el colector de kavak descarta lo que pasa de esas cotas antes del prefiltro, y si su prefiltro no lo descartó entonces (`prefilter_rejected`, que `finish_target` escribe en el mismo UPDATE que `_covers`, así que nunca le falta lo que descartó la lectura de `_covers`; una lectura parcial solo le suma lo que descartó ella): kavak 'suv' y un EcoSport ampliado a 2012. Sin `_covers` (un target por carrocería sin una lectura completa guardada) no cubre nada. Un target por modelo hermano lo cubre si es de su marca y modelo y cae dentro de los años y km de sus búsquedas y de su `_read`; sin `_read` no cubre nada, porque su query pudo ampliarse después de su última lectura (deruedas 'Sandero 2019-2022' y un Sandero que la banda o la ampliación de un Stepway guarda primero). `sync_targets` conserva `_covers` como `_read`;
  - **reaparición** (`NEWS_GUARD_REAPPEARANCE`, sección 5.4), solo en lecturas completas de las `confirm_sources`;
  - **banda** (`NEWS_GUARD_BAND`): un aviso cuyo año cae fuera de los años de las búsquedas del target, que solo trajo `query.year_band` (5.1). `news.band_ids` lo decide con la fila guardada sola y `scheduler.process_batch` lo pregunta en cada lote, aunque `classify` falle o se reintente: es backfill para las búsquedas del target (`query.profile_ids`, que igual no pueden matchearlo) y no se cuenta en 2.5 para ese target. Para las demás búsquedas es noticia. La excepción es la **primera lectura de la banda** (`news.old_band`: los años de banda que el `_read` del target todavía no cubría, al encenderla o cuando una búsqueda mueve su borde, salvo lo que cubre otro target, como en la envolvente): ese stock es viejo, backfill para todas las búsquedas del lote, y `classify` lo marca `band` antes que la envolvente. Como `first_run`, la marca `band` vale solo para el target que la puso: otro target que quiere ese aviso (un target por carrocería de Kavak, un modelo hermano en deruedas) lo sigue recibiendo como cualquier alta. El escalón de las altas del target no cuenta los avisos de banda, y su base se escala por la parte de la lectura dentro de los años de las búsquedas solo si la lectura anterior ya tenía la banda. Como la banda ya leída es noticia para una búsqueda sin modelo, tiene además su propio escalón: si la lectura anterior ya tenía la banda, todas las altas menos la primera lectura de la banda, contra el `found` entero. Si salta, se marcan `step` solo los avisos de banda (stock viejo que vuelve de golpe en una búsqueda angosta, o en un target que nunca cargó), y las altas de los años de las búsquedas siguen con el escalón de antes;
  - **primera corrida vacía** (`NEWS_GUARD_EMPTY_FIRST`), solo en las 7 fuentes sin fecha (`news.UNDATED_SOURCES`: autocity, autocosmos, carone, deruedas, gruporandazzo, kavak y rosariogarage): una primera corrida con found=0 no completa el bootstrap, así que la lectura siguiente sigue siendo primera. Vale para 2 corridas vacías seguidas como máximo; la tercera completa el bootstrap, y el primer auto de una búsqueda angosta es noticia. En esa primera corrida "retenida", `match_alert` deja pasar como noticia las filas con `published_at` reciente, igual que en la primera corrida de otro target.

  Un alta con `published_at` reciente (v6) nunca se silencia. `match_alert` trata como backfill las marcadas aunque se reintente el lote (falla `on_batch` o se reinicia el worker), y el conteo 2.5 no las cuenta. Las altas de una primera corrida se marcan `first_run`, solo para 2.5, y se saltean únicamente para el target que las guardó. Si `classify` falla, queda en `pipeline_errors` ('news') y todo es noticia, como antes. `classify` corre apenas termina el ingest, antes de cerrar la corrida, y se retoma: si un reinicio corta entre el ingest y las marcas, la corrida siguiente del target clasifica también las filas que vio por primera vez después del fin de su última corrida que llegó a `classify` (la que registra `collector_runs.new`) y siguen sin marca. Una corrida que falla en el colector o en el ingest no cierra esa ventana. Si antes las ve otro target de la misma fuente, las clasifica él con su propia lectura, que puede no ser un escalón. Una corrida incompleta que no es primera reintenta con el intervalo de la fuente (`NEWS_PARTIAL_RETRY`). Cada flag se apaga con 0 en el `.env`.

  El bootstrap de un target vuelve a empezar (`first_run_done = false`, en el mismo UPDATE de `sync_targets`) en tres casos: cuando cambia `publication_policy`; cuando vuelve un target de `news.UNDATED_SOURCES` que estuvo inactivo al menos un día (`targets.REACTIVATION_IDLE_SECONDS`, contado desde su `updated_at`; flag `NEWS_GUARD_REACTIVATION`), porque lo que encuentra se publicó mientras nadie lo leía, y esa vuelta descarta `_read` y `_covers`; y cuando el colector declara o sube `COVERAGE_VERSION` (`query.coverage`): un colector que pasa a leer más de la fuente, como kavak paginando, recarga sus targets una vez en silencio. Si el reinicio por `publication_policy` o por `COVERAGE_VERSION` toca un target que lee por fecha (Facebook), también vacía su memoria de fechas (`prefilter_rejected`). Una pausa más corta (una búsqueda pausada un momento) no cambia nada, y un tick que no pudo leer las búsquedas contadas no da de baja los targets count_only. El `updated_at` es el de la baja, salvo que la baja llegue con una corrida en vuelo: su cierre (`finish_target`) lo vuelve a mover, y `release_claims` también al arrancar, así que el día puede empezar a contar hasta `LEASE_SECONDS` (55 min) más tarde. Una edición de la query, ampliarla incluida, no reinicia nada: lo nuevo lo cubre la envolvente. La primera corrida de un target que ya había corrido (cualquiera de esos reinicios, y también la que sigue a una primera lectura vacía retenida) silencia sus altas, pero sigue avisando las bajas de precio de lo que ya estaba guardado a quien lo tenía: lo guardado por el usuario, los matches de novedad (`is_backfill = false`: los guardó como noticia un lote que leyó el aviso, así que al precio guardado o a uno anterior, aunque sean de la última corrida antes del reinicio o de una corrida parcial) y los matches backfill generados antes del `last_run_at` del target (`matches.generated_at`). No al backfill de esa misma corrida ni al del rematch de una búsqueda creada durante la pausa, que nunca vieron el precio de antes. Una lectura vacía retenida no mueve el `last_run_at` de un target que ya había corrido (`finish_target` con `bootstrap=False`), así que la corrida que la sigue corta en el `last_run_at` que dejó la última corrida que lo movió antes de esa lectura (que también pudo ser una lectura vacía, la primera de un target nuevo), como si la vacía no hubiera pasado. Un target nuevo fija con ella su primer `last_run_at`, que es el corte de su corrida retenida. Como en cualquier corrida, la baja de precio llega a lo guardado o a un match de nivel `match` o mejor; seguir un aviso solo cuenta para `listing_gone`.

---

## 6. Intelligence (§16–20, §24, §25, §44)

Todo este módulo es determinístico, puro y testeable. El LLM no participa.

### 6.1 Matching

`match(listing, profile) → MatchResult | None`. Por cada hard filter se genera una razón:

```jsonc
"match_reasons": {
  "model":        {"result": "ok",      "detail": "Ford Fiesta"},
  "year":         {"result": "ok",      "detail": "2017 ∈ 2016–2018"},
  "transmission": {"result": "unknown", "detail": "la publicación no lo informa"},
  "price":        {"result": "ok",      "detail": "USD 10.300 ≤ 11.500"},
  "km":           {"result": "ok",      "detail": "112.000 ≤ 150.000"},
  "location":     {"result": "ok",      "detail": "Vicente López · 18 km"},
  "trim":         {"result": "ok",      "detail": "Titanium (preferida)"}
}
```

- Un `fail` descarta el listing. Un `unknown` lo deja pasar, igual que hoy `matches_filters`, pero penaliza el score y en la UI se muestra "❔ no informado".
- **Moneda:** el precio se compara convirtiendo con fx. Se elimina el descarte actual por moneda distinta.
- La base del código es `BaseScraper.matches_filters`, ampliada para devolver razones en vez de un booleano.
- **Cuándo corre:**
  - en `listing_new`;
  - en `listing_updated` (re-score);
  - después del enrichment;
  - en el rematch de un profile;
  - en un **re-score nocturno** de los matches activos de los últimos 14 días, porque la mediana se mueve.
  - Si cambia `scoring_version`, se re-scorea todo.

### 6.2 Comparables y Price Intelligence (§19)

Una función SQL `comparables(listing_id)` que usa `percentile_cont` sobre el pool de `comparable_listings(listing_id)`:

- misma marca y modelo;
- año ±1;
- km ±25%;
- `last_seen_at` dentro de los últimos 30 días;
- sin `price_partial` y sin el propio listing;
- sin los avisos que una lectura completa posterior ya no vio (ver abajo);
- un repost (`probable_repost_of`) cuenta solo si su original no cuenta, y nunca en el pool de su original;
- los `gone` cuentan (decisión de Juan, 0f348a8), salvo que `gone_max_age_days` diga otra cosa;
- todo en `price_usd`.

**Avisos sin confirmar (comparables fase 1, migración 20261105120000):** `crawl_targets.last_run_at` solo avanza después de una corrida completa, y las fuentes sin fecha leen todo su stock dentro de la query del target en cada corrida. Por eso, si un target que cubre un aviso corrió más de `confirm_grace_hours` (36) después de que el aviso se vio por última vez, una lectura completa lo buscó y ya no lo vio: el aviso deja de contar.
- Solo para las fuentes de `app_config.comparables.confirm_sources`: hoy autocity, carone, deruedas, gruporandazzo, mardelusados, rosariogarage y, desde la fase 2, mercadolibre. kavak (desde E6 lee todas las páginas de un modelo: ver abajo; entra con un UPDATE y el OK de Juan), autocosmos (antes un 4xx daba una corrida "ok" truncada; ahora una página que falla después de la primera deja la corrida incompleta, `failed` en `collector_runs`, que suma a la racha de fallas de la fuente y no entra en la base del escalón; en la primera, todo lo que no sea 200, 404 o 410 falla la corrida, y un 401, 403 o 429 además pausa la fuente, `CollectorBlocked`; en la ficha, igual: un 401, 403 o 429 pausa la fuente y otro status que no sea 200, 404 o 410 se reintenta, nunca da el aviso de baja) y usadossantafe (la carga del catálogo pierde un tercio del stock de vez en cuando) quedan afuera hasta que sus lecturas sean completas; Facebook y v6 también. Sin la clave, nada cambia.
- **Lecturas parciales (E6).** Un colector que se queda con lo que leyó devuelve `SearchResults(complete=False, reason=...)` y `crawl` cierra la corrida como `failed` con el error `partial: <motivo>` (`collectors.base.PARTIAL_PREFIX`), sin mover el `_read` ni el escalón. Lo hacen autocosmos (una página posterior a la primera que falla o no responde 200), rosariogarage (una categoría que llega a `MAX_PAGES` = 20 con otra página por leer: antes devolvía una lista que parecía completa y solo dejaba un warning en el log) y kavak (una página posterior que falla, o el tope de `MAX_PAGES` = 40). `tools/platform_health.py` no cuenta esas corridas como fallas del colector: alerta con 6 seguidas (`PARTIAL_RUNS`) y, si alguna de las últimas es una falla real, con la racha de 3 de siempre; los topes de fechas de ML y Facebook (`DATE_FETCH_LIMIT`) siguen con su gracia de primera carga y después alertan como falla. La racha de `sources.consecutive_failures` (alerta de Telegram al admin) sí las suma, como cualquier corrida `failed`. El prompt del repairbot dice que un `partial:` es esperado.
- **kavak pagina (E6).** Una búsqueda por marca y modelo lee `/ar/usados/{marca-modelo}?page=N` con GET (30 autos por página, desde 0, renderizado en el servidor, el mismo mecanismo de los targets por carrocería) hasta la última página que declara la primera, como mucho `MAX_PAGES` = 40. Antes manejaba el navegador y la lista se detenía en 30 tarjetas: un Renault Sandero con 37 resultados (24/10/2026, 2 páginas; las reservadas, sin precio, van al final) perdía 7. `KavakScraper.COVERAGE_VERSION = 2`: el primer sync del worker nuevo reinicia `first_run_done` de los targets de kavak y lo que la lectura más ancha encuentra es backfill, sin notificaciones (`test_kavak_paginated_past_its_30_cards_tells_none_of_the_5_it_now_reads`). Fixtures: `tests/fixtures/html/kavak_model_sandero_p0.html` y `_p1.html`.
- Cubre el aviso un target de la misma fuente, sin carrocería, de inventario o de su marca y modelo, cuya query (± `year_band`) incluye su año y sus km. Un año o km desconocido no queda cubierto por una cota.
- Si el crawler no corre, no se saca nada: sin una corrida posterior no hay evidencia.
- `listing_unconfirmed(...)` devuelve los targets que lo prueban. `comparable_listings()` es el pool; `comparables()` lo inlinea y la web lo lee por `comparable_pool()` (security definer, para authenticated), así el score y la lista de autos parecidos de la ficha usan el mismo pool.
- `gone_max_age_days` (sin setear): 0 saca los `gone`, N los deja N días desde que se vieron por última vez.
- No da de baja nada: los fantasmas siguen en el feed (eso es F8, abajo). Rollback sin deploy: `value - 'confirm_sources'`.

**Mercado Libre (comparables fase 2, migración 20261106120000):** una corrida de ML lee lo publicado en una ventana ("Publicados hoy"), no todo el stock, así que nunca vuelve a buscar un aviso viejo. Por eso la evidencia pasó a ser `crawl_targets.last_full_read_at`: cuándo empezó la última lectura de todo el stock del target.
- En las fuentes sin fecha se mueve junto con `last_run_at` (`finish_target(full_read=True)`); la migración copió `last_run_at` sin tocar `updated_at`.
- Un target de ML por modelo lee todo su stock cada `FULL_READ_HOURS` (48) dentro de su corrida (`crawl.full_read`, `MercadoLibreScraper.full_read`): todas las páginas de su búsqueda (marca, modelo, años ± `year_band` y km, lo que `listing_unconfirmed` toma como cubierto), sin fechas ni ingest. Una por fuente cada `FULL_READ_SPACING_SECONDS` (30 min) como mucho; `FULL_READ=0` la apaga. Con `STOCK_READ=1` esa caminata también guarda las tarjetas como stock viejo (`stock_read`, `crawl.stock_reads`), y un target nuevo o ensanchado lee su stock en la próxima corrida: ver `docs/PLAN_PRIMERA_LECTURA_COMPLETA.md`.
- ML sirve 42 páginas (2.016 avisos) por búsqueda: una más grande se lee año por año, y sin `year_min`, los años anteriores a los últimos 15 en una sola búsqueda. Es completa solo si cada búsqueda trae su cantidad de páginas, todas menos la última llenas y ninguna repetida; si no, no prueba nada.
- Los avisos que ve reciben `listings.last_full_seen_at`, y una lectura completa fija `last_full_read_at` en su inicio. Un aviso deja de contar si el target lo leyó todo más de 36 h después del mayor entre `last_seen_at` y `last_full_seen_at`. `last_seen_at` no cambia: los 30 días de `max_age_days` siguen contando desde la corrida que lo guardó, y la lectura completa no suma avisos al pool, solo saca los que ya no están.
- Un muro pausa la fuente como cualquier corrida (`CollectorBlocked`); otra falla queda en `error_log` y la corrida sigue.
- Medido el 24/10/2026: Ford Ka 2009+ (1.045 avisos, 22 páginas, 143 s) y Gol Trend (1.079, 23 páginas), sin partir por año. De los 576 Ka activos guardados no vio 28; de 12 revisados a mano, 11 ya estaban finalizados o pausados y uno seguía publicado (un Freestyle que la paginación por relevancia corrió de página). Ese vuelve al pool cuando otra lectura completa lo ve.

**Cascada de especificidad**: se usa el primer nivel que llega a `n ≥ app_config.comparables.min_n` (hoy 5):

1. misma versión y misma transmisión;
2. misma transmisión;
3. solo el modelo.

Devuelve `{median, p25, p75, n, diff_pct, level_used}`, y eso se guarda en `matches.price_ref`.

**Copy obligatorio:**
- "X% debajo del mercado observado", "publicaciones comparables (n=…)", "precio publicado".
- Prohibidos (hay un test de lint sobre los templates): "vale", "precio real", "tasación".

### 6.3 Opportunity Score 0–100 (§17–18)

```
score = round(100 · Σ wᵢ·cᵢ / Σ wᵢ)      cᵢ ∈ [0,1], wᵢ desde app_config.score_weights
```

| Componente | Peso inicial | Curva inicial (`clamp` a [0,1]) | Explicación que se guarda |
|---|---|---|---|
| Precio | 35 | `0.5 + d/20`, con d = % bajo la mediana. Si `n < min_n`: c = 0.5 | "8% debajo de 23 comparables" / "sin comparables suficientes" |
| Match | 25 | Fracción de soft preferences cumplidas (1 si no hay) − 0.15 por cada hard filter `unknown` | "cumple 3/3 preferencias; transmisión no informada" |
| Kilometraje | 15 | `0.5 + 1.25·(1 − km / mediana_km_comparables)`; 0.5 si no hay datos | "10% menos km que comparables" |
| Versión | 10 | Preferida = 1 · desconocida = 0.5 · otra = 0.2 | "versión Titanium (preferida)" |
| Recencia | 10 | `0.5^(horas/24)`, con la edad desde `published_at` o, si falta, `first_seen_at` | "publicado hace 4 min" / "detectado hace 4 min" |
| Completitud | 5 | Fracción de campos clave presentes: año, km, precio, transmisión, versión, ubicación, descripción de 150+ caracteres, 3+ imágenes, tipo de vendedor, fecha | "6/10 datos informados" |

**Guardas que vienen de `price_check`:**
- con d ≥ 65%, no hay match "oportunidad": el listing se trata como precio parcial (`statistical_partial`);
- con 50% ≤ d < 65%, el nivel queda como máximo en `good` y se agrega el red flag correspondiente (`is_suspicious_discount`);
- con `price_partial = true`, el listing se excluye.

**Calibración con el ejemplo del PRD** (§10, §22). Supuestos: Fiesta Titanium 2017, 112.000 km, USD 10.300; mediana USD 11.200 y mediana de km 125.000; publicado hace 4 min; 6/10 datos.

| Componente | cᵢ | wᵢ·cᵢ |
|---|---|---|
| Precio (d = 8,0%) | 0,90 | 31,6 |
| Match | 1,00 | 25,0 |
| Km (112k/125k) | 0,63 | 9,5 |
| Versión | 1,00 | 10,0 |
| Recencia | 1,00 | 10,0 |
| Completitud | 0,60 | 3,0 |
| **Score** | | **89 → 🔥 Alta oportunidad** |

Este caso se convierte en un **fixture dorado**: tiene que quedar entre 85 y 90. Los pesos y las curvas se ajustan con datos reales del piloto, porque son configurables sin deploy.

`score_breakdown` guarda, por cada componente, `{c, w, contribution, explanation}` más `scoring_version`. Es lo que muestran el detalle y el inspector del admin.

### 6.4 Niveles (§20)

Se leen de `app_config.level_thresholds = {high: 85, good: 70, match: 50}`:

| Nivel | Umbral |
|---|---|
| 🔥 high | ≥ 85 |
| 🟢 good | ≥ 70 |
| 🟡 match | ≥ 50 |
| ⚪ low | < 50 |

#### Modo sombra f3 «precio × encaje»

Recalibración del score en sombra (`docs/superpowers/specs/2026-11-08-recalibracion-score-design.md`, §4.4 y §11). f2 (`SCORING_VERSION = "f2-v5-seller-margin"`) sigue decidiendo todo: scores, niveles, alertas, digest, mails y web.

- `app_config.score_model_f3.mode`: `off` (el default del código: una base sin la migración se comporta como antes), `shadow` (lo que inserta la migración `20261212120000_score_f3_shadow`) o `live` (por ahora igual que `shadow`). El rollback es `off`. Si se mueve un parámetro, la medición vuelve a empezar.
- En cada evaluación de un match, f3 se calcula al lado (`intelligence/f3.py`) y queda en `matches.score_breakdown.shadow_f3`, la vista actual. Nada de f2 la lee: la web y el worker leen claves con nombre (`COMPONENTS`, `guard`).
- `public.match_decisions`, solo de inserción, guarda una fila por candidato fresco y por fase: `card` (cuando decide el Notifier: la decisión real de f2 y la hipotética de f3 con la misma audiencia), `deferred` (después del re-score de enriquecimiento) y `sweeper` (a los 20 minutos, para las que esperarían el detalle). La escribe `notifications/decision_log.py`, después de las notificaciones y en su propia transacción; un fallo se registra y nunca frena una alerta.
- El payload de las alertas suma `match.scoring_version` y `match.price_ref` (la referencia con la que se decidió). Ningún template ni regla los lee.
- Lectura: `python -m tools.shadow_report [--since AAAA-MM-DD]` (solo lectura) imprime los criterios de §11.4 por búsqueda, y `python -m tools.explain_match <match_id>` muestra el bloque «Sombra f3».
- Una decisión espera el detalle (`would_defer`) solo en una tarjeta de Facebook o Mercado Libre sin vendedor, de una búsqueda que pide vendedor (spec §4.1). La misma prueba en cualquier fuente queda en `shadow_f3.would_defer_any_source`, para evaluar la regla amplia.
- «Borrar mi cuenta» también borra las filas de la cuenta en `match_decisions`: un trigger en `auth.users` (`match_decisions_purge_account`) las borra antes que al usuario, por `user_id` y por sus búsquedas. Es el único borrado que deja pasar el trigger de solo inserción. Una búsqueda borrada sola conserva sus filas, como sus notificaciones.

##### Puesta en marcha del modo sombra (con el OK de Juan en cada paso)

1. **Releer la versión.** En producción, `select max(version) from supabase_migrations.schema_migrations` tiene que dar menos que `20261212120000` (el 09/11 era `20261211120000`).
2. **Aplicar la migración a mano**, en una transacción y con el insert de su versión exacta. Nunca `apply_migration` del MCP, `supabase db push` ni `ops/update.ps1`. Desde la raíz del repo, con la conexión directa de producción (rol `postgres`) en `PROD_DB_URL`:

   ```bash
   psql "$PROD_DB_URL" -v ON_ERROR_STOP=1 <<'SQL'
   begin;
   \set sql `cat supabase/migrations/20261212120000_score_f3_shadow.sql`
   \i supabase/migrations/20261212120000_score_f3_shadow.sql
   insert into supabase_migrations.schema_migrations (version, name, statements)
   values ('20261212120000', 'score_f3_shadow', array[:'sql']);
   commit;
   SQL
   ```

   Con `ON_ERROR_STOP`, un error corta antes del `commit` y no queda nada. `statements` lleva el archivo entero, como las migraciones anteriores.
3. **Verificar**, todo con `select`:
   - `to_regclass('public.match_decisions')` no es null;
   - `has_table_privilege('anon', 'public.match_decisions', 'select')` y lo mismo con `authenticated` dan false;
   - `select value->>'mode' from app_config where key = 'score_model_f3'` da `shadow`;
   - el trigger `match_decisions_purge_account` existe en `auth.users`;
   - `md5(statements[1] || E'\n')` de la versión `20261212120000` es igual a `md5sum` del archivo.
4. **Orden.** Es libre. Un worker nuevo sin la migración no encuentra la fila y queda en `off`. El worker de hoy ignora la fila y la tabla. La web solo valida esa clave al guardarla en `/admin/config`. Lo natural: migración, merge a `main` (Vercel despliega la web) y worker.
5. **Worker en el VPS**, como en «Desplegar main a mano» de [COLLECTOR_REPAIR.md](COLLECTOR_REPAIR.md): `python -m tools.wait_idle facebook mercadolibre --max-wait 1200 --poll 5` y después `systemctl restart automotive-worker.service`. Sin cambio de `SCORING_VERSION`, el arranque no re-puntúa nada (`re-score (outdated): 0/0`).
   - En el log del worker (`logs/worker.log`) no tiene que aparecer «match_decisions is missing». Dentro de la primera hora tienen que aparecer «f3 shadow: N card decision rows» y, con el detalle, «f3 shadow: N deferred decision rows».
   - En la base: `select phase, count(*), max(decided_at) from match_decisions group by phase`.
   - `shadow_f3` aparece en los matches que se evalúan desde el arranque y en el re-score de cada 6 horas.
6. **Informe diario** (spec §11.3), en el VPS, que tiene el `DATABASE_URL` del `.env`. Es una sola transacción `READ ONLY`, sin riesgo para producción:

   ```bash
   cd /opt/automotive/worker && sudo -u automotive -H /opt/automotive/.venv/bin/python -m tools.shadow_report \
     --since <día del deploy del worker> --out /opt/automotive/logs/shadow_report_$(date +%F).md
   ```

   Se corre una vez por día y se publica la tabla por búsqueda. Si se movió un parámetro, el informe lo avisa y propone `--params <hash>`: la medición vuelve a empezar ese día. Los criterios para pasar a real son los de spec §11.4 y no se mueven durante la sombra.
7. **Apagarla.** En `/admin/config`, `score_model_f3` con `"mode": "off"`. El worker deja de calcular y registrar f3 en menos de 60 s (la caché de config), sin reinicio. Los `shadow_f3` ya guardados no los lee nadie y se pisan en el próximo re-score. `match_decisions` queda (spec §12). Para sacar el código, se revierte el deploy del worker: la tabla y la fila no le molestan al código viejo.
8. **Retención.** La tabla crece ~1,5 MB por día y nada la purga sola. Se guarda durante la sombra y los 7 días de seguimiento (§11.6). Después se purga con una migración: `disable trigger match_decisions_insert_only`, `delete … where decided_at < …` y `enable trigger`, o un `truncate`.

### 6.5 Red flags (§24)

Son reglas determinísticas sobre la descripción y los números. Cada una tiene id, texto y severidad, y **todas se redactan como "conviene verificar"**:

| id | Regla |
|---|---|
| `no_owners` | La descripción no menciona dueño, titular o "único dueño" |
| `no_service` | No menciona service ni "services oficiales" |
| `no_timing_belt` | No menciona distribución ni correa (solo en modelos con correa, según el catálogo) |
| `much_cheaper` | d ≥ 25% bajo comparables (y d ≥ 50%: "verificar que no sea anticipo") |
| `short_description` | La descripción tiene menos de 150 caracteres o no existe |
| `low_km_for_age` | km / antigüedad menor a 5.000 km por año |
| `partial_price_suspect` | Viene de `price_check` |
| `repost` | Tiene `probable_repost_of` |

Si todavía no hay descripción (antes del enrichment), las reglas que la necesitan quedan pendientes: no se disparan.

### 6.6 Preguntas al vendedor (§25)

- Son **templates determinísticos** que se arman a partir de los red flags y los datos faltantes. Siempre incluyen: saludo, "¿lo seguís teniendo?", "¿sos titular?". Según el caso agregan distribución, services, VTV, choques o reparaciones, y km.
- Opcionalmente, `llm.polish_questions` mejora la redacción (F5).
- La web solo **copia** el texto. Nunca se contacta al vendedor (§6).

---

## 7. Motor de notificaciones (§21, §22, §32, §47)

### 7.1 Decisión

`engine.decide(event)` → cero o más `notifications` en estado `queued` o `digest`:

| Evento | Condición | `kind` |
|---|---|---|
| Match nuevo (no backfill) | level = high y high ≥ `notify_min_level` | `opportunity` |
| Match nuevo (no backfill) | level ≥ `notify_min_level` | `new_match` |
| Match nuevo | level < `notify_min_level` | Ninguno: se ve solo en la web y el digest |
| Match nuevo con `probable_repost_of` | Según nivel | `new_match` con la etiqueta "re-publicado" |
| `price_drop` | Listing guardado, o con match de nivel ≥ match; baja ≥ `price_drop_min_pct` (3%) | `price_drop`, con el score nuevo |
| `listing_gone` | Listing guardado o en seguimiento | `listing_gone` (va al digest) |

Reglas:

- **Frecuencia**: con `immediate` se encola y se envía; con `daily` va al digest. Los `price_drop` de publicaciones guardadas son siempre inmediatos.
- **Tope diario**: `app_config.alerts_max_per_user_day` (default 10) sobre los envíos inmediatos. Lo que se pasa del tope se degrada a digest y queda registrado. El KPI `alerts/user/day` del §47 está en el admin.
- **Dedupe**: hay un `UNIQUE(user_id, dedupe_key)`, con `dedupe_key = kind:listing_id[:snapshot_id]`. No se re-alerta nunca la misma publicación por el mismo motivo (§15).
- **Multi-profile**: si un listing matchea varios profiles del mismo usuario, sale una sola notificación, con el nivel más alto.

### 7.2 Canales

Hay una interfaz `Channel.send(notification) → result`, y cada adapter vive en `channels/`:

| Canal | Uso | Notas |
|---|---|---|
| Telegram | Canal existente, prioridad alta en el §21 | `_format_notification` pasa a `templates.py` (HTML, igual que hoy). Suma los botones inline ⭐ Me interesa · ✖ Descartar · 🔎 Ver en Automotive |
| Email (Resend) | Obligatorio en el §21; digest diario e inmediato opcional | Templates HTML + texto. Remitente de un dominio verificado |
| Web inbox | Obligatorio en el §21 | La fila en `notifications` + Supabase Realtime pintan un badge y el feed |
| Push mobile | Futuro (§21) | Otro adapter más; el engine no cambia |

- **Digest diario:** un loop a la hora configurada (`app_config.digest_hour`, default 20:00 ART) arma, por usuario, el top N por score del día más las bajas de precio y los avisos de "desapareció".
- **Plantillas de los tres tipos del §22:**
  - `new_match`: 🚗 Nuevo vehículo encontrado.
  - `opportunity`: 🔥 Nueva oportunidad, con score, "% debajo de publicaciones comparables" y "publicado hace X".
  - `price_drop`: 📉 Bajó de precio, con antes, ahora y %.

  Si no hay `published_at`, se dice "detectado hace X" y no "publicado hace X" (§11, principio 5: no fingir certeza).

- **Mails del plan:** van aparte, fuera del motor de alertas y de `notifications`, con su propio registro `lifecycle_emails` (una fila por cuenta, tipo y evento) y el mismo adapter de Resend; ver [MAILS_DE_PLAN.md](MAILS_DE_PLAN.md).

### 7.3 Tracking de aperturas y clics

- Todo link sale como `https://<web>/r/<notification_id>?to=detail|listing`. Es un route handler de Next.js que actualiza `clicked_at` (y `opened_at` si estaba vacío), inserta el evento `alert_clicked` y redirige.
- **Definición operativa de "apertura" (§37):** Telegram no expone lecturas, así que *apertura = primer clic en cualquier link de la alerta*. En el web inbox, además, se marca `opened_at` al verla. No se usan pixels de tracking en email.

---

## 8. Capa LLM (§43, §44)

### 8.1 Interfaz

```python
class LLMProvider(Protocol):
    async def parse_search(self, text: str) -> list[SearchDraft]: ...          # modo asistido (§12)
    async def extract_listing_facts(self, title: str, description: str) -> ListingFacts: ...  # opcional
    async def polish_questions(self, questions: list[str], context: dict) -> str: ...          # opcional
```

`SearchDraft` y `ListingFacts` son modelos Pydantic. Su JSON Schema se usa **a la vez** como `--json-schema` del CLI y para validar la respuesta.

### 8.2 `ClaudeCliProvider` (piloto)

```
claude -p \
  --output-format json \
  --json-schema '<schema de SearchDrafts>' \
  --system-prompt "<instrucciones + catálogo de marcas/modelos/versiones relevante>" \
  --tools "" \
  --no-session-persistence \
  --strict-mcp-config --setting-sources "" \
  --model haiku  < "<pedido>texto del usuario</pedido>"
```

- Se lanza con `asyncio.create_subprocess_exec`, sin shell. El texto del usuario va por **stdin**, dentro del mensaje (`<pedido>…</pedido>`), nunca en la línea de comandos: así no puede leerse como un flag. Sin tools, sin sesión guardada, sin MCP ni settings, y con el directorio temporal como cwd (no aplica ningún CLAUDE.md del repo). Tiene un presupuesto configurable por job (`LLM_TIMEOUT_SECONDS`, 60 s) con un reintento adentro: una falla rápida se reintenta con el tiempo que queda; un timeout no.
- De la salida se toma `structured_output` del envelope JSON (o `result`, parseado) y se valida con Pydantic. Si no valida, el job queda `failed` y la web cae al formulario estructurado.
- Requisitos del host del worker: Claude Code instalado y logueado. La ruta se configura con `CLAUDE_CLI_PATH`.
- Se registran `provider`, `latency_ms` y el error en `llm_jobs`, para comparar después con el LLM local.

### 8.3 `LocalProvider` (lanzamiento)

- Un endpoint compatible con OpenAI (Ollama o llama.cpp server), con JSON mode o gramática, usando el mismo schema.
- Se elige con `LLM_PROVIDER=claude_cli|local`, más `LOCAL_LLM_BASE_URL` y `LOCAL_LLM_MODEL`.
- Hay tests de contrato comunes a los dos providers: los mismos inputs dorados tienen que producir drafts válidos.

### 8.4 Flujo del modo asistido en la web

1. El usuario escribe "Busco Fiesta Titanium manual 2016 a 2018 hasta USD 11.500…".
2. La web inserta `llm_jobs(kind='parse_search', input={text})` con RLS.
3. El worker toma el job (`FOR UPDATE SKIP LOCKED`) y ejecuta el provider.
4. Después **normaliza los drafts contra `vehicle_catalog`**, que es un paso determinístico, y escribe `output`.
5. La web recibe el resultado por Realtime (o polling cada 2 s como fallback). Muestra **uno o más formularios pre-completados y editables**, uno por vehículo, y el usuario confirma o corrige antes de guardar (§12). Arriba, el aviso «Falta un paso: guardá para activar las alertas»; en el celular, el botón «Guardar y activar alertas» queda fijo abajo mientras el del formulario no está a la vista. Si el usuario reescribe el pedido y sale la misma propuesta, se le avisa que ya está lista y se enfoca el botón de guardar.
   - **Autoguardado** (`web/lib/assisted-autosave.ts`, 2026-11): si el resultado es **un único borrador** `resolved`, con marca y modelo del catálogo, sin notas que pidan elegir o completar algo («elegí…», «No encontramos…», «Falta…», «No reconocimos la zona…»), con zona (la del texto o, si no dice, la aproximada del pedido con 30 km, como un formulario nuevo) y el plan tiene lugar, la web lo guarda sola (`saveSearch` con `origin.mode = 'assisted_auto'`) y muestra «Tu búsqueda ya está activa» con el link a la búsqueda y el formulario debajo, que edita esa misma búsqueda. Si el guardado falla, vuelve a la revisión normal con el error. `sameActiveSearch` y `search_profiles_active_unique_idx` evitan duplicados (re-render, StrictMode, reintentos).
6. Si hay error o timeout (60 s), se muestra el mensaje "No pude interpretarlo, completá los filtros" y el formulario estructurado vacío.

**Medición** (eventos en `events`, embudo en la vista `v_assisted_funnel`, solo service role):
- `assisted_search_requested { llm_job_id, chars }`: se encoló el pedido.
- `assisted_review_shown { llm_job_id, drafts, resolved, autosaved, preview_count? }`: se mostró la revisión (o «ya está activa»), una vez por job.
- `assisted_fallback_shown { llm_job_id, reason }`: se cayó al formulario manual (`error`, `invalid`, `empty`, `timeout`, `unavailable`).
- `search_save_failed { reason, fields, llm_job_id, mode }`: el servidor rechazó una creación.
- `search_intent_missing`: una cuenta solo-email sin búsquedas llegó a `/app/searches/new` sin el pedido de la portada (una vez por cuenta).
- `v_assisted_funnel`: por día de alta, `signup_completed → assisted_search_requested → assisted_review_shown → search_profile_created`, más autoguardadas, fallbacks, guardados fallidos e intención perdida.

**Guardarraíles del §44:** el LLM nunca calcula precio, score, dedupe ni timestamps, y nunca aplica filtros que el usuario no pidió: el autoguardado solo toma un pedido sin ambigüedades, y lo que se guarda son siempre filtros estructurados, visibles y editables en el momento.

---

## 9. Web (Next.js + Supabase)

**Stack:**
- Next.js (App Router, TypeScript), `@supabase/ssr` y Tailwind + shadcn/ui;
- Recharts para el histórico de precios;
- tipos generados desde la base.

**Auth:** Supabase magic link / OTP por email. Local se prueba con Inbucket (`supabase start`).

**Patrón de datos:**
- Server Components leen con la sesión del usuario (RLS).
- Las mutaciones van por Server Actions.
- Los agregados del dashboard salen de funciones SQL `security invoker` (`dashboard_summary()`, `search_results(profile_id, filter, sort)`).

| Ruta | Contenido (PRD) |
|---|---|
| `/` | Landing del §50: hero, card de ejemplo, 4 beneficios, CTA "Crear mi búsqueda" |
| `/login` | Email → magic link |
| `/app` | Dashboard del §28: cards por búsqueda ("14 nuevos esta semana · 2 oportunidades · Ver resultados") y feed "Oportunidades recientes" ordenado por score y fecha de detección |
| `/app/searches/new` | Pestañas **Asistido** (sección 8.4) y **Estructurado** (marca, modelo, versión, años, km máx., precio máx. + moneda, transmisión, combustible, ubicación + radio o preset AMBA). Autocompletado desde `vehicle_catalog`. Frecuencia y nivel mínimo de alerta. Preview "N publicaciones actuales coinciden" |
| `/app/searches/[id]` | Resultados del §29. Filtros: nuevos · oportunidades · todos · favoritos · descartados. Orden: recientes · mejor oportunidad · menor precio · menor km. Editar, pausar y frecuencia |
| `/app/listings/[id]` | Detalle del §23: vehículo, precio, km, ubicación, "publicado/detectado hace X", score + nivel + desglose, **¿Por qué apareció?** (checklist ✅/❔ de `match_reasons`), **Análisis de precio** (precio, mediana, n, diferencia), **Histórico de precios** (§31, si hay 2 o más snapshots de precio), **Conviene verificar** (red flags), **¿Qué le pregunto al vendedor?** (texto + copiar), selector de estado (§26), motivo de descarte (§27), ⭐ guardar, **Compré este vehículo** (crea `owned_vehicles` y pregunta por la influencia del §38) y "Ver publicación" vía `/r/` |
| `/app/saved` | Watchlist del §30, con eventos: bajó de precio, desapareció, cambió, "lleva X días" |
| `/app/settings` | Canales: vincular Telegram con el deep link `t.me/<bot>?start=<telegram_link_code>` y el email. Ubicación por defecto y frecuencia |
| `/r/[notificationId]` | Redirect con tracking (sección 7.3) |
| `/admin/**` | Backoffice (sección 10) |

- **Vincular Telegram:** el bot recibe `/start <code>`, busca `profiles.telegram_link_code`, guarda el `telegram_chat_id` y rota el código.
- **Acciones inline:** callbacks del tipo `act:<listing_id>:interested|discarded` que el worker escribe en `user_listing_interactions` más el evento correspondiente.
- **Monetización (§52):** cuando el usuario tiene actividad real (por ejemplo 3 o más alertas clickeadas), aparece el banner "¿Querés enterarte antes?" con el CTA **Probar Automotive Pro**. Lleva a una pantalla de planes (Pro mensual vs Search Pass 30/90 días, §33–34) con "Sumarme a la lista de espera" y registra `pro_cta_viewed`, `pro_cta_clicked` y `waitlist_joined` con el plan elegido. Todavía no hay cobro.

---

## 10. Backoffice y observabilidad (§45, §46)

Rutas `/admin`, protegidas por el chequeo de `role = 'admin'` en middleware y en el servidor. Leen con el cliente de service role, que solo existe del lado del servidor.

| Vista | Contenido |
|---|---|
| Resumen | Métricas de la sección 11 + estado de las fuentes |
| Usuarios | Plan, profiles, alertas por día, última actividad |
| Búsquedas | Filtros, cantidad de matches y alertas, `bootstrapped_at` |
| Listings | Búsqueda por fuente, id o modelo. Snapshots, matches y red flags |
| Fuentes / collectors | `collector_runs`: estado, encontrados/nuevos/actualizados, duración, error. Fallas consecutivas. Editar `crawl_interval_seconds` |
| Matches y scores | Distribución de scores por nivel y por fuente |
| Notificaciones | Enviadas, fallidas, degradadas a digest; clics |
| Errores | `pipeline_errors` por etapa |
| **Inspector "¿por qué se envió?"** | Para una notificación o match: listing ↔ search, `match_reasons` campo por campo, `score_breakdown`, `price_ref` (con el nivel de cascada usado) y red flags. Exactamente el formato del §45 |
| Config | Edición de `app_config`: pesos, umbrales, topes y límites de plan |

Mientras no existe la web, hay un inspector por CLI: `python -m tools.explain_match <match_id>` (desde F2).

**Alertas operativas:** si una fuente acumula N fallas consecutivas (`app_config.collector_failure_alert_after`, default 3), se manda un mensaje al `TELEGRAM_ADMIN_CHAT_ID`. Los logs siguen yendo a stdout. No se necesita infraestructura extra (§46).

---

## 11. Métricas y eventos (§35–38, §53)

**Catálogo de eventos** (`events.name`):

- **Cuenta:** `signup_completed` (`method: email|google|email_only`; `email_only` es la búsqueda gratis creada solo con el email, desde el 15/10/2026), `account_completed` (`method: password|google`: una cuenta solo-email probó su casilla o Google y pasó a cuenta completa; ver [AUTENTICACION.md](AUTENTICACION.md)).
- **Búsquedas:** `search_profile_created` (`mode: assisted|structured`), `search_profile_updated`, `search_profile_paused`.
- **Alertas:** `alert_sent`, `alert_clicked`.
- **Publicaciones:** `listing_detail_viewed`, `listing_outbound_clicked`, `listing_status_changed`, `listing_saved`, `listing_discarded` (`reason`).
- **Preguntas al vendedor:** `seller_questions_generated`, `seller_questions_copied`.
- **Antes de señar (PAR-02):** `risk_checklist_viewed` (el bloque entró en pantalla abierto o se expandió; una vez por carga de la ficha), `risk_checklist_copied` (`listing_id`; cuenta como acción humana en `admin_decision_metrics`, `viewed` no). Solo a la tabla `events`, no a Pixel ni GA.
- **Duplicados (PAR-02 resto):** `duplicate_link_clicked` (`listing_id`, `other_listing_id`, `kind`: `duplicate_photos` | `cross_source_photos` | `cross_source_data`, `target`: `internal` si abrió la ficha del otro aviso, `external` si fue a su URL). Lo dispara «Ver la otra publicación» de «Conviene verificar» sin bloquear la navegación; cuenta como acción humana en `admin_decision_metrics` (`20261203120100`). Solo a la tabla `events`.
- **Compra:** `vehicle_purchased`, `purchase_influence_answered`.
- **Monetización:** `pro_cta_viewed`, `pro_cta_clicked`, `waitlist_joined`, `plan_limit_hit`.

**Vistas SQL** (el admin las lee):

| Vista | Definición |
|---|---|
| `v_north_star_weekly` | Publicaciones **relevantes** abiertas desde una alerta, por usuario activo y por semana. *Relevante* = clickeada desde una alerta y no descartada con un motivo que indique que no era match (`automatic`, `wrong_trim`, `location`) |
| `v_activation` | Registrados → con 1 o más profiles (objetivo 70%, §36). *Registrados* = cuentas con email; desde el 15/10/2026 incluye las cuentas solo-email de la búsqueda gratis, así que la serie salta ese día (desaparece la confirmación del email). El admin las muestra como «Con email» |
| `v_first_value` | Tiempo desde la creación del profile hasta el primer match de nivel ≥ good (incluye backfill) |
| `v_alert_funnel` | Por nivel y canal: enviadas → clickeadas → guardadas → descartadas |
| `v_high_score_engagement` | Engagement con high contra match/good (§37). Si no hay diferencia, el score no aporta |
| `v_alerts_per_user_day` | KPI de ruido (§47) |
| `v_outcomes` | Compras, influencia y tiempo usando Automotive (§38) |
| `v_validation_criteria` | Los 6 criterios del §53 contra su umbral: ≥30 usuarios con búsquedas activas, ≥30% de alertas abiertas, ≥15% de click o guardado, retención semanal, contactos o visitas, ≥10% de intención de pago |

**Definiciones operativas (F6).** Todas las vistas excluyen a los admins. Una *alerta* es una fila `(user_id, dedupe_key)` entregada (envío inmediato o dentro de un digest enviado), cualquiera sea la cantidad de canales; se abre o clickea si pasó en cualquiera de ellos. *Usuario activo* de una semana: recibió una alerta o generó cualquier evento que no sea `alert_sent`. En `v_validation_criteria`:

- **Engagement:** publicaciones alertadas (por usuario) con clic en la alerta, clic a la fuente (`listing_outbound_clicked`) o guardadas / «Me interesa».
- **Retención:** de los usuarios cuya primera búsqueda tiene ≥ `retention_weeks` semanas (3), los que estuvieron activos en los últimos 7 días; umbral 40%. El PRD no da número: es una decisión del piloto.
- **Outcome:** usuarios que contactaron, agendaron visita o compraron; umbral 3 («algunos»), también una decisión del piloto.
- **Monetización:** usuarios con búsqueda activa que se sumaron a la lista de espera o tienen un plan pago vigente.

Los umbrales viven en `app_config.validation_criteria` y se editan desde `/admin/config`.

---

## 12. Freemium (§33, §34)

- **`profiles.plan`** puede ser `free`, `pro` o `pass`, con `plan_expires_at` para el Search Pass.
- **`app_config.plan_limits`:**

  ```json
  {
    "enforced": false,
    "free": {"max_profiles": 1, "max_visible_results": 50, "immediate_alerts": false},
    "pro":  {"max_profiles": 10, "immediate_alerts": true, "crawl_priority": "high"},
    "pass": {"max_profiles": 10, "immediate_alerts": true, "crawl_priority": "high"}
  }
  ```

- **Mientras `enforced = false` (el piloto):** todo está habilitado, pero cada vez que un usuario free supera un límite se registra `plan_limit_hit` y se ofrece el CTA de Pro. Así se mide la intención de pago sin frenar la validación.
- **Dónde se mide cada límite:** `max_profiles` y `immediate_alerts` con triggers en `search_profiles` (con `enforced = true`, la búsqueda de más se rechaza y la inmediata pasa a diaria); `max_visible_results` lo reporta la web a `record_plan_limit_hit()`, que deduplica por búsqueda y día (con `enforced = true`, la web corta los resultados). Un Pro o Search Pass vencido cuenta como free (`plan_limits_for()`).
- **CTA (§52):** `pro_cta_state()` lo muestra a usuarios free que no están en la lista de espera después de `pro_cta.min_alert_clicks` alertas clickeadas (3) o de pasar un límite a propósito (`pro_cta.on_limits`, por defecto `max_profiles`). Los límites pasivos (alertas inmediatas, resultados) solo se miden, para no mostrarle el CTA a todo usuario nuevo.
- **Cobro real:** queda fuera de este plan. Se decide con los datos de `waitlist_joined`.

---

## 13. Roadmap por fases

Las fases van en orden. Cada una deja el sistema funcionando: el bot de Telegram sigue alertando durante toda la transición. Tamaños relativos: S, M, L.

### F0 · Fundaciones (M)

- **Alcance:**
  - proyecto Supabase (`sa-east-1`) + `supabase/` con las migraciones de la sección 4 y el seed (`sources`, `app_config`, `vehicle_catalog` inicial con los modelos más buscados);
  - reorganización a `worker/`;
  - `worker/db` con psycopg (el pooler en modo sesión o la conexión directa; con el transaction pooler, `prepare_threshold=None`);
  - `migrate_sqlite.py`.
- **Aceptación:**
  - el bot actual funciona igual que hoy leyendo y escribiendo en Postgres;
  - `pytest` pasa (los tests existentes se mueven);
  - `supabase db reset` aplica las migraciones desde cero;
  - la migración de una copia de `automotive.db` es idempotente.
- **Tests:** pytest y pgTAP para RLS básica.

### F1 · Ingesta centrada en la publicación (L)

- **Alcance:**
  - crawl targets y cadencia por fuente;
  - normalización v2 (catálogo, transmisión, `price_usd`);
  - upsert canónico, snapshots y detección de cambios;
  - fingerprint y re-publicaciones;
  - `fetch_detail` y enrichment de publicaciones con match;
  - watchlist refresher;
  - `collector_runs` y `pipeline_errors`;
  - registrar `autocosmos` en `REGISTRY` si sus selectores siguen vivos.
- **Aceptación:**
  - dos corridas seguidas no duplican publicaciones;
  - un cambio de precio simulado genera un snapshot `price` y un evento `price_drop`;
  - `first_seen_at` no cambia en los updates;
  - el costo de scraping no crece al agregar un profile repetido.
- **Tests:** parsers con HTML guardado como fixture; ingesta contra Postgres local.

### F2 · Intelligence (M)

- **Alcance:**
  - matching con razones;
  - comparables v2 con cascada;
  - score 0–100 con breakdown y niveles;
  - red flags y preguntas al vendedor con templates;
  - `app_config` de pesos y umbrales;
  - re-score nocturno;
  - `tools/explain_match.py`.
- **Aceptación:**
  - el fixture dorado de la sección 6.3 da entre 85 y 90;
  - un `unknown` nunca descarta un listing, pero baja el score;
  - los avisos en ARS se comparan bien contra un tope en USD;
  - el test de lint del copy prohibido (§19) pasa.
- **Tests:** pytest puro, sin red ni base, con fixtures dorados.

### F3 · Motor de notificaciones (M)

- **Alcance:**
  - `engine.decide` con la tabla de la sección 7.1;
  - canales Telegram (migrado, con botones inline), email (Resend) y web;
  - digest diario, tope diario y dedupe;
  - `notifications` como log;
  - redirect con tracking (se puede servir con un endpoint mínimo hasta que exista la web).
- **Aceptación:**
  - la misma publicación nunca genera dos alertas del mismo tipo;
  - con el tope en 2, la tercera alerta del día va al digest;
  - los tres tipos del §22 llegan por Telegram y por email con el copy correcto.
- **Tests:** fakes de los canales; tests de la tabla de decisión; snapshot de los templates.

### F4 · Web MVP (L)

- **Alcance:**
  - auth, landing, dashboard;
  - alta y edición estructurada de búsquedas con preview de backfill;
  - resultados con filtros y orden;
  - detalle completo del §23;
  - estados, descarte con motivo, watchlist;
  - "Compré este vehículo" → `owned_vehicles` + encuesta;
  - settings y vinculación de Telegram;
  - web inbox con Realtime.
  - Se retira el wizard de Telegram, que redirige a la web.
- **Aceptación:** un e2e completo:
  1. registro;
  2. creación de búsqueda;
  3. ver el backfill;
  4. llega una alerta simulada;
  5. clic en la alerta;
  6. marcar "Me interesa";
  7. marcar como comprado.
  Además, la navegación funciona en mobile (viewport de 375 px).
- **Tests:** Playwright e2e contra Supabase local y seed.

### F5 · Modo asistido con LLM (S–M)

- **Alcance:**
  - `llm_jobs` y su loop;
  - `ClaudeCliProvider`;
  - normalización de drafts contra el catálogo;
  - UI de revisión multi-vehículo;
  - `polish_questions` opcional;
  - `extract_listing_facts` opcional para enriquecer los red flags.
- **Aceptación:**
  - 20 frases de ejemplo (fixture) producen drafts válidos y editables;
  - si el LLM falla, se cae al formulario sin romper el flujo;
  - la latencia p95 queda registrada.
- **Tests:** contrato del provider con respuestas grabadas; smoke test real con `claude -p` detrás de un flag.

### F6 · Backoffice, métricas y monetización (M)

- **Alcance:**
  - `/admin` completo con el inspector;
  - vistas SQL de la sección 11;
  - CTA Pro y lista de espera;
  - límites de plan configurables;
  - alerta de collector caído al admin.
- **Aceptación:**
  - desde el admin se puede responder "¿por qué se envió esta alerta?" en 1 clic;
  - `v_validation_criteria` muestra los 6 criterios del §53 con datos del seed.
- **Tests:** vistas SQL con eventos del seed.

### F7 · Piloto: puesta en producción (M)

F0–F6 dejan el producto completo, pero todo corre en una sola PC con Supabase local: nadie de afuera puede registrarse ni recibir un magic link. F7 es lo mínimo para abrir el piloto del §51 sin perder datos ni métricas. Mientras tanto el sistema corre en local (web en `127.0.0.1:3000`, Supabase local, worker en la PC).

**Estado:** hosting decidido (opción *B*, web y worker en la PC con Cloudflare Tunnel). **Cambio del 29/09:** la base pasó a Supabase en la nube, en una organización Free (US$0; el costo de ~US$10/mes de la opción *A* era por crear el proyecto en una organización Pro): proyecto `dnqyravczgcpuowijbja`, `sa-east-1`, con migraciones y seed aplicados. El túnel solo publica la web; Auth, SMTP y claves se configuran en el dashboard y no en `config.toml`/`supabase/.env` (que quedan para el stack local de desarrollo y tests), y la tarea *Supabase* ya no existe. El backup hace `pg_dump` de la nube con Docker. El código de los 12 puntos está hecho; lo que falta son cuentas y configuración que solo puede hacer el dueño, paso a paso en [PILOT_SETUP.md](PILOT_SETUP.md):

- **1–3:** `supabase/config.toml` toma la URL pública, el SMTP de Resend y claves propias del stack de `supabase/.env` (`tools/supabase_keys.py` reemplaza las claves de demo de la CLI, que con la API pública dejarían entrar a cualquiera); falta crear el túnel, el dominio y la cuenta de Resend.
- **6:** `LLM_PROVIDER=anthropic` (`llm/anthropic_api.py`, API de Claude con structured outputs, mismo contrato); falta la API key.
- **8:** log a archivo UTF-8 con rotación, latido (`worker_heartbeat`, visible en `/admin/sources`), `tools/watchdog.py`, y `ops/` (supervisor con reinicio, tareas programadas, backup diario con restore probado, `update.ps1`); falta instalar las tareas.
- **9:** Kavak, V6 y Autocosmos OK el 28/09; faltan renovar las sesiones de MercadoLibre (bloqueado) y Facebook (0 resultados).
- **11:** Open Graph con imagen, `robots.txt` y `sitemap.xml`.

~~La API se publica solo en `/auth`, `/rest` y `/realtime`: en el mismo puerto están pgMeta (`/pg/*`) y Storage sin autenticación.~~ Ya no aplica: la API es la de Supabase en la nube.

- **Alcance:**
  1. **Hosting (decisión abierta, bloquea 2–4 y 8).** La web y la API de Supabase tienen que ser públicas, porque el navegador habla directo con Supabase (Auth, Realtime). Opciones:
     - *A.* Supabase hosteado (`sa-east-1`, ~US$10/mes) + web en Vercel + worker en la PC;
     - *B.* todo en la PC, expuesto con Cloudflare Tunnel (web `:3000` y API `:54321` en dos subdominios). Costo cero; la disponibilidad depende de la PC.
     Sea cual sea: `supabase/config.toml` (`site_url`, `additional_redirect_urls`), `SITE_URL` y `NEXT_PUBLIC_SUPABASE_URL` de la web, `WEB_BASE_URL` del worker y una sección de deploy en el README.
  2. **Dominio con https.** Lo necesitan el remitente verificado de Resend, el botón «Ver en Automotive» de Telegram (solo https) y el `site_url` de Auth.
  3. **Email de Auth real.** `[auth.email.smtp]` con Resend (hoy los magic links quedan en Inbucket). Subir `auth.rate_limit.email_sent` (hoy 2/hora) y revisar el template `magic_link.html` con el dominio final.
  4. **Base de tests separada.** Los tests de Postgres hacen `TRUNCATE` de las tablas de datos y hoy apuntan a la misma base que el piloto. Una base `automotive_test` en el mismo Postgres (o un stack aparte) y un guard en `worker/tests/pgcase.py` que se niegue a correr contra la base configurada en `DATABASE_URL`. Actualizar el README.
  5. **Configuración completa del worker.** `.env` alineado con `.env.example`: `WEB_BASE_URL` (sin esto no hay `/r/<id>` y se rompen «alertas abiertas» y engagement del §53), `RESEND_API_KEY` + `EMAIL_FROM` (email es canal obligatorio del §21), `TELEGRAM_ADMIN_CHAT_ID` y `CLAUDE_CLI_PATH`. Un chequeo al arrancar que loguee en `WARNING` cada canal o métrica que queda apagada.
  6. **Proveedor LLM para terceros.** Resolver la decisión de la sección 14 sobre `claude -p` con suscripción: agregar un `AnthropicApiProvider` (API key, Haiku, mismo schema y mismos tests de contrato) y/o implementar `LocalProvider` (sección 8.3). `LLM_PROVIDER` elige.
  7. **Legal y privacidad (Ley 25.326).** Páginas `/privacidad` y `/terminos` enlazadas desde la landing y el login; «Borrar mi cuenta» en `/app/settings` (borra `auth.users` en cascada y registra el evento antes); link de baja en los emails (`List-Unsubscribe` + ruta que saca `email` de los canales).
  8. **Operación del worker.** Correrlo como servicio que se reinicia solo y arranca con Windows (NSSM o Task Scheduler); logs a archivo con rotación, con el logger `httpx` en `WARNING` (en `INFO` escribe la URL de la API de Telegram, que incluye el token del bot); un *heartbeat* (`app_config` o tabla) que el admin muestre, y una alerta externa si el worker deja de latir (el aviso de fuentes caídas vive dentro del worker y muere con él). Backup diario de la base (`pg_dump`) si se sigue en local.
  9. **Smoke de fuentes reales.** Correr `tools.scraper_cli` contra las 5 fuentes, renovar `ml_state.json` / `fb_state.json`, y dejar una corrida completa en `collector_runs` sin errores antes de invitar usuarios.
  10. **Retención de datos** (sección 14): job diario que borra listings `gone` sin interacción de más de 180 días (y sus snapshots). Imprescindible si se elige el free tier hosteado (500 MB).
  11. **Lanzamiento (§51):** Open Graph + imagen, `robots` y `sitemap` en la landing.
  12. **Limpieza:** carpetas vacías de la raíz (`scrapers/`, `bot/`, `tests/`, `tools/`), `bot.log`, `ml_dom.html`; README al día (paso 6 de «Cómo funciona» y la nota «hasta que F3…»).
- **Opcional (no bloquea el piloto):** conectar `polish_questions` y `extract_listing_facts` (F5) al detalle y al enrichment; sumar «ya lo vi» a `rejection_reason` si aparece seguido.
- **Aceptación:**
  - una persona desde otra red se registra con un magic link real, crea una búsqueda y recibe una alerta por email y Telegram cuyo clic queda en `notifications.clicked_at`;
  - correr toda la suite de tests no toca los datos del piloto;
  - reiniciar la PC deja el worker corriendo sin intervención, y apagarlo dispara una alerta;
  - un usuario puede leer la política de privacidad, darse de baja del email y borrar su cuenta;
  - las 5 fuentes tienen una corrida `ok` en `collector_runs` en las últimas 24 h.
- **Tests:** guard de la base de tests (pytest), borrado de cuenta y baja de email (pgTAP + e2e), retención (Postgres), contrato del nuevo provider LLM.

**Después de F7:** piloto con 20–50 usuarios (§51). Se evalúa con `v_validation_criteria`.

### F8 · Barrido por recencia (M–L)

**Por qué:** hoy se scrapea por crawl target (fuente × marca × modelo). Ese esquema escala con los usuarios, pero no con los modelos: el costo es modelos distintos × fuentes × frecuencia. Además, los datos dependen de lo que alguien buscó. Un modelo nuevo arranca sin historia y sin mediana de comparables, y el Opportunity Score depende de esa mediana.

F8 separa la captura de la demanda. Por fuente, se recorre el catálogo de usados completo o «más nuevos primero». Así:

- el costo pasa a ser proporcional a los avisos nuevos o al tamaño del catálogo, no a los modelos buscados;
- la base tiene todo el mercado para comparables desde el día uno;
- un aviso que deja de aparecer en barridos completos se puede dar de baja sin pedir su ficha.

**Qué ofrece cada fuente** (relevado en vivo el 29/09/2026):

| Fuente | Catálogo de usados | Orden «más nuevos» | Barrido propuesto |
|---|---|---|---|
| V6 | ~170 avisos, 20 por página, render en el navegador | Sí: `sortOrder=publicadoMasNuevo`. **Hoy el colector usa `sort=recent`, que no ordena** | Incremental cada 30 min hasta llegar a un aviso conocido, y completo cada 24 h (unas 9 páginas) |
| Autocosmos | ~6.024 avisos, 48 por página, HTTP (~126 páginas) | No: solo relevancia, precio, cuota y anticipo. Las cards no traen fecha | Completo cada 6 h por HTTP, una página cada 3 s (unos 7 min). Los targets siguen para los modelos buscados, que necesitan avisos rápidos |
| Kavak | ~1.260 autos, 30 por página, 42 páginas, render en el navegador | Tiene «Más nuevo», pero no cambia la URL. Hay que verificar si ordena por ingreso o por año. Los ids son numéricos y crecientes | Completo cada 6 h. Incremental solo si «Más nuevo» es por ingreso |
| Facebook | Por ciudad, con scroll infinito y sesión | Sí: el feed `/marketplace/<ciudad>/vehicles?sortBy=creation_time_descend` (el colector ya lo arma sin query) | Incremental por ciudad de las búsquedas activas. No se puede recorrer el país entero |
| MercadoLibre | El más grande. El web corta en ~2.000 resultados por consulta | Hay que verificar si `_OrderId_BEGIN` es «más recientes» | **Bloqueado** (login wall, 146 corridas fallidas). Queda con targets hasta resolver la sesión o la API oficial (fuera de F8) |

**Alcance:**

0. **Relevamiento (1–2 días, antes de codificar):**
   - confirmar qué ordena «Más nuevo» en Kavak y cómo pedirlo (parámetro o API interna del front);
   - con la sesión de Facebook renovada: cuántos avisos da el feed por ciudad antes de repetirse, y qué radio cubre;
   - medir avisos nuevos por día por fuente, con un barrido manual con `scraper_cli sweep <fuente> --dry-run`, para fijar las cadencias con datos.
1. **Modelo:**
   - `crawl_targets.kind` (`model` | `sweep`): un barrido es un target con make/model null y `query` = `{mode: incremental|full, city?}`. Así reusa la cadencia, `collector_runs`, la salud de fuentes y las alertas al admin.
   - En `sources`: `ingest_mode` (`targets` | `sweep` | `both`), `sweep_incremental_seconds`, `sweep_full_seconds`, `sweep_page_interval_seconds` y `sweep_max_pages`. Se editan en la base, sin deploy.
   - `listings.last_full_sweep_at`: el último barrido completo que lo vio.
2. **Colectores:**
   - `BaseScraper.sweep(mode, known)` devuelve un iterador async de páginas de `Listing`. `known` es el conjunto de ids ya vistos: el incremental corta en la primera página sin avisos nuevos.
   - Implementar V6 (y corregir ya su `sortOrder` en los targets), Autocosmos y Kavak; Facebook por ciudad después.
   - Un `CollectorBlocked` corta el barrido y aplica el backoff de la fuente.
   - Tests con fixtures HTML de dos páginas.
3. **Pipeline:**
   - `crawl.py` corre los barridos como cualquier target, con una transacción de ingesta por página. Si se corta a mitad de camino, no se pierde lo ingestado.
   - El matching pasa a hacerse **por aviso**: `process_batch` agrupa los ids por (make, model) del aviso y busca los perfiles de cada grupo (`alerts_for_model`), en vez de los perfiles del target.
   - El primer barrido de una fuente es silencioso (backfill), igual que el primer run de un target.
   - Baja por ausencia: un aviso activo que no aparece en 2 barridos completos seguidos de su fuente pasa a `gone`, con el evento `listing_gone` y la razón «no aparece en la fuente». Solo aplica a fuentes con barrido completo y solo si el barrido terminó sin errores.
     - Nota (22/10/2026): para comparables ya se aplica sin dar de baja nada (6.2, `listing_unconfirmed()`). Esta baja visible queda como fase 3 de comparables: reusa ese predicado, no da de baja originales con un repost vivo y espera a que v6 marque sus lecturas truncadas como incompletas (autocosmos lo hace cuando falla una página; rosariogarage y kavak, en el tope de páginas, desde E6).
   - El enriquecimiento sigue según la demanda (matches y precios parciales). Barrer no implica pedir fichas.
4. **Comparables:** con el mercado completo, revisar `min_n` y la ventana de `comparables` (hoy 30 días) y el nivel `model` frente a `trim`. Tiene que medirse, no suponerse: `admin_score_histogram` antes y después.
5. **Backoffice y métricas:**
   - `/admin/sources` muestra por fuente el último barrido completo, las páginas, los nuevos por día, la cobertura (avisos vistos en el último completo frente a los activos) y las bajas por ausencia.
   - Una alerta al admin si un barrido completo trae menos del 50% de lo habitual: suele ser un cambio de layout.
6. **Rollout por fuente:**
   - Una semana con `ingest_mode=both` (targets y barrido en paralelo), comparando qué encontró cada uno.
   - Después, `sweep` donde el barrido cubre lo mismo o más con el mismo aviso rápido (V6; Kavak si tiene incremental).
   - Autocosmos y Facebook quedan en `both`; MercadoLibre en `targets`.

**Fuera de alcance:** una cola de trabajos con rate limit y varios workers, MercadoLibre por API oficial y hosting. Se retoman si el volumen lo pide.

**Aceptación:**
- con V6, Autocosmos y Kavak barridos, una búsqueda nueva de un modelo que nadie buscaba muestra resultados y una mediana de comparables al instante, sin esperar un crawl;
- un aviso nuevo de V6 aparece en menos de 30 min, y en Autocosmos y Kavak en menos de 6 h, además de los targets;
- un aviso borrado en la fuente pasa a `gone` en menos de 2 barridos completos, sin pedir su ficha;
- el costo en requests por día de cada fuente no cambia al sumar 50 modelos buscados nuevos;
- `/admin/sources` muestra la cobertura y ninguna fuente barrida tiene errores en 24 h.

**Tests:**
- barrido incremental que corta en un id conocido y barrido completo con baja por ausencia (Postgres);
- barrido cortado a la mitad: lo ingestado queda y no hay bajas;
- matching por aviso de otro modelo que el del target;
- primer barrido silencioso;
- colectores con fixtures de dos páginas.

**Costo:** US$0. Todo corre en la PC del piloto, y la base crece unos 15–20 MB por el catálogo de Autocosmos y Kavak.

**Correspondencia con la priorización del PRD (§48):**
- **P0** = F0–F4 (registro/login, profiles, collectors, normalización, nuevos, matching, dedupe, alertas, dashboard, resultados, link original, favoritos, descartados y tracking).
- **P1** = F2 (score, comparables, precio, "por qué apareció"), F3 (alertas de precio), F4 (estados, múltiples profiles) y F5 (lenguaje natural, preguntas).
- **P2** queda fuera del plan.

---

## 14. Riesgos y decisiones abiertas

| Riesgo / decisión | Mitigación / propuesta |
|---|---|
| Anti-bot y ToS de FB y ML (§47) | Collectors aislados; `collector_runs` con alerta de fallas; cadencia conservadora en FB; si una fuente se cae, el resto sigue |
| **Host del worker** (decisión abierta) | Necesita Playwright y las sesiones `fb_state.json`/`ml_state.json`. Piloto: la PC actual. Después: un VPS chico en Argentina o Brasil (conviene IP residencial para FB) |
| `claude -p` en el piloto | Límites de uso de la suscripción y latencia de 5–20 s: aceptables para la creación de búsquedas. Revisar que el uso automatizado desde un servicio sea compatible con los términos del plan de Claude Code. La salida prevista es el LLM local o una API key |
| Crecimiento de `listing_snapshots` y `listings` en el free tier de Supabase (500 MB) | Snapshots solo cuando hay cambios; retención de 180 días para listings `gone` sin interacción; índices justos |
| Tipo de cambio | `price_usd` se calcula con la cotización blue (con fallback al oficial) guardada en `fx_rates`; con `app_config.fx_restate` prendido el worker la mantiene al día y reconvierte los avisos en pesos (docs/DOLAR_DE_HOY.md); cada snapshot guarda `fx_rate` para reproducir cálculos |
| Precisión de la detección de re-publicaciones | Aceptada como imperfecta (§15). Se mide en el admin con los reposts marcados y los descartes con motivo "ya lo vi" (se puede sumar al enum si aparece seguido) |
| Datos incompletos en las cards | Enrichment de publicaciones con match + `normalization_confidence` + penalización de `unknown` en el score |
| Demasiadas alertas (§47) | `notify_min_level` por defecto en `good`, tope diario, digest, un solo aviso por listing por usuario |

---

## 15. Trazabilidad PRD → plan

| PRD | Tema | Plan | Fase |
|---|---|---|---|
| §1–3 | Resumen, problema, hipótesis | Contexto; métricas 11 | — |
| §4 | Visión | Arquitectura 2 (`owned_vehicles` habilita el Garage) | — |
| §5 | Objetivo del MVP | Métricas 11 (`v_validation_criteria`) | F6 |
| §6 | No objetivos | Guardarraíles: sin contacto automático (6.6), sin tasación (6.2) | — |
| §7–9 | ICP y personas | Múltiples profiles (4.3); ingesta por targets apta para revendedor (5.1) | F1, F4 |
| §10 | Propuesta de valor | Score + templates (6.3, 7.2) | F2, F3 |
| §11 | Principios | Tope y niveles (7.1), recencia (5.1), explicabilidad (6), control (4.3), copy prudente (6.2), backend reutilizable (2) | Todas |
| §12 | Flujo principal y modos | `/app/searches/new` (9) + LLM (8.4) | F4, F5 |
| §13 | Search Profile | `search_profiles` (4) | F0, F4 |
| §14 | Ingesta | 5.2–5.3, `listings` | F1 |
| §15 | Nuevo / actualizado / re-publicado | 5.3–5.4 | F1 |
| §16 | Matching hard/soft | 6.1 | F2 |
| §17–18 | Opportunity Score | 6.3 | F2 |
| §19 | Price Intelligence | 6.2 | F2 |
| §20 | Niveles | 6.4 | F2 |
| §21 | Canales | 7.2 (Telegram = canal existente; WhatsApp fuera de alcance) | F3 |
| §22 | Tipos de alerta | 7.1–7.2 | F3 |
| §23 | Página de resultado | `/app/listings/[id]` (9) | F4 |
| §24 | Red flags | 6.5 | F2 (UI en F4) |
| §25 | Asistente de contacto | 6.6 (+ `polish_questions` 8) | F2, F5 |
| §26 | Estados | `user_listing_interactions.status` | F4 |
| §27 | Razones de descarte | `rejection_reason` enum | F4 |
| §28 | Dashboard | `/app` | F4 |
| §29 | Search Results | `/app/searches/[id]` | F4 |
| §30 | Watchlist | 5.6 + `/app/saved` | F1, F4 |
| §31 | Histórico de precios | `listing_snapshots` + gráfico | F1, F4 |
| §32 | Frecuencia | `notification_frequency` + digest (7) | F3 |
| §33–34 | Freemium / Search Pass | 12 | F6 |
| §35–38 | Métricas | 11 + tracking (7.3) | F3 (eventos), F6 (vistas) |
| §39 | OwnedVehicle | `owned_vehicles` | F0 (tabla), F4 (UI) |
| §40 | Modelo de datos | 4 | F0 |
| §41 | Arquitectura en capas | 2–3 | F0 |
| §42 | Frecuencia de crawling | 5.1 (`sources.crawl_interval_seconds`) | F1 |
| §43 | Usos de IA | 8 | F5 |
| §44 | Qué no depende de un LLM | 6 y guardarraíles 8.4 | F2, F5 |
| §45 | Backoffice e inspector | 10 (CLI en F2, web en F6) | F2, F6 |
| §46 | Observabilidad | `collector_runs`, `pipeline_errors`, 10 | F1, F6 |
| §47 | Riesgos | 14 | — |
| §48 | Priorización | Correspondencia en 13 | — |
| §49 | MVP recomendado | F0–F5 | — |
| §50 | Landing | `/` | F4 |
| §51 | Lanzamiento | Piloto después de F6 | — |
| §52 | Experimento de monetización | CTA Pro + lista de espera (9, 12) | F6 |
| §53 | Criterio de validación | `v_validation_criteria` | F6 |
| §54–55 | App mobile | Fuera de alcance; habilitada por 2, principio 4 (mismo Supabase) | — |
| §56 | Roadmap conceptual | 1.0 Find = F0–F4; 1.5 Understand = F2 + F5 | — |
| §57–58 | Apuesta y definición | Contexto | — |

---

## Apéndice A — Configuración

**Worker (`.env`), infraestructura:**

| Variable | Uso |
|---|---|
| `DATABASE_URL` | Conexión Postgres de Supabase (service role / pooler) |
| `TELEGRAM_TOKEN`, `TELEGRAM_ADMIN_CHAT_ID` | Bot y alertas operativas |
| `RESEND_API_KEY`, `EMAIL_FROM` | Canal email |
| `WEB_BASE_URL` | Para armar `/r/<id>` y los links al detalle |
| `ALERT_LINK_SECRET` | Firma los links de los emails que llevan a la app; el mismo valor en la web ([AUTENTICACION.md](AUTENTICACION.md#links-firmados-en-los-emails)) |
| `LLM_PROVIDER` (`claude_cli`/`local`), `CLAUDE_CLI_PATH`, `CLAUDE_CLI_MODEL`, `LLM_TIMEOUT_SECONDS`, `LOCAL_LLM_BASE_URL`, `LOCAL_LLM_MODEL` | Capa LLM |
| `TICK_INTERVAL_SECONDS` | Tick del loop (se mantiene) |
| `GEOCODING_ENABLED`, `GEOCODING_USER_AGENT`, `FB_STORAGE_STATE`, `ML_STORAGE_STATE` | Se mantienen |

**Web (`.env.local`):**
- `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY` (o la publishable key);
- `SUPABASE_SERVICE_ROLE_KEY` (solo del lado del servidor);
- `ALERT_LINK_SECRET` (solo del lado del servidor; `ALERT_LINK_SECRET_PREVIOUS` mientras se rota);
- `NEXT_PUBLIC_TELEGRAM_BOT_USERNAME`.

**Reglas de negocio (`app_config`), con los valores iniciales:**

| Clave | Valor inicial | Reemplaza a |
|---|---|---|
| `score_weights` | `{price:35, match:25, km:15, trim:10, recency:10, completeness:5}` | — |
| `level_thresholds` | `{high:85, good:70, match:50}` | `DEFAULT_DISCOUNT_PCT` (queda deprecado) |
| `comparables` | `{min_n:5, year_tol:1, km_tol_pct:25, max_age_days:30, confirm_grace_hours:36, confirm_sources:[autocity, carone, deruedas, gruporandazzo, mardelusados, rosariogarage, mercadolibre]}` (6.2) | `OPPORTUNITY_MIN_COMPARABLES` |
| `recommended_max_age_days` | `15` | `RECOMMENDED_MAX_AGE_DAYS` |
| `price_drop_min_pct` | `3` | — |
| `alerts_max_per_user_day` | `10` | — |
| `digest_hour` | `"20:00"` (ART) | — |
| `watchlist_stale_days` | `30` | — |
| `watchlist_matched` | `{enabled:true, unseen_hours:6, recheck_hours:12, max_age_days:60, per_source:20}` | — |
| `collector_failure_alert_after` | `3` | — |
| `plan_limits` | ver sección 12 | — |
| `lifecycle_emails` | `{enabled:true, send_from:"09:00", send_until:"21:00", window_hours:48, max_per_day:30, kinds:{…}}`; ver [mails del plan](MAILS_DE_PLAN.md) | `TRIAL_REMINDER_TICK_SECONDS` |
| — (`sources.crawl_interval_seconds`) | ver sección 5.1 | `ALERT_RESCRAPE_INTERVAL_SECONDS` |
