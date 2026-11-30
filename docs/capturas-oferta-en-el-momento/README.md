# Capturas: oferta en el momento

Para que Juan apruebe los textos antes de cualquier push. Todas salen del stack local (Supabase local, `next dev` en el 3100 con un `.env.local` local); nada de producción. Auto de ejemplo: un Ford Ka SE 2020 de Kavak de la base local.

| Pieza | 375 px | Escritorio | Fuente |
|---|---|---|---|
| A. Mail de alerta (desde la 2.ª) | [a-mail-alerta-375.jpg](a-mail-alerta-375.jpg) | [a-mail-alerta-escritorio.jpg](a-mail-alerta-escritorio.jpg) | [a-mail-alerta.html](a-mail-alerta.html) y [a-mail-alerta.txt](a-mail-alerta.txt): el HTML y el texto que arma `templates.email` (el logo va embebido en lugar del adjunto `cid:`). El snapshot de los tests es [new_match_in_moment_offer.txt](../../worker/tests/snapshots/notifications/new_match_in_moment_offer.txt). |
| B. Página intermedia (solo-email, sin sesión) | [b-pagina-intermedia-375.jpg](b-pagina-intermedia-375.jpg) | [b-pagina-intermedia-escritorio.jpg](b-pagina-intermedia-escritorio.jpg) | [b-pagina-intermedia.html](b-pagina-intermedia.html): lo que devolvió `/r/981?to=detail` en el stack local. |
| C. Tarjeta en la ficha (`?n=`) | [c-tarjeta-ficha-375.jpg](c-tarjeta-ficha-375.jpg) | [c-tarjeta-ficha-escritorio.jpg](c-tarjeta-ficha-escritorio.jpg) | La ficha real en el stack local, con una cuenta de prueba local en prueba gratis. |

## Textos (borrador del diseño, para aprobar)

- **A.** «Con el pase de 7 días te seguimos avisando de los nuevos.» · botón «Activar por $5.000»
- **B.** botones «Ver en Kavak →» (la fuente de cada auto) y «Seguir recibiendo con el pase»; debajo, «7 días por $ 5.000, pago único. Te avisamos de cada auto nuevo.»
- **C.** «Este lo encontramos para vos. Con el pase seguís recibiendo los nuevos.» · botón «Activar por $ 5.000» · cruz para cerrar

El precio sale de `app_config.pro_offer.pass_7` y los días también. El mail escribe «$5.000» y la web «$ 5.000», como ya lo hacen hoy el resto de los mails y la página de planes.

Cambios respecto del borrador del diseño, para que Juan los vea: en C el botón dice el precio («Activar por $ 5.000» en vez de «Activar»), igual que en A; en B se agregó la línea del precio debajo del botón del pase, porque la página no lo decía en ningún otro lado.
