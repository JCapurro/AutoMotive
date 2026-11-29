# Dólar de hoy: medir antes de corregir

`listings.price_usd` de un aviso en pesos queda al blue del día en que se vio el precio, y la ingesta lo conserva mientras el precio en pesos no cambie (`worker/pipeline/ingest.py`). El blue subió cerca de 10 % en dos meses, así que las medianas de «parecidos» mezclan conversiones de días distintos y quedan infladas. Diseño: `docs/superpowers/specs/2026-11-27-por-que-a-este-precio-design.md`, §4.5 y entrega E0.

La primera parte (`tools.fx_report`) **solo mide**: no cambia ninguna fila. La segunda, más abajo, reconvierte.

## Qué mide

`python -m tools.fx_report` toma una muestra de coincidencias de búsquedas con acceso vigente y rearma la referencia de precio dos veces, con los parecidos de hoy (`comparable_listings()`) y la misma cascada que `comparables()` (trim + transmisión, transmisión, modelo; piso del 35 % del p75):

1. **Paridad.** Dos comparaciones, y solo la primera tiene umbral:
   - **Del cálculo (la que manda).** La referencia rearmada con el `price_usd` guardado se compara con `public.comparables()` ejecutada en la misma transacción para cada aviso de la muestra: mediana, n, `level_used` y `diff_pct`. Tiene que dar cerca de 100 %. Si da menos del 95 %, el informe lo dice en la primera línea (sin paridad el resto no se puede creer) y muestra hasta cinco diferencias con sus valores para depurar.
   - **Deriva (informativa, sin umbral).** `comparables()` de ahora contra el `matches.price_ref` guardado, con la mediana de horas desde el último puntaje. Mide cuánto se movió el conjunto de parecidos; no invalida el informe. También se recalcula el nivel con el puntaje del worker (`intelligence.engine.assess`) y la referencia guardada, contra `matches.level` (fidelidad del puntaje).
2. **Con el dólar de hoy.** La misma cuenta con el aviso y sus parecidos convertidos al último blue guardado (`db/repos/fx.py`, `latest_stored`; función pura `intelligence/fx_today.py`). Informa la distribución del cambio de `diff_pct` (positivo = más barato que la mediana), cuántas coincidencias cambian de nivel y en qué dirección, y cuántas cruzan el umbral de `app_config.opportunity_gate` (se aplica aunque esté apagado, para medir).
3. **Por modelo.** Los 20 modelos con más avisos activos: mediana guardada contra mediana al dólar de hoy, y lo mismo para las referencias de la muestra.
4. **Oportunidades avisadas** (`sent` y `digest`, por separado y en total) en los últimos `--since-days`. Una tabla con dos filas, «siguen en nivel `high`» (lo que hoy se avisa) y «`high` y además cumplen el umbral» (15 % sobre 10), y dos columnas: dólar guardado con los parecidos de hoy, y dólar de hoy. Aparte, cuántas ya no son `high` ni siquiera con el dólar guardado: eso es deriva de los parecidos, no efecto del dólar. Usa los parecidos de hoy, no los de aquel día.

## Cómo se corre

Desde `worker/`, con `DATABASE_URL` en el `.env`:

```
python -m tools.fx_report                        # 2000 coincidencias, 14 días
python -m tools.fx_report --sample 500 --model "Toyota Corolla"
python -m tools.fx_report --since-days 7 --json --out dolar.json
```

Opciones: `--sample N` (por defecto 2000), `--model "Marca Modelo"`, `--since-days N` (14), `--seed` (la muestra es al azar pero repetible), `--json`, `--out ARCHIVO`.

## Es de solo lectura

Una sola transacción `READ ONLY` con `statement_timeout` de 300 s: no escribe nada y se puede correr contra producción. El informe no reexpresa ningún `price_usd`; eso es la reconversión de más abajo.

## Límites

- El nivel se recalcula con `matches.updated_at` como instante (la recencia entra al puntaje). Los cambios de nivel comparan dos recálculos con el mismo instante, así que ese ruido se cancela; la fidelidad contra el nivel guardado se informa aparte.
- El filtro de presupuesto de la búsqueda sigue con el `price_usd` guardado en las dos variantes: lo que cambia es la referencia, no qué avisos coinciden.
- Con pocas coincidencias de un modelo (`--model`) los porcentajes son ruidosos.

# Reconversión: el dólar al momento

Medido el problema (98,9 % de paridad, la referencia guardada ~5,4 % arriba, 1 de cada 5 coincidencias cambia de nivel), la segunda parte lo corrige. Es simple: el `price_usd` de un aviso en pesos es siempre el precio en pesos dividido por el blue más reciente.

## Qué hace

Detrás de `app_config.fx_restate` (nace apagado), una pasada del worker (`pipeline/fx_restate.py`, al lado de la de color en `pipeline/scheduler.py`) cada `refresh_minutes`:

