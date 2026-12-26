# Kavak: precio de contado (propuesta, 26/12/2026)

Estado: Juan eligió la opción B (corte de historia) el 26/12/2026. Código, migración
`20270214120000_kavak_cash_price_restate.sql` y pruebas en la rama `claude/kavak-precio-contado`, **sin commit ni
deploy**.

## Cómo salir (cuando Juan dé el OK)

1. Revisar en producción que la versión máxima siga por debajo de `20270214120000` (otras sesiones pueden haber
   sumado migraciones) y aplicar la migración (transacción + fila exacta en `schema_migrations`). Sola no cambia
   nada: ningún auto tiene un `restate` todavía.
2. Deploy del worker en el VPS. La primera lectura del catálogo de Kavak escribe un `restate` por auto que cambia
   de base (~835) y lee ~72 fichas. Deploy de la web (Vercel), para que la ficha y guardados corten el historial
   igual que la base.
3. Verificar: `select change_kind, count(*) from listing_snapshots s join listings l on l.id = s.listing_id
   where l.source = 'kavak' and s.observed_at > <deploy> group by 1` (casi todo `restate`, ningún `price_drop` de
   Kavak en esa corrida) y una ficha con historial.

## Qué muestra Kavak

Revisado el 26/12/2026 contra el catálogo entero (1.166 tarjetas, `/ar/usados`, 40 páginas) y 9 fichas reales.
Manda la **etiqueta** del precio, no la insignia:

| Tarjeta | Tarjetas | Qué precio es | Regla nueva |
|---|---|---|---|
| «Precio desde» con dos precios (insignia «Precio financiando desde 45%» o «¡Entrega Inmediata!») | 763 | el tachado es el contado; el otro, el financiado | el primero |
| «Precio de contado» con dos precios (Outlet) | 62 | contado tachado → contado vigente | el último (igual que hoy) |
| «Precio de contado» con un precio | 31 | contado | el único (igual que hoy) |
| «Precio desde» con un precio (recién ingresados) | 70 | financiado; la tarjeta **no muestra** el contado | se lee la ficha |
| Outlet con «Precio desde» y dos precios | 2 | financiado; el tachado es el precio de lista viejo, no el contado | se lee la ficha |
| «Reservado», sin precio | 238 | — | sin precio (igual que hoy) |

La ficha siempre trae el bloque «Precio contado $ [tachado] $ vigente» y, aparte, el financiado. El JSON-LD
(`offers.price`) de la ficha es el **financiado**: `parse_detail` también guardaba el más bajo.

Hasta ~10/2026 una tarjeta de un solo precio decía «Precio de contado» (fixture del 27/09): la regla por etiqueta
lee bien las tarjetas viejas y las nuevas.

## Qué cambia en el código

- `collectors/kavak.py`: `_card_price` decide por la etiqueta; `parse_detail` lee el bloque «Precio contado» (y cae
  al JSON-LD si una página no lo trae). `DETAIL_PARSER_VERSION` 3.
- Las 72 tarjetas sin contado visible salen con `FINANCED_ONLY` y el colector lee su ficha antes de seguir
  (`resolve_cash_price`), con memoria por (auto, precio de la tarjeta): una vez por auto y precio, no en cada
  pasada. Tope de 150 fichas por corrida (`MAX_PRICE_PAGES`). Si la ficha falla, esa pasada la tarjeta va sin
  precio y queda el guardado (un precio que falta nunca borra el guardado: `pipeline/ingest.merge`). Nunca se
  guarda el financiado. Costo: ~72 fichas (~3 min) en la primera corrida después de cada reinicio; después, las
  nuevas de cada día.
- Así tarjeta y ficha dan siempre el mismo precio: entrar o salir de la promoción de financiación, con el mismo
  contado, no mueve nada.

## El día del cambio: qué se movería

Con el catálogo del 26/12: **835 autos «suben»** (763 por la tarjeta + 72 por la ficha), mediana **+3,1 %**
(entre +1,5 % y +6,5 %, unos $820.000); 93 quedan igual; 238 reservados no se tocan hasta que vuelvan a mostrar
precio.

Qué pasa si se despliega sin más (revisado en el código y en producción, solo lectura):

