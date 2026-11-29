# «¿Por qué a este precio?»: la comparación de un auto con el estado adentro

Fecha: 27/11/2026. Estado: **borrador para aprobar por Juan**. No hay código, migraciones ni cambios en producción. Lo medido salió de consultas de solo lectura sobre producción y de mirar a mano las fotos públicas de cuatro avisos. Código leído: `origin/main` en `74b6977`.

Convención: «N % abajo» es `diff_pct` positivo (más barato que la referencia), como en `worker/intelligence/comparables.py`.

## 1. La idea en una frase

Cada auto que mostramos responde tres preguntas con la fuente al lado: **por qué está a ese precio, cómo se ve y si tiene detalles**. Sale de la descripción y de las fotos, y se usa en dos lugares: la ficha y la alerta del comprador, y la comparación que le mandamos a una agencia por un auto de su stock.

## 2. De dónde sale

- **El giro comercial (sesión con ChatGPT, 27/11).** Las agencias contestan «no somos compradores de autos». El primer mensaje pasa a ser la comparación de **un auto suyo** contra parecidos y, si hay un comprador compatible, pedir permiso para acercárselo. La respuesta esperable a esa comparación es «el mío está impecable y esos otros no», y hoy no tenemos con qué contestarla.
- **La duda del comprador.** Le decimos «X % abajo de publicaciones comparables» y no por qué. Ante un auto barato, lo primero que se pregunta es qué tiene.
- **Lo que admiten nuestros propios textos.** El «Por qué» del panel de agencias cierra con «No conocemos el estado del auto» (`web/lib/dealer-price-reasons.ts`).
- **El dólar.** La referencia de precios está inflada (§4.5). Era la primera de las cuatro mejoras del 27/11 y ahora es previa a todo: el primer WhatsApp es una comparación de precios.

## 3. Qué existe hoy

| Pieza | Dónde | Qué hace | Qué le falta |
|---|---|---|---|
| Lectura de la descripción con IA | `description_facts` v2, `worker/llm/prompts/extract_listing_facts.md`, `ListingFacts` | Extrae lo que afirma el vendedor con cita literal: daños (`damage_mentioned`, `damage_details`), reparaciones, cubiertas, service, dueños, VTV, papeles, urgencia, motivo de venta | Tiene un tope de 50 lecturas por día. De los 12.712 avisos con descripción que hoy están en búsquedas vivas, hay 473 leídos (3,7 %) |
| «Según el vendedor» y «Qué puede influir en el precio» | `web/lib/description.ts`, `web/components/app/description-insights.tsx` | Muestra las citas y frases generales («podría influir en el precio») | No dice cuánto, no entra en la comparación, y por el tope casi ningún aviso lo tiene |
| «Por qué» del panel de agencias | `web/lib/dealer-price-reasons.ts` | Explica la diferencia por km, versión, año y tipo de vendedor | El estado del auto |
| Lectura de fotos con IA | `worker/pipeline/color_vision.py`, `listing_color.md` | Baja hasta 10 fotos por aviso a 512×384 y saca el color; unas 2.000 por día | Solo mira el color |
| Referencia de precio | `comparables()`; valor justo en sombra | Mediana de parecidos; curva por modelo | Usa el dólar del día en que se vio cada aviso (§4.5) y no distingue estado |
| Mensajes a agencias | `worker/prospector/` | Arma el mensaje con datos nuestros y un revisor verifica cada número | Abre con una oportunidad de compra (`hook`), no con un auto del stock |

Lo importante: **las dos tuberías ya existen** (texto y fotos, con topes, registro de corridas y descarga segura). Este diseño las amplía; no crea una tercera.

## 4. Lo que medí el 27/11

### 4.1 La descripción explica parte del precio

20.394 avisos con descripción y valor justo en sombra. La columna es cuánto más barato se publica cada grupo frente a su valor justo (mediana). El conjunto da 1,0.

