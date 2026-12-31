# Ese Auto contra TuPróximoAuto · backlog

Fecha: 30/12/2026. Sale de comparar las páginas públicas de [tuproximoauto.com.ar](https://tuproximoauto.com.ar) y sus planes con lo que Ese Auto ya hace en producción. No se creó una cuenta: lo que ellos ofrecen adentro (WhatsApp, reportes, gestión, API) figura según lo anuncian, sin probar.

Pedido de Juan (30/12/2026): las zonas en **todos** los planes, implementar los cambios propuestos y armar este backlog con lo que falta agregar.

Tamaños: S = hasta 1 día, M = 2–3 días, L = 4–6 días, como en el [backlog de producto](BACKLOG_PRODUCTO_2026-10.md). De la sección 2 solo está construido TPA-10; el resto espera el OK de Juan, ítem por ítem.

## 1. Lo que ya teníamos y ahora se cuenta (hecho)

| ID | Qué | Dónde |
|---|---|---|
| TPA-01 | Zonas sin tope de plan en Prueba, Particular y Pro. La prueba tenía 3. Queda el máximo técnico, igual para todos: 10 zonas por búsqueda (`MAX_EXTRA_LOCATIONS`) | `20270216120000_plans_zones_total_cost.sql`, `web/lib/pro.ts` |
| TPA-02 | Costo total estimado también en Pro. Sin esto, «Todo lo de Particular» no era cierto | misma migración |
| TPA-03 | Tarjetas que suman («Todo lo de Particular, más:») y tabla comparativa debajo. Salen de `plan_limits`: si un plan deja de incluir algo del anterior, la tarjeta lista todo en vez de prometerlo | `web/lib/plan-lines.ts`, `web/components/plan-comparison.tsx` |
| TPA-04 | «¿A cuánto publico mi auto?»: el mismo cálculo de `/precio` para el que vende, sin pedirle precio. Se prende y se apaga con `price_lookup` | `/a-cuanto-publico-mi-auto`, `web/lib/seller-price.ts` |
| TPA-05 | En la home: el precio que es solo un anticipo, y cuántas publicaciones se sumaron en 24 h | `web/components/home-prices.tsx`, `web/lib/home-coverage.ts` |
| TPA-06 | El stock contra el mercado como razón para que una agencia tome Pro, en `/planes`, la home, la página del vendedor y el alta de `/agencia`. Es solo de Pro (Juan, 31/12/2026): sin el plan, la agencia carga y ordena su stock, y no ve la comparación | `web/components/public-plans.tsx`, `web/lib/dealer-insights.ts`, `20270218120000_dealer_market_needs_plan.sql`. En producción se aplica después de publicar la web ([orden](PLANES_2026-10.md)) |
| TPA-07 | El panel y el mail de agencias ya no dicen «el modelo se vende en unos N días», sino cuánto duran publicados sus avisos: un aviso que termina no siempre es un auto vendido | `web/lib/dealer-insights.ts`, `worker/notifications/dealer_alerts.py` |
| TPA-08 | Avisos inmediatos sin tope en Particular y Pro. Tenían 10 y 50 por día | `20270217120000_paid_alerts_uncapped.sql`, `web/lib/pro.ts`. En producción se aplica después de publicar la web ([orden](PLANES_2026-10.md)) |

## 2. Para agregar

| Orden | ID | Público | Qué | Depende de | Tamaño |
|---|---|---|---|---|---|
| — | TPA-10 | Pro | Reporte de mercado con la demanda de Ese Auto. **Hecho el 31/12/2026, apagado** | F-03 | M |
| 2 | TPA-11 | Todos | Que las guías lleven a crear una búsqueda | — | S |
| 3 | TPA-12 | Todos | Páginas de precio por modelo | TPA-11 | M |
| 4 | TPA-13 | Particular | Comparador lado a lado | — | M |
| 5 | TPA-14 | Particular | Cerrar la promesa de «te avisamos cuando esté la referencia» | TPA-04 | S |
| 6 | TPA-15 | Pro | Avisos por WhatsApp | Decisión de Juan, cuenta de Meta | L |

### TPA-10 · Reporte de mercado en Pro

Construido el 31/12/2026 (Juan: «arrancá con el reporte de mercado para Pro»). Nace apagado: `plan_limits.pro.market_radar = false`.

- **Por qué.** Es lo que más se parece a sus «insights de mercado», y le suma a Pro un dato que ellos no anuncian: cuánta gente busca cada modelo en Ese Auto.
- **Qué muestra** `/app/mercado`. Al entrar, lo que más buscan en la zona. Con un modelo elegido:
  - precio publicado por banda de dos años: mediana, entre cuánto pide la mitad de los avisos y, en una zona, la diferencia contra todo el país;
  - publicados, nuevos y terminados por semana (8 semanas), y cuántos días quedan publicados;
  - cuántas personas lo buscan.
- **La demanda** es una tabla nueva, `market_demand`: personas distintas por semana, modelo y zona. Cuenta a quien tiene una búsqueda activa o creada en los últimos 90 días, igual que «Qué comprar» de agencias. Con solo las activas no hay dato: el 31/12 había 3 modelos con 3 personas o más, contra 99 con los 90 días. No cuenta admins, cuentas Pro ni miembros de agencias. Una búsqueda en todo el país suma en todas las zonas.
- **Mínimos.** 3 personas para la demanda (`market_stats.min_demand_n`), 8 precios y 5 avisos terminados. Por debajo dice «sin datos suficientes». La tabla no acepta una fila con menos de 3 personas.
- **Quién lo ve.** Los planes con la clave y los admins. Mientras Pro no la tenga, para el resto la página no existe. Con la clave en Pro, los otros planes ven qué trae y un link a los planes, y la tarjeta y la tabla comparativa suman la línea.
- **Se actualiza** los lunes, con `market_stats`: el worker llama a `refresh_market_demand`. La migración carga la primera foto. Si el worker no la renueva, la demanda deja de mostrarse a las 3 semanas; el resto del reporte sigue.
- **Qué quedó afuera.** Exportar (se sacó en octubre y Juan no pidió que vuelva) y el resumen mensual por mail de PRO-04.
- **Dónde.** `20270219120000_market_radar.sql`, `web/app/app/mercado`, `web/lib/market-radar.ts`, `worker/pipeline/market_stats.py`. Orden para producción en [PLANES](PLANES_2026-10.md).

### TPA-11 · Que las guías lleven a crear una búsqueda

- **Por qué.** En los 30 días anteriores al 30/12 las guías tuvieron 1.411 vistas y se registraron 2 clics hacia la búsqueda (`guide_prices_cta_clicked`). Sumar páginas antes de arreglar esto multiplica visitas que no hacen nada.
- **Qué se entrega.** Primero, confirmar que el evento mide bien. Después, el buscador dentro de la guía con el modelo ya cargado, en lugar de un link.
- **Se da por hecho cuando** se puede leer en `/admin` vistas, inicios y búsquedas creadas por guía, y hay dos semanas de datos para comparar.

### TPA-12 · Páginas de precio por modelo

- **Por qué.** Su sitemap tiene 4.990 páginas y el nuestro 52.
- **Qué se entrega.** Una página por modelo con precios publicados por año: mediana, rango, cuántos avisos y la fecha del dato. Con el buscador de TPA-11 y links a la guía, a `/precio` y a «¿A cuánto publico mi auto?».
- **Límite.** Solo los modelos con muestra suficiente: 121 al 30/12. Un modelo que pierde la muestra sale del sitemap. No se generan páginas por ciudad ni por versión para sumar cantidad.
- **Se da por hecho cuando** cada página pasa el lint de copy, tiene datos estructurados y se actualiza sola, como el bloque de precios de las guías ([PRECIOS_EN_GUIAS](PRECIOS_EN_GUIAS.md)).

### TPA-13 · Comparador lado a lado

- **Por qué.** Es la función nueva más clara para quien compra su auto, y ellos la anuncian.
- **Qué se entrega.** En Favoritos, elegir de 2 a 4 autos y verlos en columnas: precio contra parecidos, costo total, año, kilómetros, versión, señales para revisar, días publicado y bajas. Las diferencias van marcadas y lo que el aviso no informa dice «no lo informa».
- **Se da por hecho cuando** en 375 px se comparan de a dos sin scroll horizontal de la página, y el resultado describe sin elegir un ganador.
- **Para decidir.** Si va en todos los planes o desde Particular (recomendado: desde Particular, que hoy suma solo cantidad y carrocería).

### TPA-14 · Avisar que la referencia ya está

- **Por qué.** A quien contesta que tiene que vender su auto le decimos «Estamos armando una referencia de precios publicados […] ¿Querés que te avisemos cuando esté?». Con TPA-04 esa referencia existe. Al 30/12, 10 personas contestaron que sí y 5 pidieron el aviso.
- **Qué se entrega.** Un mail único a quienes lo pidieron, con el link, y el texto de `web/lib/sell-intent.ts` cambiado para llevar directo a la página. El mail sale solo con el OK de Juan sobre el texto.
- Es parte de PAR-05 del backlog de producto. Lo que queda de ese ítem (que las agencias contacten a quien vende) sigue aparte.

### TPA-15 · Avisos por WhatsApp, primero en Pro

- **Por qué.** Es la diferencia más visible: ellos lo anuncian desde $9.900.
- **Qué hay.** La investigación está en [WHATSAPP_ALERTAS](WHATSAPP_ALERTAS.md). La condición vigente en el [backlog comercial](BACKLOG_COMERCIAL.md) es que lo pidan y paguen 5 clientes Pro.
- **Qué se entrega.** Solo oportunidades sobre el umbral, con vinculación y baja propias y presupuesto mensual. Los planes pagos no tienen tope de avisos: si el costo obliga a limitar WhatsApp, se decide y se dice aparte del mail. El mail sigue siempre.
- **Para decidir.** Si se mantiene la condición de los 5 clientes o se adelanta como piloto, y con qué costo máximo por mes. Hay que confirmar la tarifa vigente antes de prometerlo en la tarjeta.

## 3. Lo que no copiaríamos

| Qué | Por qué |
|---|---|
| Predicción de baja de precio | La muestra no la sostiene. «Lleva 48 días publicado y bajó 2 veces» convence más, y ya lo mostramos |
| Gestión contable, multiusuario y API | Es otro producto. Esperar a que una agencia paga lo pida |
| Publicar en todos los portales | En la mayoría solo arman el texto para pegar. Nuestro canal, el auto que le llega a quien lo busca, es más defendible |
| Plan anual y renovación en Particular | El que compra un auto se va. «Pagás una vez y no se renueva» juega a favor |
| Exportar a Excel | Se sacó en octubre. Solo volvería dentro de TPA-10 |

## 4. Precios: medir antes de tocarlos

El salto de $15.000 a $100.000 es real y ellos lo llenan con un plan de $19.900. Pero hasta hoy la tarjeta de Pro no explicaba qué se paga. Conviene dejar las tarjetas nuevas entre dos y cuatro semanas y mirar `plans_viewed`, los clics en cada plan y los pagos antes de decidir un plan intermedio.
