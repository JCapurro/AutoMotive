/**
 * The guide pages' fixed texts, apart from lib/guides.ts (which re-exports
 * them): the pages' client components only need these, and importing
 * lib/guides.ts there would ship zod and the copy lint to the browser.
 */
/** Every fixed text of the public pages (lib/guides.test.ts lints it). */
export const GUIDE_COPY = {
  badge: "Guía orientativa",
  notice:
    "Guía orientativa. Resume información general del modelo; no verifica ningún auto en particular ni reemplaza la revisión de un mecánico de confianza.",
  questionsTitle: "Preguntas para hacerle al vendedor",
  copy: "Copiar preguntas",
  copied: "Copiadas. Pegalas en el chat de la publicación.",
  copyFailed: "No pudimos copiar. Seleccioná el texto y copialo a mano.",
  sourcesTitle: "Fuentes",
  updated: "Última actualización: {date}",
  appliesTo: "Aplica a: {text}",
  ctaTitle: "¿Estás buscando un {name}?",
  ctaText: "Contanos qué querés y te avisamos cuando aparezca uno publicado, con preguntas para hacerle al vendedor.",
  indexTitle: "Guías orientativas por modelo",
  indexIntro: "Qué mirar y qué preguntar antes de ver un usado. Información general de cada modelo: no verifica ningún auto en particular ni reemplaza la revisión de un mecánico.",
  indexEmpty: "Todavía no hay guías publicadas.",
  indexBack: "Volver al inicio",
  allGuides: "Todas las guías",
  summaryTitle: "En resumen",
  summaryIssue: "Una falla conocida del {name}{years}: {text}.",
  summaryCheck: "En la visita, revisá primero esto: {text}.",
  summaryClose: "Es información general del modelo: no reemplaza la revisión de un mecánico de confianza.",
  ctaTop: "Crear mi búsqueda",
  ctaTopShort: "Avisame",
  ctaTopText: "¿Ya sabés que querés un {name}? Te avisamos cuando aparezca uno publicado.",
  home: "Inicio",
  listingLink: "Ver la guía del {name}",
  updatedTop: "Actualizada el {date}",
  makeTitle: "Guías de {make} usados",
  makeIntro: "Qué mirar y qué preguntar antes de ver un {make} usado, modelo por modelo. Información general: no verifica ningún auto en particular ni reemplaza la revisión de un mecánico.",
  makeIssue: "Falla conocida: {text}",
  allFromMake: "Todas las guías de {make}",
  related: "Otras guías",
  method: "Cómo hacemos las guías",
  indexEyebrow: "Guías orientativas",
  indexHeading: "Qué mirar antes de ver un usado",
  letters: "Marcas por letra",
  models: "{n} modelos",
  model: "1 modelo",
  toc: "En esta guía",
  sources: "{n} fuentes consultadas",
  source: "1 fuente consultada",
  sourcesFold: "Fuentes ({n})",
  visitHint: "Tocá el círculo a medida que lo revisás.",
  visitTick: "Marcar como revisado",
  whatsapp: "Mandarlas por WhatsApp",
  whatsappIntro: "Hola, te consulto por el {name}:",
} as const;

/**
 * «Precios publicados» (lib/guide-prices.ts): data next to the guide, not guide
 * text. Always «precios publicados» / «piden» / «suelen pedir»; never a sale
 * price, a valuation or anything about sellers.
 */
export const GUIDE_PRICES_COPY = {
  title: "¿Cuánto piden por un {name}?",
  meta: "{n} avisos publicados · actualizado el {date}",
  year: "Año",
  median: "Piden",
  range: "La mitad pide entre",
  km: "Km",
  older: "Ver los años anteriores",
  note: "Son precios publicados en Mercado Libre y otros sitios, en dólares al tipo de cambio del día. No son precios de venta, y no contamos anticipos ni cuotas.",
  link: "Avisame cuando aparezca uno",
  linkText: "Te decimos si está por debajo de lo que suelen pedir.",
} as const;