| Lo que dice el aviso | Avisos | Mediana | Contra el conjunto |
|---|---|---|---|
| «Urgente», «liquido», «me voy del país» | 145 | 11,3 % abajo | 10 puntos más barato |
| GNC | 1.563 | 5,1 % abajo | 4 puntos más barato |
| Detalles declarados | 1.005 | 4,1 % abajo | 3 puntos más barato |
| Algo pendiente o a reparar | 392 | 2,4 % abajo | 1,4 puntos más barato |
| Único dueño | 3.174 | 0,8 % abajo | sin diferencia |
| Permuta | 6.263 | 0,9 % abajo | sin diferencia |
| «Impecable», «sin detalles» | 5.388 | 0,1 % abajo | 0,9 puntos más caro |
| Service oficial o al día | 1.422 | 0,2 % arriba | 1,2 puntos más caro |

Límites: los grupos salen de expresiones regulares sobre el texto (aproximadas), es una relación y no una causa, y el grupo de choques no se pudo medir bien («paragolpes» contamina la búsqueda).

Dos lecturas: «impecable» lo dice 1 de cada 4 avisos y casi no mueve el precio, así que no sirve como dato a favor; y la urgencia declarada es lo que más acompaña un precio bajo.

### 4.2 En 3 de cada 10 oportunidades con descripción, el texto da un motivo

| Tramo de precio | Avisos | Con descripción | De esos, declaran algo que acompaña un precio bajo |
|---|---|---|---|
| 15 % o más abajo del valor justo | 2.672 | 78 % | 30,0 % |
| 5 a 15 % abajo | 6.047 | 81 % | 18,1 % |
| En precio | 9.230 | 86 % | 13,1 % |
| 5 % o más arriba | 6.238 | 88 % | 12,1 % |

«Algo» es daño o detalles, algo pendiente, urgencia o GNC. En las oportunidades, daño o detalles aparece en 12,0 % (contra 4,7 % en precio) y urgencia en 4,6 % (contra 1,5 %).

Contando también las que no tienen descripción, son 626 de 2.672: una de cada cuatro.

Conclusión para el diseño: en tres de cada cuatro oportunidades el aviso **no** explica el precio. El bloque tiene que decir eso con la misma claridad con que dice un motivo, y convertirlo en preguntas para el vendedor.

### 4.3 Las fotos: qué se ve y qué no

Miré a mano 34 fotos de 4 avisos de Mercado Libre. Las del Polo y el Gol Trend, también ampliadas, a más resolución que la que hoy recibe la IA; las del Classic y el Up, solo en miniatura. Es una muestra mínima: sirve para orientar la medición de la entrega E2, no para decidir.

| Aviso | Lo declarado | Lo que se ve en las fotos |
|---|---|---|
| Polo Track 2023 | «Único detalle de chapa y pintura en el lateral derecho, sin reparar» | El lateral derecho aparece en dos fotos y el detalle no se distingue |
| Gol Trend 2014 | «Detalles de chapa a la vista», 117.000 km | Roces en el paragolpes delantero. Una foto del tablero se lee entera: 117.127 km, coincide con el aviso |
| Classic 2016 | «Detalles de pintura», «me voy del país», «precio negociable» | Nada a la vista. La patente se lee |
| Up 2019, 27 % abajo | Texto genérico, sin motivos | Auto prolijo, fotos de agencia (cubrepatente con su marca). Nada que explique el precio |

Lo que las fotos dan con seguridad: qué partes del auto se muestran y cuáles no, el kilometraje cuando hay foto del tablero, la patente cuando no está tapada (1 de 4), y señales de que vende una agencia. Lo que no dan: los detalles chicos que el vendedor declara. **El estado fino sale del texto; las fotos sirven para verificar y para saber qué falta ver.**

### 4.4 Cobertura y costo

