# Ese Auto contra TuPróximoAuto · backlog

Fecha: 30/12/2026. Sale de comparar las páginas públicas de [tuproximoauto.com.ar](https://tuproximoauto.com.ar) y sus planes con lo que Ese Auto ya hace en producción. No se creó una cuenta: lo que ellos ofrecen adentro (WhatsApp, reportes, gestión, API) figura según lo anuncian, sin probar.

Pedido de Juan (30/12/2026): las zonas en **todos** los planes, implementar los cambios propuestos y armar este backlog con lo que falta agregar.

Tamaños: S = hasta 1 día, M = 2–3 días, L = 4–6 días, como en el [backlog de producto](BACKLOG_PRODUCTO_2026-10.md). De la sección 2 están construidos TPA-10, TPA-11, TPA-13 y TPA-14; el resto espera el OK de Juan, ítem por ítem.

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
| — | TPA-10 | Pro | Reporte de mercado con la demanda de Ese Auto. **Hecho y prendido en producción el 31/12/2026** | F-03 | M |
| — | TPA-11 | Todos | Que las guías lleven a crear una búsqueda. **Construido el 01/01/2027; faltan dos semanas de datos** | — | S |
| 3 | TPA-12 | Todos | Páginas de precio por modelo | TPA-11 | M |
| — | TPA-13 | Particular | Comparador lado a lado. **Publicado en Particular y Pro el 01/01/2027** | — | M |
| — | TPA-14 | Particular | Cerrar la promesa de «te avisamos cuando esté la referencia». **Construido el 01/01/2027; falta publicarlo, y que Juan apruebe el texto del mail** | TPA-04 | S |
| 6 | TPA-15 | Pro | Avisos por WhatsApp | Decisión de Juan, cuenta de Meta | L |

### TPA-10 · Reporte de mercado en Pro

Construido el 31/12/2026 (Juan: «arrancá con el reporte de mercado para Pro») y prendido en producción ese mismo día («Publicar y prender»): `plan_limits.pro.market_radar = true`. La migración lo deja apagado. Falta actualizar el worker del VPS antes del lunes 18/01/2027: sin eso no se carga la demanda nueva y ese dato deja de mostrarse.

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

Construido el 01/01/2027 (Juan: «arrancá con el próximo item del backlog»).

- **Por qué.** En un mes, las guías sumaron más de 1.300 vistas y 2 clics hacia la búsqueda. Sumar páginas antes de arreglar esto multiplica visitas que no hacen nada.
- **El evento no medía bien.** En los 30 días hasta el 01/01/2027:
  - `guide_viewed` contó 1.384, pero casi todo eran robots que cargan la página. Vercel, que los descarta, vio unas 243 páginas vistas de guías; de Argentina, 86 visitantes y 147 páginas vistas.
  - Los 2 clics eran de «Crear mi búsqueda» (`guide_cta_clicked`), no del link de los precios (`guide_prices_cta_clicked`, 0 desde que existe) como decía este backlog. El «Avisame» de arriba no se registraba.
  - La tasa real era de unos 2 clics cada 86 personas. En la home, en el mismo mes, se empezó una búsqueda en 1.504 de 5.346 cargas (28 %).
- **Qué cambió en la guía.** El buscador va justo después de «En resumen», con el modelo y los años ya escritos: queda tocar hasta cuánto y dónde. Los topes salen de los precios publicados de ese modelo (un Corsa empieza en USD 3.000 y una Maverick en USD 30.000); sin esos datos son los de la home. Sigue habiendo un solo formulario por página: el link de los precios y el «Avisame» del final llevan a él.
- **Qué se mide ahora**, por guía, en `/admin/guides` (7, 14, 30 o 90 días):

  | Paso | Evento | Qué cuenta |
  |---|---|---|
  | Cargas | `guide_viewed` | La página se abrió, robots incluidos (como antes) |
  | Leyeron | `guide_read` | Cargas donde alguien movió el mouse, tocó la pantalla o escribió |
  | Empezaron | `guide_search_started` | Lo primero que se hace en el buscador |
  | Tocaron «Crear» | `guide_cta_clicked` | El botón (como antes) |
  | Búsquedas | `guide_search_created` | La búsqueda guardada hasta un día después, aunque la persona haya cambiado el modelo |

- **Límites.** Un robot que simule un mouse de verdad cuenta como lectura. La búsqueda se atribuye con una cookie propia de un día (`ea_guide`), que no se deja a quien rechazó las cookies: esas búsquedas no se ven. Está dicho en `/privacidad`.
- **Para cerrarlo** hacen falta dos semanas de datos desde que se publique. `guide_read` no existía antes: la comparación es contra las personas que ve Vercel y los 2 clics de diciembre.
- **Dónde.** `20270220120000_guide_search_funnel.sql`, `web/components/guides`, `web/components/landing-search.tsx`, `web/lib/guide-origin.ts`, `web/app/admin/guides/page.tsx`. En producción: primero la migración, después la web. Al revés la página anda igual y se pierden los eventos nuevos.

### TPA-12 · Páginas de precio por modelo

- **Por qué.** Su sitemap tiene 4.990 páginas y el nuestro 52.
- **Qué se entrega.** Una página por modelo con precios publicados por año: mediana, rango, cuántos avisos y la fecha del dato. Con el buscador de TPA-11 y links a la guía, a `/precio` y a «¿A cuánto publico mi auto?».
- **Antes de arrancar.** La idea es que más páginas traigan gente de Google, y con las guías eso todavía no pasa: en un mes llegaron 7 visitantes desde Google y 8 desde ChatGPT a 30 guías. Conviene mirar en Search Console si las guías están indexadas y con qué búsquedas aparecen, y los datos de TPA-11, antes de sumar 121 páginas.
- **Límite.** Solo los modelos con muestra suficiente: 121 al 30/12. Un modelo que pierde la muestra sale del sitemap. No se generan páginas por ciudad ni por versión para sumar cantidad.
- **Se da por hecho cuando** cada página pasa el lint de copy, tiene datos estructurados y se actualiza sola, como el bloque de precios de las guías ([PRECIOS_EN_GUIAS](PRECIOS_EN_GUIAS.md)).

### TPA-13 · Comparador lado a lado

Construido el 01/01/2027 (Juan: «Hacer el comparador») y publicado ese mismo día en Particular y Pro («Publicar en los pagos»).

- **Por qué.** Es la función nueva más clara para quien compra su auto, y ellos la anuncian.
- **Cómo se usa.** En Guardados, cada aviso que sigue publicado tiene una casilla «Comparar». Con 2 a 4 elegidos, la barra de abajo abre `/app/saved/comparar?autos=…`. Con menos de dos publicados guardados no aparece nada.
- **Qué muestra.** Precio, precio frente a autos parecidos, costo total, bajas, año, kilómetros, versión, caja, combustible, color, vendedor, ubicación, días publicado y qué conviene verificar. Son los mismos números que la tarjeta y la ficha.
- **Diferencias.** Lo que cambia va en negrita; precio, año y kilómetros dicen además de cuánto es la diferencia entre el más alto y el más bajo, si todos tienen el dato. Lo igual dice «Igual» y se puede ocultar. Lo que el aviso no trae dice «No lo informa»; lo que no podemos calcular, «Sin datos suficientes».
- **En el celular** se ven de a dos, elegidos arriba con dos listas; desde 768 px, todos. En 375, 768 y 1280 px la página no tiene scroll horizontal.
- **No elige un ganador.** No muestra el puntaje ni ordena; un test revisa que los textos no recomienden.
- **Privado.** Solo compara lo que esa cuenta guardó o sigue: otro número en la dirección se ignora. Un auto dado de baja conserva sus datos, sin comparar su precio con parecidos.
- **Quién lo ve.** Los planes con `plan_limits.<plan>.compare_saved` y los admins. La migración lo prende en Particular y Pro. La prueba ve qué hace y qué planes lo traen. Se cambia por plan en /admin/config, sin deploy, y las tarjetas y la tabla de planes se actualizan solas.
- **Por qué solo en los pagos.** Lo eligió Juan: Particular sumaba solo cantidad y carrocería. El 01/01/2027, 20 cuentas tenían guardados y 7 tenían dos o más (4, con dos todavía publicados): 6 en la prueba y 1 en Particular. Al principio, entonces, lo usa muy poca gente.
- **Se mide** con `saved_compared` (cuántos autos y si son del mismo modelo).
- **Qué quedó afuera.** El margen de reventa de Pro como fila. Si cambiás el filtro de estado en Guardados, la selección se pierde.
- **Dónde.** `20270221120000_compare_saved.sql`, `web/lib/compare.ts`, `web/lib/compare-data.ts`, `web/app/app/saved/comparar`, `web/components/compare`. Orden para producción: la migración y después la web.

### TPA-14 · Avisar que la referencia ya está

Construido el 01/01/2027 (Juan: «Seguir con ese aviso»). En producción faltan la migración, publicar la web y actualizar el worker del VPS. El mail queda apagado hasta que Juan apruebe el texto.

- **Por qué.** A quien contesta que tiene que vender su auto le decíamos «Estamos armando una referencia de precios publicados […] ¿Querés que te avisemos cuando esté?». Con TPA-04 esa referencia existe. Al 01/01/2027, 10 personas contestaron que sí y 5 pidieron el aviso; las 5 siguen aceptando mails.
- **En `/vender-mi-auto`, después de «Sí».** Un botón lleva directo a `/a-cuanto-publico-mi-auto`. Ya no se ofrece avisar. La casilla de las agencias queda aparte, con su botón «Guardar», mientras `sell_intent.agencies_contact` esté prendido. Si la página de la referencia se apaga (`price_check` o `price_lookup`), vuelve el ofrecimiento anterior.
- **El mail (`sell_reference_ready`).** Uno por cuenta, solo a quien pidió el aviso. Texto, audiencia y cómo se prende: [MAILS_DE_PLAN](MAILS_DE_PLAN.md#la-referencia-de-precios-está-lista).
- **Se mide** con los clics del mail (`lifecycle_email_clicked`, `kind = 'sell_reference_ready'`).
- **Dónde.** `20270222120000_sell_reference_ready.sql`, `web/lib/sell-intent.ts`, `web/components/sell-intent.tsx`, `worker/notifications/templates.py`. Orden para producción: la migración, la web, el worker y, con el texto aprobado, prender el tipo en /admin/config.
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
