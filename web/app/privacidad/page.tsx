import type { Metadata } from "next";
import Link from "next/link";

import { Contact, LegalPage } from "@/components/legal-page";
import { ConsentSettings } from "@/components/meta-pixel";
import { webConfig } from "@/lib/config";
import { DEALER_CONTACT_PRIVACY_LINE } from "@/lib/dealer-contact";
import { channelOn } from "@/lib/dealer-program";
import { contactEmail } from "@/lib/env";
import { SELL_INTENT_PRIVACY_LINE } from "@/lib/sell-intent";
import { sharePreview } from "@/lib/share-preview";

export const metadata: Metadata = { title: "Política de privacidad", ...sharePreview({ title: "Política de privacidad", path: "/privacidad" }) };
// PAR-05, Prueba B: one line depends on app_config.sell_intent.agencies_contact.
export const dynamic = "force-dynamic";

// F7, punto 7 (Ley 25.326). A first version for the pilot: have it reviewed
// before a public launch.
export default async function PrivacyPage() {
  // The agencies line (approved by Juan, 03/11) shows only with the same flag as the checkbox.
  const { sellIntent, dealerProgram } = await webConfig();
  // Agencias: the «Quiero que me contacten» line, only with the sales channel on (Juan approves it before turning it on).
  const dealerChannel = dealerProgram ? channelOn(dealerProgram) : false;
  return (
    // The server events to Meta, X and GA4 (hashed email and mobile to Meta) were approved by Juan on 10/12: the date moves with them.
    <LegalPage title="Política de privacidad" updated="10 de diciembre de 2026">
      <p>
        Ese Auto es un servicio en etapa de piloto que monitorea publicaciones de autos usados y te avisa cuando
        aparece una que coincide con tu búsqueda. Esta política explica qué datos tuyos usamos, para qué y cómo
        podés ejercer tus derechos.
      </p>

      <h2>Qué datos usamos</h2>
      <ul>
        <li>
          <strong>Tu email</strong>. Para la búsqueda gratis te pedimos solo tu email, sin contraseña ni
          confirmación. Lo usamos para mandarte las alertas de tu búsqueda y los avisos sobre tu prueba gratis y tu
          plan (por ejemplo, cuando termina la prueba, o cuántos autos nuevos aparecieron para tu búsqueda en las 3
          semanas después de que venció). Para volver a entrar desde otro dispositivo te mandamos un código a ese
          email. Para contratar un plan te pedimos crear una cuenta: confirmar tu email y elegir una contraseña.
          También te escribimos para confirmar el registro o recuperar la contraseña. Las alertas y los avisos
          traen un link para dejar de recibirlos.
        </li>
        <li>
          <strong>Tus búsquedas</strong>: vehículo, filtros, preferencias y un punto de referencia para el radio de
          búsqueda: una zona o ciudad que elijas, una zona aproximada estimada a partir de tu conexión por nuestro
          proveedor de alojamiento (Vercel), o, si nos das permiso, la ubicación de tu dispositivo al crear la
          búsqueda. Podés cambiar la zona antes de guardar. Las coordenadas del dispositivo y de la zona aproximada
          se redondean a alrededor de 1 km. No guardamos tu dirección IP para obtener esta zona ni seguimos tu ubicación después.
        </li>
        <li>
          <strong>Cómo usás el servicio</strong>: publicaciones que abrís, guardás o descartás (y el motivo), estados
          como «contacté» o «compré», clics en las alertas, si abriste nuestros emails (cada email trae una imagen
          de 1 píxel que lo marca abierto cuando se cargan las imágenes) y respuestas a encuestas. Lo usamos para
          mejorar las alertas y medir si el servicio es útil.
        </li>
        <li>
          <strong>Tu celular, si nos lo dejás</strong>: es opcional. Lo usamos solo para contactarte, si hace falta, sobre
          tus búsquedas o tu cuenta. No se lo pasamos a nadie, salvo a una agencia si pedís que te contacte por un auto, y a Meta cifrado para
          medir anuncios si no rechazaste las cookies de medición (ver Con quién se comparten). Lo cambiás o lo borrás
          cuando quieras desde Mis datos.
        </li>
        {dealerChannel ? (
          <li data-testid="privacy-dealer-contact">
            <strong>Si le pedís a una agencia que te contacte</strong>. {DEALER_CONTACT_PRIVACY_LINE}
          </li>
        ) : null}
        {sellIntent.agenciesContact ? (
          <li data-testid="privacy-sell-intent">
            <strong>Si tenés que vender tu auto</strong>. {SELL_INTENT_PRIVACY_LINE}
          </li>
        ) : null}
        <li>
          <strong>Lo que escribís en el modo asistido</strong>, para convertirlo en filtros que después revisás.
        </li>
        <li>
          <strong>Un identificador cifrado de tu IP</strong>: cuando dejás tu email para crear una búsqueda o pedís
          un código para entrar, guardamos un identificador cifrado (un hash) de tu dirección IP para prevenir abusos,
          como crear muchas búsquedas o pedir muchos códigos desde la misma conexión. Lo borramos a los 2 días como
          máximo y no guardamos la IP en sí.
        </li>
        <li>
          <strong>Para que la prueba gratis sea una por persona</strong>: cuando creás tu cuenta guardamos, junto a ella,
          tu email en su forma única (sin puntos ni lo que va después de «+», en los proveedores que los ignoran), el
          identificador cifrado de tu IP y un identificador cifrado de tu navegador (ver Cookies). Los usamos solo para
          detectar pruebas repetidas, y se borran cuando borrás tu cuenta.
        </li>
      </ul>
      <p>
        Las publicaciones de autos que mostramos son públicas y vienen de otros sitios; no forman parte de tus datos.
      </p>

      <h2>Si te llegan emails que no pediste</h2>
      <p>
        Para la búsqueda gratis no te pedimos confirmar el email antes de mandarte alertas (no hay doble opt-in).
        Por eso cada alerta y cada aviso de la prueba o del plan trae al pie un link para dejar de recibirlos. Si
        alguien escribió tu dirección y te llegan emails de Ese Auto que no pediste, tocá ese link y confirmá con
        un clic: no te mandamos más, sin que tengas que entrar ni tener contraseña. Si además querés que borremos
        esa búsqueda y tu email, escribinos a <Contact email={contactEmail} />.
      </p>

      <h2>Para qué</h2>
      <p>
        Para prestarte el servicio: buscar, avisarte, mostrarte los resultados y mejorar cómo los priorizamos. Y
        para medir los anuncios con los que te llegamos (ver Cookies). No vendemos tus datos, no mostramos publicidad
        dentro del sitio y nunca contactamos a un vendedor en tu nombre.
      </p>

      <h2>Con quién se comparten</h2>
      <ul>
        <li>Mercado Pago procesa los cobros. Recibe el email indicado y una referencia de la contratación. Guardamos importes, fechas, estado e identificadores del pago para verificar tu acceso; no guardamos números de tarjeta ni códigos de seguridad.</li>
        <li>Supabase, donde guardamos la base de datos y las cuentas (tu email, tus búsquedas y tu historial).</li>
        <li>Vercel, que aloja el sitio: procesa tus visitas, incluida tu dirección IP, para servir las páginas.</li>
        <li>Resend, que envía los emails (tu dirección y el contenido de la alerta).</li>
        <li>Google, si elegís «Continuar con Google» para entrar: nos comparte tu email y los datos básicos de tu perfil.</li>
        <li>
          Meta (Facebook e Instagram), salvo que rechaces las cookies de medición: las páginas que visitás acá y las acciones que
          medimos (ver Cookies), también desde nuestro servidor (por ejemplo, cuando volvés, tocás una alerta o termina tu
          prueba). Para que Meta reconozca esas acciones le mandamos tu email y tu celular cifrados con un hash
          irreversible, tu dirección IP y tu navegador. Nunca el contenido de tus búsquedas.
        </li>
        <li>
          X (Twitter), salvo que rechaces las cookies de medición: las páginas que visitás acá y, desde nuestro servidor,
          cuándo creás tu cuenta, tu primera búsqueda, los pagos aprobados y cuándo volvés a usar el sitio (ver un auto,
          editar una búsqueda, tocar una alerta o un email, dejar tu celular, contactar a un vendedor), con tu dirección IP, tu navegador y el
          identificador del anuncio de X por el que llegaste. Sin tu email, tu teléfono ni el contenido de tus búsquedas.
        </li>
        <li>
          Google Analytics 4, salvo que rechaces las cookies de medición: páginas visitadas y eventos de uso como búsquedas,
          favoritos y contratación, sin el texto ni los filtros de tus búsquedas. Algunas de esas acciones (volver, tocar
          una alerta o un email, entre otras) también le llegan desde nuestro servidor, con el mismo identificador de
          Google Analytics que usa el sitio, sin tu email ni tu teléfono.
        </li>
        <li>Microsoft Clarity, salvo que rechaces las cookies de medición: mapas de calor y grabaciones de las interacciones con el sitio para detectar dificultades de uso. El contenido de los campos de los formularios se oculta en las grabaciones.</li>
        <li>
          OpenAI, que interpreta el texto del modo asistido. Recibe ese texto y las opciones del catálogo necesarias
          para convertirlo en filtros, sin tu email ni los identificadores de tu cuenta.
        </li>
      </ul>

      <h2>Cuánto tiempo</h2>
      <p>
        Mientras tengas la cuenta, también la que se crea con solo tu email al crear una búsqueda. Si la borrás,
        eliminamos tu email, tus búsquedas, alertas y todo tu historial; solo queda un registro anónimo de que una
        cuenta se dio de baja. El identificador cifrado de tu IP se borra a los 2 días como máximo.
      </p>

      <h2 id="cookies">Cookies</h2>
      <p>
        Usamos cookies propias para mantener tu sesión iniciada y, cuando creás tu cuenta, una que identifica a tu
        navegador para que la prueba gratis sea una por persona (dura 2 años y solo la lee nuestro servidor). Si empezás una búsqueda desde una guía o desde «¿No sabés qué
        modelo?», otra recuerda durante un día de cuál viniste, para saber qué páginas sirven. Además usamos cookies de medición, en una sola
        categoría que se acepta o se rechaza junta en el aviso de cookies. Salvo que las rechaces, usamos
        Google Analytics 4 para medir visitas y acciones de uso, y el Pixel de Meta (Facebook e Instagram) para medir si nuestros anuncios
        funcionan: registra las páginas que visitás acá y acciones como dejar tu email para crear una búsqueda,
        crear una cuenta, guardar una búsqueda o una publicación, o iniciar la contratación de un plan. Google Analytics no recibe el texto ni los filtros de tus búsquedas. Cuando un pago se aprueba, se lo informamos
        a Meta desde nuestro servidor con el plan, el importe, un identificador cifrado de tu cuenta, tu dirección IP,
        tu navegador y los identificadores de esas cookies. También le contamos desde nuestro servidor otras acciones,
        como cuando volvés, tocás una alerta o termina tu prueba, con tu email y tu celular cifrados (ver Con quién se
        comparten). No le mandamos tus búsquedas. Con el mismo criterio usamos la etiqueta de X (Twitter): le informamos
        desde nuestro servidor cuándo creás tu cuenta, tu primera búsqueda, los pagos aprobados y cuándo volvés a usar
        el sitio, con tu IP, tu navegador y el identificador del anuncio de X por el que llegaste. Estas cookies están activas desde que entrás al sitio. Un solo «Rechazar» las desactiva todas:
        el Pixel deja de enviarle datos a Meta, no cargamos la etiqueta de X, Google Analytics deja de medir tus visitas,
        no cargamos Microsoft Clarity y tampoco le contamos a Meta, X ni Google Analytics lo que hacés desde nuestro servidor
        (ni los pagos ni ninguna otra acción).
      </p>
      <ConsentSettings />
      <p>
        Microsoft Clarity también se activa salvo que rechaces las cookies de medición. Nos permite ver clics,
        desplazamientos y recorridos por las páginas. No lo cargamos si las rechazaste ni en las páginas de
        confirmación y recuperación de acceso. Si cambiás tus preferencias y retirás el consentimiento, detenemos
        la grabación.
      </p>

      <h2>Tus derechos</h2>
      <p>
        Podés acceder, rectificar y suprimir tus datos en cualquier momento (Ley 25.326 de Protección de Datos
        Personales). Casi todo lo podés hacer vos desde <Link href="/app/settings">Ajustes</Link>: cambiar los
        canales, dejar de recibir emails (también con el link al pie de cada email) o borrar tu cuenta. Para
        borrar tus datos sin contraseña, en Ingresar pedí el código para entrar (te llega a tu email) y andá a
        Ajustes → «Borrar mi cuenta». Si no podés entrar, o para cualquier otro pedido, escribinos a{" "}
        <Contact email={contactEmail} /> y te respondemos dentro de los plazos que fija la ley.
      </p>
      <p>
        La Agencia de Acceso a la Información Pública, órgano de control de la Ley 25.326, atiende las denuncias y
        reclamos por incumplimiento de las normas sobre protección de datos personales.
      </p>
    </LegalPage>
  );
}