- En búsquedas vivas hay 14.630 avisos: 12.712 con descripción (473 leídos por la IA) y 12.777 con tres fotos o más.
- En los últimos 7 días hubo 350 lecturas de descripción (el tope) y 13.896 lecturas de color.
- Costo estimado con los precios que usa el código para `gpt-6-luna` (US$ 0,10 y 0,50 por millón de tokens): una descripción promedio tiene 491 caracteres y su lectura cuesta entre US$ 0,2 y 0,4 cada mil avisos. Leer las 12.239 que faltan de las búsquedas vivas son US$ 2,5 a 5, una vez. Las altas con descripción son unas 1.140 por día: menos de US$ 0,50 diarios aunque se lean todas. **No medí tokens reales**: el registro de corridas no los guarda (E1 lo agrega).
- Fotos: el color con todas las fotos costó US$ 0,25 cada mil avisos (docs/COLOR.md). Pedir además el estado en la misma llamada suma solo la respuesta.

El tope de 50 por día es lo que frena, no el costo.

### 4.5 El dólar

`listings.price_usd` queda al blue del día en que se vio el precio y no se actualiza mientras el precio en pesos no cambie (`worker/pipeline/ingest.py`). El blue pasó de $ 1.550 (29/9) a $ 1.700 (27/11). El 67 % de Mercado Libre publica en pesos y 7 de cada 10 de esos avisos con 3 a 8 semanas no tocaron el precio. La mediana guardada queda entre 3,5 % y 8 % arriba de la misma mediana al dólar de hoy (Peugeot 208 6,1 %, Gol Trend 5,2 %, Corolla 4,5 %).

Lo leen `comparables()`, el valor justo, `market_stats`, la referencia del panel de agencias, el margen, el filtro de presupuesto (`matching.price_in`) y los datos del prospector: más de 20 archivos del worker y varias funciones SQL.

## 5. Diseño

### 5.1 Qué contesta cada fuente

| Pregunta | Descripción | Fotos | Datos que ya tenemos |
|---|---|---|---|
| ¿Por qué a este precio? | Urgencia, motivo de venta, daños, pendientes, GNC, negociable | — | Km, versión y año contra parecidos; pesos sin retocar; días publicado y bajas |
| ¿Cómo se ve? | — | Partes fotografiadas y partes que faltan; tablero; presentación; daño grande visible | Cantidad de fotos |
| ¿Tiene detalles? | Lo que el vendedor declara, con cita y ubicación | Solo lo que supere la medición de E2 | — |

### 5.2 El dato: estado declarado y estado visible

**Declarado (texto).** `description_facts` pasa a versión 3 con un campo nuevo y se conserva todo lo demás:

- `defects`: lista de `{tipo, dónde, cita}` con tipo en chapa, pintura, mecánica, interior, vidrios, cubiertas o papeles. Reemplaza el fragmento único de `damage_details`.
- `gnc`: sí, no o sin dato, con cita.
- La regla de siempre: cada dato lleva una cita literal que existe en el aviso; sin cita no se guarda.

De ahí sale un **nivel declarado** por aviso, calculado y no guardado: con daño, con detalles, con algo pendiente, sin observaciones declaradas, sin descripción. «Sin observaciones» nunca se muestra como «sin detalles».

**Visible (fotos).** La llamada que hoy lee el color devuelve además, en `listings.attributes._photos` (mismo patrón que `_color`: no genera cambios ni avisos):

- `partes`: frente, trasera, lateral izquierdo, lateral derecho, interior delantero, interior trasero, tablero, motor, baúl;
- `tablero_km`: el número leído y en qué foto;
- `dano_visible`: sí, no o no se ve, con parte y número de foto;
- `agencia`: cartel, cubrepatente o salón a la vista;
- `gnc_visible`: tubo u oblea.

Solo entran a producción los campos que pasen la medición de E2.

**Patente.** Cuando se lee, sirve para dos cosas: comprobar que el año publicado coincide con la serie de la patente, y saber que dos avisos son el mismo auto aunque cambie el vendedor. Eso último resuelve la «historia del auto» para particulares, que en Mercado Libre no tienen clave de vendedor. Propongo guardar solo una huella (hash con sal) y nunca la patente ni mostrarla. Es una decisión de Juan (§9).