- **Avisos de baja: ninguno.** Es una suba; `price_drop` solo sale con bajas.
- **Coincidencias:** cada auto genera `listing_updated` y sus coincidencias se vuelven a puntuar en silencio
  (`backfill`, sin avisos). Hay 2.359 coincidencias con autos de Kavak activos. Que el nivel baje en algunas es lo
  correcto: el auto cuesta eso.
- **Historial (`listing_snapshots`)**: una fila `price` por auto con el +3 %. Eso sí se ve:
  - `listing_price_tracks` (marca «bajó X %» en tarjetas y mails, umbral 1 %) cuenta una **suba** en los 835 y el
    acumulado cae ~3 puntos. Hoy 987 de 1.204 autos de Kavak muestran «bajó»; unos **104** la perderían.
  - La página «¿Está bien de precio?» dibuja el salto en el historial.
  - El análisis «Kavak: ¿espero o compro?» vería un +3 % de todos el mismo día.
- Comparables y valor justo: los autos de Kavak pasan a valer su contado. Correcto, sin cambio de código.

## Opciones

**A. Desplegar sin más.** Cero código extra. Queda la suba falsa en el historial de 835 autos (y las ~104 marcas
«bajó» que se pierden), para siempre.

**B. Corte de historia (elegida el 26/12/2026, hecha).** El cambio de base de precio se guarda como una fila nueva de
`listing_snapshots` con `change_kind = 'restate'` en vez de `price`:

- Kavak marca sus precios con `atributos._price_basis = "contado"`. En `ingest.merge`, cuando la base guardada no
  es la que llega (filas viejas sin marca), el cambio de precio es un `restate`: fila de snapshot, sí
  `listing_updated` (para que el nivel refleje el contado), nunca `price_drop`.
- Migración: sumar `'restate'` al check de `change_kind`; `listing_price_tracks` y `price_check_listing` arrancan la
  serie de cada auto en su último `restate` (la historia anterior queda guardada, pero no se compara contra
  precios en otra base). Las marcas «bajó» de Kavak se reinician: desde ese día cuentan bajas reales de contado.
- La web hace lo mismo donde lee `listing_snapshots` directo: el historial de la ficha (`pricePoints`) y
  «Bajó/Subió de precio» en guardados arrancan en el último `restate` (`sinceRestate`, `web/lib/price-check.ts`);
  admin lo muestra como «Cambió la base del precio». `tools/fx_restate --restore` cuenta el `restate` como
  snapshot de precio.
- Sirve igual si otra fuente cambia de base mañana (`pipeline/ingest.PRICE_BASIS`).
  Orden: migración en producción → deploy del worker (con la migración antes, el `restate` no falla).

**C. Reescalar la historia vieja por la razón contado/financiado de cada auto.** Descartada: inventa precios, y la
razón cambió con cada promoción (justo el ruido que se quiere sacar).

Con A o B, el análisis «¿espero o compro?» debería medir solo desde el día del cambio (o desde el `restate`).

## Pruebas

Opción B: `worker/tests/test_ingest_postgres.py` (financiado → contado con base = `restate` sin baja; la baja
siguiente sí avisa; un auto nuevo con base no hace `restate`), `supabase/tests/kavak_restate_test.sql` (10 pgTAP:
el check, `listing_price_tracks` y `price_check_listing` desde el último `restate`; los pgTAP de price tracks y
price check siguen pasando, 71), `web/lib/price-check.test.ts` (`sinceRestate`, `pricePoints`).

Lectura del precio:

`worker/tests/test_parsers.py` (KavakParserTests) y `worker/tests/test_body_type_ml_kavak.py`
(KavakCashPriceTests): tarjeta con un precio de contado, promoción de contado (Outlet), promoción de financiación
(dos insignias), tarjetas sin contado visible, entrar y salir de la financiación con el mismo contado (sin cambio en
el parser ni en `ingest.merge`), tarjetas viejas, ficha con el bloque y sin él, ficha leída una vez por auto y
precio, ficha que falla, bloqueo, tope. Suite del worker sin base: 4.370 pasan, 735 omitidas (piden
`TEST_DATABASE_URL`).
