# Oferta en el momento

Diseño: [2026-11-29-oferta-en-el-momento-design.md](superpowers/specs/2026-11-29-oferta-en-el-momento-design.md) (aprobado por Juan el 29/11/2026). Capturas para aprobar los textos: [capturas-oferta-en-el-momento/](capturas-oferta-en-el-momento/README.md).

La oferta del pase de 7 días aparece después de que la persona recibió una alerta, en tres piezas. Cada una tiene su interruptor en `app_config.in_moment_offer` y se prende y se mide sola. **La migración las deja las tres apagadas: con todo apagado nada cambia.** El cartel y el mail de las 50 publicaciones quedan como están.

```json
{"email": false, "interstitial": false, "detail_card": false}
```

Quién la recibe lo decide `public.in_moment_offer(user, piece)` ([migración 20270118120000](../supabase/migrations/20270118120000_in_moment_offer.sql), prueba [in_moment_offer_test.sql](../supabase/tests/in_moment_offer_test.sql)):

- el interruptor de esa pieza prendido;
- cuenta en plan gratis (en la prueba o sin plan): un pase, Pro o un admin no la ven nunca;
- el precio sale de `app_config.pro_offer.pass_7` (si no es un monto en pesos usable, no se muestra nada);
- `email`: desde la 2.ª alerta mandada por email a la cuenta;
- `detail_card`: una vez por día (hora de Argentina) y por cuenta.

Solo la llaman el worker y el servidor de la web (service role).

## Qué cambia con cada interruptor prendido

| Interruptor | Qué cambia | Dónde |
|---|---|---|
| `email` | En los mails de alerta `new_match` y `opportunity`, debajo del botón «Ver auto en Ese Auto»: «Con el pase de 7 días te seguimos avisando de los nuevos.» y el botón «Activar por $5.000». Se decide al enviar (`dispatch.email_offer`) y queda guardado en `notifications.payload.in_moment_offer`. Telegram, la bandeja web, las bajas de precio y el resumen diario no cambian. | `worker/notifications/dispatch.py`, `templates.py`, `email_html.py` |
| `interstitial` | El clic en «Ver auto» de una cuenta solo-email **sin sesión** ya no va directo al portal: muestra una página pública liviana con la foto, el auto, el precio y el veredicto del mail, y dos botones: «Ver en <fuente>» y «Seguir recibiendo con el pase». No muestra nada de la cuenta (ni email, ni nombre de la búsqueda): una alerta reenviada no expone nada. Los HEAD y las vistas previas de links siguen yendo al portal sin registrar nada. | `web/app/r/[notificationId]/route.ts`, `web/lib/in-moment-interstitial.ts` |
| `detail_card` | En la ficha a la que se llega desde una alerta (`/app/listings/<id>?n=`), arriba, una tarjeta (no pop-up): «Este lo encontramos para vos. Con el pase seguís recibiendo los nuevos.» con «Activar por $ 5.000» y una cruz. Una vez por día y por cuenta; cerrada, no vuelve hasta el día siguiente. | `web/components/app/in-moment-card.tsx` |

Los botones del pase llevan a la compra con código que ya existe ([PAGO_CON_CODIGO.md](PAGO_CON_CODIGO.md)): `/app/cuenta?next=/app/pro?plan=pass_7`. Sin sesión, el login le pide el código a la cuenta solo-email y sigue a Mercado Pago. Una cuenta con contraseña y sin plan llega a la página de planes con el pase de 7 días elegido.

## Cómo se mide

Eventos en `public.events`, todos con `props.piece` (`email` | `interstitial` | `detail_card`) y `notification_id`:

- `in_moment_offer_viewed`: el mail salió con la línea (lo escribe el worker al marcarlo enviado; las aperturas de mail no sirven, ver la memoria «aperturas de mail no son personas»), se mostró la página intermedia o se vio la tarjeta (esta vista es la que la limita a una por día);
- `in_moment_offer_clicked`: tocó el botón del pase (el del mail y el de la página intermedia pasan por `/r/<id>?to=pass&p=<pieza>`, que además registra `alert_clicked` con `to = 'pass'`; el de la tarjeta, desde la ficha);
- `in_moment_offer_dismissed`: cerró la tarjeta.

Después siguen los eventos del pago con código: `account_completed` (`method = 'code'`), `checkout_started`, `payment_confirmed`.

La salida al portal desde la página intermedia es `alert_clicked` con `to = 'listing'` del mismo `notification_id`; el clic que abrió la página queda como hoy (`to = 'detail'`). Para ver si B baja la salida al portal: entre las cuentas que vieron la página (`in_moment_offer_viewed`, `piece = 'interstitial'`), cuántas tienen después un `alert_clicked` con `to = 'listing'` de esa alerta, contra cuántas cuentas solo-email llegaban al portal antes.

## Cómo volver atrás

- Apagar una pieza: poner su clave en `false` en `app_config.in_moment_offer`. Efecto inmediato (la web lee `app_config` en cada pedido; el worker, en cada envío). Los botones de mails ya enviados siguen funcionando: `/r/<id>?to=pass` lleva a la compra con cualquier valor del interruptor.
- Sacar todo: `drop function public.in_moment_offer(uuid, text); delete from public.app_config where key = 'in_moment_offer';`. El worker y la web toman un error o una fila faltante como «apagado»: la alerta sale sin la línea, `/r` va al portal como antes y la ficha no muestra la tarjeta.

## Orden de despliegue

Da igual el orden. Sin la migración, el worker no agrega la línea (la lectura falla y la alerta sale igual) y la web ve el interruptor apagado. La migración se aplica con el procedimiento de siempre y con el OK de Juan; antes, mirar `max(version)` en producción.