### 5.3 El cálculo

1. **Cuánto acompaña cada señal al precio.** El ajuste diario del valor justo ya calcula cuánto se aparta cada aviso de su curva. Se agrega la mediana de ese desvío por nivel declarado y por señal (urgencia, GNC, service), general y por modelo cuando hay 30 avisos o más. Va en `fair_value_runs.stats`, sin tabla nueva. Es la versión continua de la tabla de §4.1.
2. **Parecidos del mismo estado.** La comparación muestra la mediana de todos los parecidos y la de los que no declaran daño, detalles ni pendientes: «de 14 parecidos, 4 declaran detalles o algo pendiente; sin ellos la mediana es X». No cambia el puntaje ni el nivel: es una línea más de explicación.
3. **Pesos sin retocar.** Con el dólar de hoy (E0), un aviso en pesos que no cambió desde su primera lectura muestra cuánto bajó en dólares.

Nada de esto toca `SCORING_VERSION`. Si más adelante se quiere que el estado entre en el puntaje, va por sombra como f3 y valor justo.

### 5.4 Dónde se ve

**Comprador: ficha.** Un bloque con el título «¿Por qué a este precio?», arriba de «Según el vendedor». Ejemplo con el Gol Trend de §4.3 (los números de efecto son los de §4.1):

> **¿Por qué a este precio?**
> Está 10 % abajo de publicaciones comparables.
> - **Según el vendedor:** «Detalles de chapa a la vista». Los avisos que declaran detalles se publican cerca de 3 % más baratos.
> - **En las fotos:** el tablero marca 117.127 km y coincide con el aviso.
> - **A favor, según el vendedor:** distribución y bomba de agua hechas en mayo; VTV de octubre.
>
> **Qué falta ver:** no hay fotos del motor.

Cuando no hay motivo:

> Está 27 % abajo de publicaciones comparables y el aviso no dice por qué. Antes de avanzar, preguntale al vendedor: …

Las preguntas son las de `seller_questions`, ordenadas por lo que falta.

**Comprador: tarjeta y alerta.** Una sola línea: «10 % abajo · el vendedor declara detalles de chapa» o «27 % abajo · el aviso no dice por qué».

**Agencia: la comparación de un auto.** Lo que Juan manda después del primer mensaje, y lo mismo en el panel de stock:

1. Precio contra parecidos **al dólar de hoy**: cuántos, mediana y dónde queda el auto.
2. El estado: cuántos de esos parecidos declaran detalles o pendientes y cuál es la mediana sin ellos.
3. Su aviso: cantidad de fotos, partes que faltan (tablero, interior), km y si la descripción dice algo del estado.
4. Compradores compatibles, con el mínimo de 3 que ya rige (`dealer_demand`).

Sirve también para el caso de consignación del plan comercial: la agencia se lo muestra al dueño del auto.

**Agencia: prospección.** El generador necesita un tipo de mensaje nuevo, «un auto de tu stock», con estos datos, y el revisor tiene que aceptarlo. Según la revisión del 27/11, hoy el generador abre con una oportunidad de compra siempre que hay una y el revisor rechaza hablar de un solo auto del stock. Hay que releer `worker/prospector/rules.py` al implementarlo.

### 5.5 Reglas de texto

- Cada línea dice de dónde sale: «Según el vendedor», «En las fotos», «Datos del aviso».
- Nunca afirmamos el estado. No se escribe «sin detalles», «impecable» ni «buen estado» como dicho nuestro, ni un costo de reparación.
- Un efecto se muestra solo con muestra suficiente y como «se publican cerca de N % más baratos», nunca como lo que debería costar.
- Sigue el lint de `copy.py` y `copy.ts` (sin «vale», «precio real», «tasación»).
- Corto: el veredicto en una línea y hasta tres motivos.

## 6. Entregas

Tamaños: S hasta 1 día, M 2 a 3, L 4 a 6. Cada una en su rama y su PR; las que tocan el worker se despliegan de a una.

