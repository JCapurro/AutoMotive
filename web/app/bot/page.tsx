import type { Metadata } from "next";

import { LegalPage } from "@/components/legal-page";
import { sharePreview } from "@/lib/share-preview";
import { DIRECTORY_PATH } from "@/lib/web-bot-auth";

const TITLE = "EseAutoBot";
const DESCRIPTION = "El robot de Ese Auto: qué lee, cómo se identifica y cómo pedir que no lea tu sitio.";

export const metadata: Metadata = { title: TITLE, description: DESCRIPTION, ...sharePreview({ title: TITLE, description: DESCRIPTION, path: "/bot" }) };

// Keep these in sync with worker/web_bot_auth.py (USER_AGENT) and the VPS.
const USER_AGENT = "EseAutoBot/1.0 (+https://eseauto.com.ar/bot)";
const IP = "149.50.157.195";
// Juan confirms this inbox exists before the page is linked from the Cloudflare form.
const BOT_EMAIL = "bot@eseauto.com.ar";

/** For site owners who see EseAutoBot in their logs (Cloudflare Verified Bots). */
export default function BotPage() {
  return (
    <LegalPage title="EseAutoBot, el robot de Ese Auto" updated="10 de diciembre de 2026">
      <p>
        Ese Auto (eseauto.com.ar) junta publicaciones de autos usados de distintos sitios de Argentina y le avisa a
        quien busca un auto cuando aparece uno que coincide con su búsqueda. Cada auto que mostramos lleva a la
        publicación original en su sitio: el contacto con quien vende pasa siempre por ahí.
      </p>
      <p>
        EseAutoBot es el programa que lee esas publicaciones. Lee solo páginas públicas de búsqueda y de avisos: no
        inicia sesión, no completa formularios ni contacta a vendedores.
      </p>

      <h2>Qué hace Ese Auto con lo que lee</h2>
      <ul>
        <li>
          Muestra cada auto como referencia: título, precio, año, kilómetros, zona y la primera foto. Quien tiene cuenta
          puede abrir la ficha del auto, que suma las demás fotos y la descripción tal como figura en el aviso. Cada auto
          lleva un link a la publicación original, y el contacto con quien vende pasa por ahí.
        </li>
        <li>
          No guardamos copia de las fotos: se cargan desde el sitio original. Para detectar avisos repetidos solo
          calculamos una huella de cada foto.
        </li>
        <li>
          Usa esos datos para avisarle a quien tiene una búsqueda guardada y para calcular precios de referencia por
          modelo. Esos precios son agregados, no avisos sueltos.
        </li>
        <li>
          Un modelo de IA lee el texto y las fotos de algunos avisos solo para completar datos del auto, como la versión,
          el color o si es un anticipo. No usamos el contenido para entrenar ni ajustar modelos de IA.
        </li>
        <li>Cuando un aviso deja de estar publicado, lo mostramos como «Ya no está disponible».</li>
      </ul>

      <h2 lang="en">What Ese Auto does with what it reads (content use: reference)</h2>
      <ul lang="en">
        <li>
          Shows each listing as a reference: title, price, year, mileage, area and the first photo. Signed-in users can
          open a listing&apos;s detail page, which adds the other photos and the description as published. Every listing
          links to the original ad, where buyers contact the seller.
        </li>
        <li>
          We do not store copies of photos: they are loaded from the source site. To detect reposted listings we only
          compute a fingerprint (perceptual hash) of each photo.
        </li>
        <li>Uses the data for saved-search alerts and for aggregate price references per model.</li>
        <li>
          An AI model reads some listings&apos; text and photos only to fill in vehicle fields such as trim, color or
          whether the price is a down payment. Content is never used to train or fine-tune AI models.
        </li>
        <li>When a listing is no longer published, we show it as no longer available.</li>
      </ul>

      <h2>Cómo se identifica</h2>
      <ul>
        <li>
          User agent: <code>{USER_AGENT}</code>
        </li>
        <li>
          Firma cada pedido con{" "}
          <a href="https://developers.cloudflare.com/bots/reference/bot-verification/web-bot-auth/">Web Bot Auth</a>{" "}
          (HTTP Message Signatures, RFC 9421), con el encabezado <code>Signature-Agent: &quot;https://www.eseauto.com.ar&quot;</code>.
          Las claves públicas están en <a href={DIRECTORY_PATH}><code>{DIRECTORY_PATH}</code></a>.
        </li>
        <li>
          Sale de una sola dirección IP: <code>{IP}</code>.
        </li>
      </ul>

      <h2>Cuánto lee</h2>
      <ul>
        <li>
          Respeta el <code>robots.txt</code> de cada sitio: no lee lo que este no permite y respeta su{" "}
          <code>Crawl-delay</code>.
        </li>
        <li>
          Hace un pedido por vez a cada sitio y deja entre uno y otro al menos el <code>Crawl-delay</code> que el sitio
          pide (por ejemplo, con <code>Crawl-delay: 5</code> espera 6 segundos). Nunca hace pedidos en paralelo al mismo
          sitio.
        </li>
        <li>
          Vuelve a leer cada búsqueda como mucho una vez por hora, para enterarse de los autos nuevos y de los que se
          vendieron.
        </li>
        <li>
          Si un sitio responde que está sobrecargado o que no quiere el pedido (429, 403), deja de leerlo por un rato
          antes de volver a intentar.
        </li>
      </ul>

      <h2>Si no querés que lea tu sitio</h2>
      <p>
        Podés bloquearlo en tu <code>robots.txt</code> con <code>User-agent: EseAutoBot</code> y{" "}
        <code>Disallow: /</code>, o escribirnos a <a href={`mailto:${BOT_EMAIL}`}>{BOT_EMAIL}</a> y dejamos de leerlo.
        Por ese mismo email podés pedirnos que leamos más despacio o avisarnos de cualquier problema.
      </p>
    </LegalPage>
  );
}
