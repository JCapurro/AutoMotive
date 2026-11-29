# Oferta en el momento — diseño (borrador, 29/11/2026)

Estado: **aprobado por Juan el 29/11** — oferta desde que la persona abre una alerta (deja atrás
«solo a las 50» para este punto) y las tres piezas A + B + C, cada una con su interruptor apagado.
Los textos se aprueban viendo las pantallas renderizadas. No hay nada construido.

## Problema

- Los 6 pagos del mes ocurrieron **mientras la persona miraba autos**: 3 en los primeros 20
  minutos, 3 entre las horas 28 y 40, después de hacer clic en alertas. Nadie pagó después del fin
  de la prueba.
- Con la regla de «50 publicaciones» (22/11) el cartel de pago sale **solo al completar 50 y solo
  en la lista de resultados**. De 29 pruebas completas, 1 lo vio. 0 pagos desde entonces
  (`docs/INFORME_PRUEBA_50_2026-11-29.md`).
- El momento de más interés es el **clic en una alerta**, y hoy no lleva a ninguna oferta:
  - Cuenta solo-email sin sesión (≈ 90 % de las altas): `/r/<id>` la manda **directo al portal**
    (`app/r/[notificationId]/route.ts`, `signedOutEmailOnly`). Desde el 14/11: 126 clics, solo 56
    llegaron a nuestra ficha.
  - Los que llegan a la ficha (`/app/listings/<id>?n=`) no ven ninguna oferta: la ficha no tiene
    componente de planes. Vieron la oferta en los 30 min siguientes 7 de 189 clics.

## Propuesta: llevar la oferta a donde está la persona

Tres piezas, en orden de alcance. Todas solo para cuentas en prueba gratis o sin plan.

### A. Línea en el mail de alerta (alcanza a todos, incluso a los que no hacen clic)

Debajo del auto, una línea con lo que da el pase y un botón:

> Con el pase de 7 días te seguimos avisando de los nuevos. **Activar por $ 5.000**

- Solo desde la 2.ª alerta (la primera es para que vea que funciona).
- El botón lleva a la compra con código (ya existe para solo-email, PR #144).

### B. Página intermedia para el clic de solo-email (hoy van directo al portal)

En lugar de redirigir al portal, `/r/<id>` muestra una página liviana y pública: foto, título,
precio y el veredicto que ya va en el mail, con dos botones:

- **Ver en MercadoLibre** (o la fuente) — el destino que tienen hoy, a un toque.
- **Seguir recibiendo con el pase** — compra con código.

No muestra nada de la cuenta (es el aviso público y el texto del mail que ya recibió), así que una
alerta reenviada no expone nada. Pierde un toque hacia el portal: hay que medir que no baje el
clic de salida.

### C. Tarjeta en la ficha cuando se llega desde una alerta (`?n=`)

Arriba de la ficha, una tarjeta chica (no un pop-up):

> Este lo encontramos para vos. Con el pase seguís recibiendo los nuevos. **Activar**

Una vez por día y por cuenta; se cierra y no vuelve hasta el día siguiente.

## Qué cambia respecto de lo que decidió Juan el 20–22/11

Juan pidió que el aviso de pago salga **recién al completar las 50**, para que la persona vea antes
que las alertas funcionan. Esta propuesta lo adelanta, pero manteniendo esa idea: solo aparece
**después** de que la persona recibió una alerta y la abrió (A desde la 2.ª alerta, B y C al abrir
una). El cartel de las 50 y el mail de las 50 quedan como están.

## Cómo se mide

Interruptor nuevo en `app_config` (`in_moment_offer`: `{"email": bool, "interstitial": bool,
"detail_card": bool}`), apagado por defecto, cada pieza por separado. Comparar 14 días contra las
pruebas del 22/11 en adelante:

- pagos por prueba terminada (hoy 0 de 91);
- vista de la oferta por prueba (hoy 1 de 91);
- clics de salida al portal desde las alertas (no deberían bajar con B).

## Por decidir

1. ¿Se adelanta la oferta al primer clic en una alerta (rompe la regla de «solo a las 50»)?
2. ¿Cuáles de las tres piezas? Recomiendo **A + B** primero (son las que llegan al 90 % solo-email);
   C es chica y puede ir junta.
3. Textos: los de arriba son borrador; se muestran renderizados antes de aprobar.