| # | Qué | Depende de | Migración | Tamaño |
|---|---|---|---|---|
| E0 | Dólar de hoy | — | Sí, solo la clave de configuración | M |
| E1 | Descripciones leídas en todo lo que se muestra | — | Sí, chica (tokens en el registro) | M |
| E2 | Medición de fotos (fuera de producción) | — | No | S |
| E3 | Bloque «¿Por qué a este precio?» para el comprador | E0, E1 | No | M |
| E4 | Comparación de un auto para agencias | E0, E1 | No | M |
| E5 | Fotos en producción | E2 | Solo configuración | M |

E0, E1 y E2 pueden ir en paralelo. E3 y E4 no comparten archivos.

### E0 · Dólar de hoy

- **Primero se mide, sin cambiar nada.** Una herramienta de solo lectura (`python -m tools.fx_report`) recalcula la referencia y la diferencia de los avisos con coincidencias convirtiendo todos los pesos al blue del día, y cuenta cuántas coincidencias cambian de nivel y cuántas oportunidades enviadas en 14 días no lo habrían sido.
- **Después, un trabajo diario** que reexpresa `price_usd` de los avisos activos en pesos al blue del día, antes del re-score de las 04:00, detrás de `app_config.fx_restate` (apagado al nacer). Un solo lugar corrige a todos los lectores.
- Por qué no rompe lo demás: las bajas de precio ya se comparan en la moneda del aviso (`price_drop_pct`), y la ingesta conserva el `price_usd` guardado mientras el precio en pesos no cambie, así que respeta el valor reexpresado. La historia queda en `listing_snapshots`, que guarda el cambio usado en cada lectura.
- Vuelta atrás: apagar la clave y restaurar `price_usd` desde el último snapshot de cada aviso.
- Cómo sabemos que funcionó: la diferencia entre la mediana guardada y la del día baja de 3,5–8 % a menos de 1 %.

### E1 · Descripciones leídas en todo lo que se muestra

- La cola de lectura pasa a tener prioridades: autos de agencias adheridas y sus parecidos; avisos en búsquedas vivas, lo nuevo primero; el resto de los parecidos.
- El tope sube de 50 a un valor que cubra las altas (propuesto 1.500 por día). La carga inicial de unas 12.000 va por la Batch API, a mitad de precio.
- `description_facts` v3 con `defects` y `gnc`. Subir la versión obliga a releer lo ya leído (1.748 avisos).
- El registro de corridas guarda tokens de entrada y salida, para tener el costo medido y no estimado.
- Cómo sabemos que funcionó: lectura en búsquedas vivas de 3,7 % a 90 % o más; costo real por cada mil.

### E2 · Medición de fotos

Mismo método que docs/COLOR.md, sin tocar producción:

- 300 avisos: 100 con daño declarado y ubicación, 100 que dicen «impecable» y 100 al azar.
- La verdad es lo declarado más una etiqueta a mano mirando las fotos grandes.
- Dos variantes: las 10 fotos a 512×384 como hoy, y en detalle alto.
- Se mide por campo: partes fotografiadas, kilometraje del tablero, patente leída, daño visible. Y el costo por cada mil.
- Entra a producción lo que acierte 90 % o más. Para «se ve un daño» importa sobre todo no inventarlo.
- Costo de la medición: menos de US$ 1.

### E3 · Bloque del comprador

- Función pura que arma el veredicto y hasta tres motivos a partir de `price_ref`, `description_facts`, `_photos` y los efectos de §5.3, con pruebas por caso (con motivo, sin motivo, sin descripción, precio parcial).
- Ficha, tarjeta y alerta por email. Reemplaza «Qué puede influir en el precio»; «Según el vendedor» queda.
- Eventos `price_why_viewed` y `price_why_expanded`.
- Cómo sabemos que funcionó: en oportunidades, al menos uno de cada cuatro bloques con un motivo (lo que da hoy el texto); salidas al portal y pagos de quienes lo vieron contra quienes no; revisión a mano de 50 bloques por semana con cero afirmaciones sin cita.

