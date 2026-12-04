# Precios publicados en las guías

El bloque «¿Cuánto piden por un …?» de `/guias/<marca>/<modelo>` se enciende con
`app_config.guide_prices` y sale de `public.guide_price_table()` (solo
`comparables.confirm_sources`).

## Actualización diaria

La web calcula la tabla al regenerar la página (ISR, una hora) y, pasado ese
plazo, le sirve la copia vieja a la siguiente visita mientras regenera. En una
guía sin visitas esa copia puede tener días.

El worker (`worker/pipeline/guide_prices.py`) pide una vez por día, después de
las 07:00 (Argentina), todas las guías publicadas, de a una:

- vuelve a pedir las que no muestran la fecha de hoy;
- si una no muestra el bloque, pregunta a la base: sin datos está bien, con
  datos es un problema (la web oculta el bloque ante cualquier error);
- no escribe textos de guías ni configuración.

**Registro:** una fila por corrida en `guide_price_refresh_runs`.
**Avisos:** si alguna guía queda sin actualizar o la corrida falla, fila en
`pipeline_errors` (`stage = 'guide_prices'`) y un mensaje de Telegram al admin.
Si el worker está caído avisa el watchdog de siempre.

```sql
select finished_at, status, pages, with_block, without_data, problems
  from guide_price_refresh_runs order by finished_at desc limit 7;
```

**A mano** (en el VPS, desde `worker/`): `python -m tools.guide_prices`.
**Apagar:** `GUIDE_PRICES_REFRESH_HOUR=` en `.env` y reiniciar el worker.
**Orden de despliegue:** migración `20270202120000`, después el worker.
