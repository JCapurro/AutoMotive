# Ese Auto para agencias · backlog

Fecha: 15/12/2026. Complementa el [plan de agencias](PLAN_AGENCIAS_STOCK_Y_CANAL.md).

Estado: **propuesta, sin construir.** Ningún ítem se implementa ni se prende en producción sin el OK de Juan.

## De dónde sale

En la prospección del 15/12, Enrique (Automotores Mateos) contestó que la agencia no compite por precio. Lo que quieren es que el comprador vaya a la agencia a ver el auto, y ahí ofrecerle sus servicios: financiación propia, toma del usado, cuotas sin interés.

Juan quiere poder decirle a una agencia que en la ficha de su auto puede ofrecer esos servicios y que el comprador puede agendar una visita.

## Lo que hay hoy (main 1a7fdad)

- La ficha de un auto de agencia tiene el botón «Quiero que me contacten» (`web/components/app/dealer-contact.tsx`). Pide nombre, teléfono, un mensaje opcional y un consentimiento sin tildar. Guarda el pedido en `dealer_leads` y recién ahí muestra el WhatsApp de la agencia con un mensaje armado.
- La agencia ve los pedidos en `/agencia/consultas`.
- El perfil de la agencia (`/agencia/datos`, tabla `dealers`) guarda nombre, teléfono, WhatsApp, mail de contacto, dirección y links.
- No hay servicios, horarios ni turnos.
- El 27/11, `dealer_leads` tenía 0 filas: el camino del pedido nunca se probó de punta a punta en producción.

## Ítems

| ID | Qué | Resultado | Depende de | Tamaño |
|---|---|---|---|---|
| AG-01 | Servicios de la agencia en la ficha | La agencia marca qué ofrece y la ficha de cada auto suyo lo muestra | — | S–M |
| AG-02 | Agendar una visita desde la ficha | El comprador pide día y franja para ir a ver el auto, y la agencia confirma | AG-01 (horarios), prueba real de `dealer_leads` | M |

### AG-01 · Servicios de la agencia en la ficha

- En `/agencia/datos`, una lista fija para tildar:
  - financiación propia;
  - toma del usado;
  - cuotas sin interés con tarjeta;
  - garantía;
  - transferencia incluida.
- Un texto libre corto para aclarar algo, por ejemplo «hasta 50 % financiado».
- Los servicios se muestran en la ficha de cada auto de esa agencia, junto al botón de contacto, y en el mail de alerta cuando el auto es de agencia.
- En el formulario de contacto, el comprador puede tildar lo que le interesa (por ejemplo «quiero entregar mi usado»). El pedido le llega a la agencia con eso.
- Datos: columnas en `dealers` (`services text[]` con valores de una lista cerrada, `services_note text` con largo máximo) y en `dealer_leads` (`interests text[]`).
- El copy pasa el lint de `web/lib/copy.ts`. Ese Auto solo muestra lo que la agencia declara: no promete tasas ni montos.

### AG-02 · Agendar una visita desde la ficha

- En `/agencia/datos`, días y horarios de atención.
- En la ficha, junto a «Quiero que me contacten», aparece «Quiero ir a verlo». El comprador elige un día y una franja (mañana o tarde) dentro de los horarios de la agencia, y deja nombre, teléfono y consentimiento, igual que hoy.
- El pedido es un `dealer_lead` con tipo `visita` y la fecha pedida. Le llega a la agencia por mail y queda en `/agencia/consultas` con «Confirmar» o «Proponer otro horario». El comprador recibe la respuesta por mail.
- La primera versión es un pedido de turno, no un turno confirmado al instante: la agencia sigue en control de su agenda. No hay integración con calendarios.
- Una medida para la agencia: visitas pedidas, confirmadas y concretadas. La agencia marca «vino» o «no vino», y ese es el número que vende el plan.

## Antes de construir

1. Probar en producción el pedido de contacto actual, con una agencia real y un comprador real. Sin eso, AG-02 apila sobre algo sin probar.
2. Validar con 3 a 5 agencias (Enrique incluido) qué servicios tildarían y si pedirían turnos. Si contestan que prefieren que el comprador les escriba por WhatsApp, AG-02 baja de prioridad.
3. Revisar que el comprador vea el auto: en la prueba gratis cada búsqueda muestra 50 resultados, y el auto de una agencia puede quedar afuera aunque coincida con la búsqueda. El 27/11, de 8 pares (búsqueda viva, auto de agencia) revisados, 6 no estaban en lo que veía el comprador.