### E4 · Comparación para agencias

- **E4a, para usar ya:** una herramienta que arma la comparación de un auto a pedido (`python -m tools.compare_car <aviso>`): parecidos al dólar de hoy y lectura en el momento de la descripción del auto y de sus parecidos. Son 20 a 40 lecturas por comparación, centavos. Le sirve a Juan para los primeros mensajes a mano sin esperar el resto. Es de solo lectura salvo las lecturas de IA.
- **E4b:** la misma comparación en el panel de stock (amplía el «Por qué» actual con el estado) y en `/admin/prospeccion`.
- **E4c:** el tipo de mensaje «un auto de tu stock» en el prospector, con su regla en el revisor.
- Cómo sabemos que funcionó: lo que ya propone el plan comercial, los próximos 20 contactos contra los últimos 20 (cuántas repiten «no somos compradores» y cuántas aceptan probar una unidad).

### E5 · Fotos en producción

- La llamada de color pasa a devolver también lo que aprobó E2. No suma descargas: son las mismas fotos.
- El kilometraje del tablero que no coincide con el aviso entra como señal de riesgo, con la foto citada.
- La huella de patente, si Juan la aprueba, alimenta la unión de publicaciones del mismo auto.

## 7. Qué no entra

- La historia del auto completa (unir republicaciones, días reales en venta). Este diseño deja lista la huella de patente; el resto es su propio diseño.
- Transferencias del Registro Automotor, el pedido de 30 días del comprador y su casilla «acepto propuestas de agencias», y el costo de tener el auto.
- Que el estado cambie el puntaje o el nivel.
- Estimar costos de reparación.

## 8. Riesgos

- **El vendedor no declara.** Tres de cada cuatro oportunidades no traen motivo en el texto, y las fotos no muestran detalles chicos. El bloque va a decir «el aviso no dice por qué» muchas veces; tiene que estar bien resuelto.
- **La IA ve lo que no hay.** Un reflejo puede parecer un bollo. Por eso E2 exige 90 % y «daño visible» cita la foto.
- **Relación no es causa.** Los efectos se dicen como «se publican cerca de N % más baratos».
- **El día del cambio de dólar** muchas coincidencias cambian de nivel. Se mide antes y se hace con Juan presente.
- **Patentes.** Son un dato sensible aunque estén a la vista: solo huella, nunca mostrada, y texto de privacidad antes de prenderla.
- **Fotos de Facebook.** Hoy sus servidores están permitidos solo para el color; usarlas para el estado es otra decisión.
- **Costo.** Es bajo pero sube con el tope: queda el tope diario como seguro y el costo medido en el registro.

## 9. Decisiones para Juan

1. **Orden.** Recomiendo E0 y E4a primero: son lo que necesita el primer mensaje a una agencia. ¿De acuerdo?
2. **Tope de lecturas de descripción:** de 50 a 1.500 por día, menos de US$ 0,50 diarios estimados, más US$ 2,5 a 5 por la carga inicial.
3. **Quién ve el bloque del comprador.** Recomiendo que lo vean todos, también en la prueba: es lo que genera confianza, y el límite de la prueba sigue siendo la cantidad de resultados. La alternativa es mostrarlo tapado fuera de los planes pagos, como el margen.
4. **Fotos de Facebook** para leer el estado, igual que hoy para el color.
5. **Huella de patente** para reconocer el mismo auto entre avisos.
6. **Prospección:** que el primer mensaje hable de un auto del stock, con el cambio de regla en el revisor.
7. **Cambio de dólar:** OK para medir (solo lectura) y, con el resultado a la vista, para prender el trabajo diario.

## 10. Anexo: casos usados en §4.3

Avisos de Mercado Libre vistos el 27/11 (ids internos): 107807, 108760, 109945 y 110409. No se guardaron fotos ni se copian acá vendedores ni patentes.