1. **Cotización al día.** Vuelve a pedir el blue a `dolarapi.com` y, si cambió, actualiza la fila de hoy de `fx_rates` (`rate`, `source`, `fetched_at`). La ingesta ya lee esa fila, así que los avisos nuevos salen con el último valor. Si la API falla, o contesta con el oficial en vez del blue, queda la que estaba.
2. **Reconversión.** Si la cotización de hoy se movió al menos `min_change_pct` % (0,5) respecto de la última aplicada **y** pasaron al menos `min_hours` (20) desde esa aplicación, o se movió `urgent_change_pct` % (2) sin esperar, un `UPDATE` por lote de 2.000 ids pone `price_usd = round(price / cotización, 2)` en los avisos en pesos con precio mayor a 0 que están activos o se vieron en los últimos `window_days` (45: `comparables()` mira 30 días e incluye avisos terminados; los activos entran siempre, porque se siguen mostrando y puntuando aunque hace tiempo que no se vean: hoy son unos 870). Solo toca las filas cuyo valor cambia. La primera vez, sin aplicación previa, reconvierte. Cada lote es una transacción corta con `lock_timeout` de 5 s, para no frenar la ingesta; si uno se pasa del tiempo, la pasada termina y se repite en la siguiente.
3. No genera snapshot, evento ni notificación, y no dispara un re-puntaje: el de las 04:00 ya lee los valores nuevos y las coincidencias nuevas también.

La última cotización aplicada se guarda en la tabla `fx_restate_state` (una sola fila: cotización, cuándo, cuántas filas). Va en una tabla propia y no en una fila de `app_config` porque `/admin/config` lista y deja editar todas las filas de `app_config`, y esta la escribe el worker en cada pasada.

El redondeo es el de la ingesta (`round(precio / cotización, 2)`); Postgres redondea el cociente en `numeric` y Python en `float`, y solo difieren en un cociente a 1e-15 de un empate.

## Por qué no se reconvierte seguido

El heap de `listings` pesa unos 330 MB (3 KB por fila) y una reconversión reescribe casi todas las filas en pesos (hoy 77.355 de 78.957 en alcance): del orden de 150 a 250 MB de filas nuevas y otro tanto de WAL, en un disco de 8 GB. Una por día está bien; varias por día no. Además las coincidencias se re-puntúan una vez por día (04:00), así que reconvertir de más no cambia lo que ve el usuario. Por eso la cotización se refresca cada `refresh_minutes` (es una sola fila y los avisos nuevos ya salen con ella), pero la reconversión espera `min_hours` (20) desde la anterior, salvo un salto de `urgent_change_pct` (2 %).

## Cómo se prende

La migración `supabase/migrations/20270117120100_fx_restate.sql` siembra `app_config.fx_restate = {"enabled": false, "refresh_minutes": 60, "min_change_pct": 0.5, "min_hours": 20, "urgent_change_pct": 2, "window_days": 45}` y crea `fx_restate_state`. Se prende en `/admin/config` con `enabled` en `true` (solo corre con un `true` explícito). Antes de prenderlo conviene correr `python -m tools.fx_restate --dry-run`: dice cuántos avisos cambiaría una reconversión ahora, sin escribir.

## Cómo se vuelve atrás

1. Apagar `fx_restate.enabled` (deja de reconvertir; lo ya convertido queda).
2. `python -m tools.fx_restate --restore` devuelve cada aviso en pesos al `price_usd` de su último snapshot de precio (`change_kind` `new` o `price`, con el mismo precio y moneda que el aviso): el valor al dólar del día en que se vio el precio, que es el comportamiento anterior. No sirve cualquier snapshot: los de fotos o descripción (unos 4.600 por día) copian el `price_usd` del aviso, así que tras la reconversión traen el valor reconvertido. Con `--dry-run` solo cuenta e informa cuántos avisos no tienen de dónde restaurarse (quedan como están). Se niega a correr con `enabled` en `true`, olvida la última cotización aplicada (prender de nuevo reconvierte). `--window-days N` cambia el alcance.

## Qué no cambia (revisado en el código)

- **Bajas de precio.** `price_drop_pct` compara el precio en la moneda del aviso: una reconversión no toca el precio en pesos, así que no crea ninguna baja. Los eventos de baja de la ingesta solo nacen cuando cambia el precio publicado.
- **Ingesta.** Mientras el precio en pesos no cambia, `merge()` conserva el `price_usd` guardado, que ahora es el reconvertido; no lo pisa con uno viejo. Si el precio cambia, el nuevo `price_usd` sale con la cotización de hoy. La cotización que se deriva de `price / price_usd` (snapshots, `fx_rate`, costo total) pasa a ser la reconvertida.
- **Republicados y duplicados** (`find_repost_of`, `find_reappeared`, `intelligence/duplicates.py`, `db/repos/duplicates.py`). Comparan en la moneda del aviso cuando coincide, y en USD con tolerancia cuando no. Ahí la reconversión mejora: un aviso nuevo se convertía con la cotización de hoy y se comparaba con uno guardado con una vieja. Un par justo en el borde de la tolerancia puede pasar de un lado al otro (hacia el valor correcto). Los pares de duplicados ya guardados no se recalculan hasta su próxima pasada.
- `listing_snapshots` conserva la cotización de cada lectura (`fx_rate`): la historia no se reescribe.
