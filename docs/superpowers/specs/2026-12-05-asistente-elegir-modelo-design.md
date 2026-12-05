# Asistente «¿No sabés qué auto?» — diseño

Fecha: 2026-12-05 · Estado: borrador para Juan

## Para qué

Hoy toda la plataforma empieza por «¿qué modelo?». El que todavía no sabe se va.
El asistente le hace 5 preguntas y le devuelve 3 a 5 modelos que le alcanzan con su plata
y que no le van a dar disgustos. Cada modelo termina en una búsqueda normal: el
asistente es una puerta de entrada, no un producto aparte.

## Las 5 preguntas

Una por pantalla, con botones grandes (en el celular se responde con el pulgar). La zona no se
pregunta: sale de la ubicación que ya usamos.

1. **¿Cuánto querés gastar?** Un rango en pesos o dólares. Es la única obligatoria.
2. **¿Para qué lo vas a usar?** Ciudad · Ruta · Las dos · Trabajo o carga.
3. **¿Cuántos viajan casi siempre?** 1 o 2 · 3 o 4 · 5 o más.
4. **¿Caja?** Manual · Automática · Me da igual.
5. **¿Qué es lo que más te importa?** (hasta 2) Que no pierda valor · Que se venda rápido ·
   Mantenimiento barato · Que gaste poco · Espacio y comodidad.

## De dónde sale la respuesta (datos medidos en producción el 05/12)

| Dato | Fuente | Cobertura |
|---|---|---|
| Precio por modelo, año y zona | `market_stats` (semanal, solo confirmados) | 173 modelos con mediana en las últimas 3 semanas; 122 entre USD 8.000 y 20.000 |
| Cuánto valor pierde por año | Pendiente entre bandas de año de `market_stats` | 123 modelos con 3 o más bandas |
| Qué tan rápido se vende | `market_stats.median_days_to_gone` | **Solo 42 modelos**: se muestra cuando existe y no se usa para descartar |
| Cuántos hay a la venta | `market_stats.active_count` por zona | Todos |
| Carrocería, caja, combustible, correa o cadena | `vehicle_catalog` | Todos |
| Consumo, plazas y tamaño | **No existe** | Hay que cargarlo (ver «Lo que falta») |

## Cómo elige

1. **Filtra**: modelos con alguna banda de año cuya mediana entra en el presupuesto en la zona
   (si en la zona hay pocos, usa el país y lo dice), con oferta mínima (≥ 5 a la venta), y
   con la caja pedida. Uso y plazas definen las carrocerías: ciudad + 1–2 → hatchback o sedán;
   5 o más → SUV, rural o monovolumen; trabajo → pickup o utilitario.
2. **Ordena** con un puntaje simple, pesado por la pregunta 5:
   - no pierde valor → menor caída de precio por año;
   - se vende rápido → menos días hasta venderse (si hay dato);
   - mantenimiento barato → cadena en vez de correa y muchos a la venta (más repuestos y talleres);
   - gasta poco / espacio → atributos nuevos de consumo y tamaño;
   - siempre suma la oferta en la zona: más autos, más chances de encontrar uno bueno.
3. **Muestra** de 3 a 5 modelos con el año más nuevo que le alcanza, el precio que se pide de
   verdad, una línea de por qué en positivo («Pierde poco valor por año y hay 140 a la venta
   cerca tuyo») y un botón **«Buscar este»** que arma la búsqueda (modelo + años + precio
   máximo) en el formulario de siempre.

Sin IA en la versión 1: reglas fijas, baratas y que se pueden testear. Más adelante: un campo libre
del tipo «contame qué buscás» que se traduce a las mismas 5 respuestas.

## Dónde vive

- Página pública `/elegir`, sin cuenta. Entra desde la portada («¿No sabés qué modelo? Te ayudo»)
  y desde el formulario de búsqueda, al lado de «Modelo».
- Interruptor `app_config.model_finder` apagado al nacer.
- Eventos: arranca, responde cada pregunta, ve resultados, toca «Buscar este», crea la búsqueda.
- Se mide: cuántos terminan, cuántos crean una búsqueda y si pagan más o menos que los que
  llegan con el modelo elegido.

## Lo que falta

- **Atributos por modelo** (plazas, tamaño, consumo aproximado) para los ~173 modelos con precio:
  una tabla nueva (`model_traits`: plazas, largo o segmento, consumo mixto aproximado en l/100 km,
  fuente y fecha) cargada con IA y revisada a mano. Es el primer paso: sin eso no hay
  «Que gaste poco» ni «Espacio», y la versión 1 sale con las 5 opciones.
- **Más días hasta venderse**: hoy son 42 modelos; crece solo con las semanas.

## Decisiones de Juan

1. **Decidido (Juan, 05/12): sale con las 5 opciones.** Los atributos de consumo, plazas y
   tamaño se cargan antes de prender `/elegir`.
2. Plan gratis: 1 búsqueda (`plan_limits.free.max_profiles = 1`); el Pase tiene 3. Si el
   asistente recomienda 3 modelos, ¿el gratis elige uno y se le ofrece el Pase para seguir los
   tres («Seguí los 3 a la vez»), o le dejamos seguir los tres gratis?
