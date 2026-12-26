"""Search and detail parsers against saved HTML (tests/fixtures/html).

The fixtures are real pages captured on 2026-09-27, trimmed to the markup the
parsers read, except facebook_detail.html, which is synthetic (see its header).
"""
from __future__ import annotations

import unittest
from pathlib import Path

from collectors import autocosmos, facebook, kavak, mercadolibre, v6
from collectors._http import Page
from db.repos import raw_pages

FIXTURES = Path(__file__).parent / "fixtures" / "html"


def html(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class MercadoLibreParserTests(unittest.TestCase):
    def test_search_cards(self):
        cards = mercadolibre.parse_search(html("mercadolibre_search.html"))

        self.assertEqual(len(cards), 3)
        c = cards[0]
        self.assertEqual((c.listing_id, c.titulo), ("MLA1772799859", "Toyota Corolla Cross 1.8 Hev Xei Ecvt"))
        self.assertEqual((c.precio, c.moneda, c.anio, c.km), (48_300_000.0, "ARS", 2025, 12_500))
        self.assertEqual(c.ubicacion, "Del Viso - Bs.As. G.B.A. Norte")
        self.assertTrue(c.url.startswith("https://auto.mercadolibre.com.ar/MLA-1772799859"))
        self.assertNotIn("#", c.url)
        self.assertEqual(len(c.imagenes), 1)
        # The card doesn't state make/model: normalization resolves them from the title.
        self.assertIsNone(c.marca)

    def test_detail(self):
        url = "https://auto.mercadolibre.com.ar/MLA-1675249827-toyota-corolla-cross-18-hev-seg-ecvt-_JM"
        d = mercadolibre.parse_detail(html("mercadolibre_detail.html"), url)

        self.assertFalse(d.gone)
        l = d.listing
        self.assertEqual(l.listing_id, "MLA1675249827")
        self.assertEqual((l.marca, l.modelo, l.version), ("Toyota", "Corolla Cross", "1.8 Hev Seg Ecvt"))
        self.assertEqual((l.anio, l.km, l.precio, l.moneda), (2026, 0, 59_862_960.0, "ARS"))
        self.assertEqual((l.transmision, l.combustible), ("Automática", "Híbrido"))
        self.assertEqual(l.vendedor, "concesionaria")
        self.assertEqual(l.vendedor_nombre, "Toyota Jorge Ferro")
        self.assertGreater(len(l.imagenes), 3)
        self.assertIn("TOYOTA COROLLA SEG HIBRIDO", l.descripcion)
        self.assertEqual(l.atributos["Tipo de carrocería"], "SUV")
        self.assertIsNotNone(l.published_at)       # "Publicado hace 7 meses"

    def test_seller_type_from_the_label(self):
        # Mercado Libre's page since 16/12/2026: the seller box's label says it.
        url = "https://auto.mercadolibre.com.ar/MLA-1675249827-toyota-corolla-cross-18-hev-seg-ecvt-_JM"
        page = html("mercadolibre_detail_seller_label.html")
        l = mercadolibre.parse_detail(page, url).listing
        self.assertEqual((l.vendedor, l.vendedor_nombre), ("concesionaria", "Toyota Jorge Ferro"))

        private = page.replace("Concesionaria con identidad verificada",
                               "Vendedor particular con identidad verificada")
        self.assertEqual(mercadolibre.parse_detail(private, url).listing.vendedor, "particular")

    def test_seller_type_from_the_old_header(self):
        url = "https://auto.mercadolibre.com.ar/MLA-1675249827-toyota-corolla-cross-18-hev-seg-ecvt-_JM"
        page = html("mercadolibre_detail.html")
        self.assertEqual(mercadolibre.parse_detail(page, url).listing.vendedor, "concesionaria")
        private = page.replace("Información de la concesionaria", "Información del particular")
        self.assertNotEqual(private, page)
        self.assertEqual(mercadolibre.parse_detail(private, url).listing.vendedor, "particular")
        store = page.replace("Información de la concesionaria", "Información de la tienda")
        self.assertEqual(mercadolibre.parse_detail(store, url).listing.vendedor, "concesionaria")

    def test_seller_type_unknown_without_label(self):
        # «Ver más vehículos del vendedor» is in the box, not the seller's type.
        url = "https://auto.mercadolibre.com.ar/MLA-1675249827-toyota-corolla-cross-18-hev-seg-ecvt-_JM"
        page = html("mercadolibre_detail_seller_label.html").replace(
            "Concesionaria con identidad verificada", "")
        self.assertIsNone(mercadolibre.parse_detail(page, url).listing.vendedor)

    def test_detail_gone(self):
        self.assertEqual(mercadolibre.parse_detail("", "u", status=404).gone_reason, "404")
        paused = "<html><body><p>Publicación pausada</p></body></html>"
        self.assertTrue(mercadolibre.parse_detail(paused, "u").gone)

    def test_security_challenge_is_a_wall(self):
        self.assertTrue(mercadolibre._looks_like_login_wall(
            "https://www.mercadolibre.com.ar/gz/x",
            "Por seguridad, completá este paso. Continuar. No puedo resolver el desafío"))


class V6ParserTests(unittest.TestCase):
    def test_search_cards(self):
        cards = v6.parse_search(html("v6_search.html"))

        self.assertEqual([c.listing_id for c in cards], ["8IAYEN5khz", "piXYZWZtXh"])
        c = cards[0]
        self.assertEqual((c.titulo, c.version), ("Ford Fiesta Kinetic S 1.6 Mt 5p", "S 1.6 Mt 5p"))
        self.assertEqual((c.precio, c.moneda, c.anio, c.km), (11_490_000.0, "ARS", 2015, 206_500))
        self.assertEqual((c.transmision, c.combustible), ("Manual", "Nafta"))
        self.assertEqual(c.ubicacion, "Parque Chas, Capital Federal")
        self.assertIsNotNone(c.published_at)

    def test_detail(self):
        url = "https://www.v6.com.ar/auto/ford-fiesta-kinetic-s-1-6-mt-5p-2015-8IAYEN5khz"
        l = v6.parse_detail(html("v6_detail.html"), url).listing

        self.assertEqual(l.listing_id, "8IAYEN5khz")
        self.assertEqual((l.marca, l.modelo, l.version), ("Ford", "Fiesta Kinetic", "S 1.6 MT 5P"))
        self.assertEqual((l.anio, l.km, l.precio, l.moneda), (2015, 206_500, 11_490_000.0, "ARS"))
        self.assertEqual((l.transmision, l.combustible, l.vendedor), ("MT", "Nafta", "Particular"))
        self.assertIn("distribución completa", l.descripcion)
        self.assertEqual(len(l.imagenes), 5)

    def test_missing_vehicle_is_gone(self):
        self.assertTrue(v6.parse_detail(html("v6_missing.html"), "u").gone)


class KavakParserTests(unittest.TestCase):
    def test_search_cards_use_the_car_id(self):
        cards = kavak.parse_search(html("kavak_search.html"))

        self.assertEqual(len(cards), 3)
        c = cards[0]
        self.assertEqual(c.listing_id, "549997")
        self.assertTrue(c.url.endswith("/ar/venta/ford-fiesta_kinetic_design-16_se-hatchback-2018?id=549997"))
        self.assertEqual((c.marca, c.modelo, c.version, c.transmision),
                         ("Ford", "Fiesta Kinetic Design", "1.6 SE", "Manual"))
        self.assertEqual((c.anio, c.km, c.precio, c.moneda), (2018, 106_000, 16_110_000.0, "ARS"))
        self.assertEqual((c.vendedor, c.ubicacion), ("concesionaria", "Buenos Aires"))

    @staticmethod
    def _card(badges: str, price: str, car_id: str = "576903") -> str:
        # The markup of a live card (26/12/2026), trimmed: badges, title, then the price block.
        return (f'<a data-testid="card-product-{car_id}" href="https://www.kavak.com/ar/venta/'
                'volkswagen-golf-14_tsi_comfortline-hatchback-2015"><div>' + "".join(
                    f'<div><div>{b}</div></div>' for b in badges.split("|") if b) +
                '</div><h3>Volkswagen • Golf</h3><p>2015 • 101.612 km • 1.4 TSI COMFORTLINE • Manual</p>'
                f'<div>{price}</div><span>Buenos Aires</span></a>')

    @staticmethod
    def _price(label: str, *amounts: str) -> str:
        *struck, main = amounts
        return (f'<span>{label}' + "".join(f'<span>$\xa0{s}</span>' for s in struck) + '</span>'
                f'<div><span>$</span><span>{main}</span></div>')

    def card(self, badges: str, label: str, *amounts: str):
        [c] = kavak.parse_search(self._card(badges, self._price(label, *amounts)))
        return c

    def test_a_single_cash_price(self):
        c = self.card("Nuevo ingreso", "Precio de contado", "16.110.000")
        self.assertEqual((c.precio, c.moneda, c.ubicacion), (16_110_000.0, "ARS", "Buenos Aires"))
        self.assertEqual(c.atributos, {kavak.PRICE_BASIS: "contado"})

    def test_a_cash_promotion_takes_the_current_price(self):
        # Outlet: the struck list price, then the cash price it sells at.
        c = self.card("Outlet|Nuevo ingreso", "Precio de contado", "12.906.029", "11.732.754")
        self.assertEqual(c.precio, 11_732_754.0)
        self.assertNotIn(kavak.FINANCED_ONLY, c.atributos)

    def test_a_financing_promotion_takes_the_cash_price(self):
        # "Precio desde" is the price financing 45 % or more; struck before it, the cash one.
        for badge in ("Precio financiando desde 45%|Nuevo ingreso", "¡Entrega Inmediata!"):
            c = self.card(badge, "Precio desde", "22.895.885", "22.205.885")
            self.assertEqual(c.precio, 22_895_885.0, badge)
            self.assertEqual(c.atributos, {kavak.PRICE_BASIS: "contado"})

    def test_a_card_without_the_cash_price_is_flagged(self):
        # A single "Precio desde" (new arrivals) and an Outlet's "Precio desde", whose struck price is
        # the old list price, not the cash promotion: only the car's page says the cash price.
        for badges, amounts in (("Nuevo ingreso", ("15.400.000",)),
                                ("Outlet", ("9.000.000", "7.655.105"))):
            c = self.card(badges, "Precio desde", *amounts)
            self.assertEqual(c.atributos.get(kavak.FINANCED_ONLY), "1", badges)
            self.assertNotIn(kavak.PRICE_BASIS, c.atributos)   # the financed price carries no basis

    def test_a_price_under_an_unknown_label_is_not_taken_for_cash(self):
        # Kavak renaming "Precio desde": the financed price must not come in as a cash one (a false drop on
        # every car). Its page says, and the run logs how many cards.
        with self.assertLogs("collectors.kavak", "WARNING") as logs:
            c = self.card("Precio financiando desde 45%", "Precio con crédito", "22.895.885", "22.205.885")
        self.assertEqual(c.atributos, {kavak.FINANCED_ONLY: "1"})
        self.assertIn("1 cards show a price under no known label", logs.output[0])

    def test_entering_or_leaving_financing_keeps_the_cash_price(self):
        # The same car, same cash price: listed plain, then with the financing promotion, then
        # back. The stored price must not move, or it reads as a rise or a drop.
        plain = self.card("", "Precio de contado", "22.895.885")
        promo = self.card("Precio financiando desde 45%", "Precio desde", "22.895.885", "22.205.885")
        back = self.card("Nuevo ingreso", "Precio de contado", "22.895.885")
        self.assertEqual({plain.precio, promo.precio, back.precio}, {22_895_885.0})

    def test_entering_financing_is_no_price_change_on_ingest(self):
        from pipeline.ingest import merge, price_drop_pct, published_view
        stored = {"price": 22_895_885.0, "currency": "ARS", "price_usd": 15_000.0,
                  "price_published": 22_895_885.0, "price_published_currency": "ARS", "attributes": {}}
        promo = self.card("Precio financiando desde 45%", "Precio desde", "22.895.885", "22.205.885")
        incoming = {"price": promo.precio, "currency": promo.moneda, "price_usd": 15_000.0,
                    "price_published": promo.precio, "price_published_currency": promo.moneda,
                    "attributes": {}}
        values, changes = merge(stored, incoming, detail=False)
        self.assertNotIn("price", changes)
        self.assertEqual(values["price"], 22_895_885.0)
        self.assertIn(price_drop_pct(published_view(stored), published_view(values)), (None, 0.0))

    def test_the_old_cards_still_read(self):
        # Until ~10/2026 a single price was "Precio de contado", a promotion "Precio desde" with
        # the cash price struck (2026-09-27).
        cards = kavak.parse_search(html("kavak_search.html"))
        self.assertEqual([c.precio for c in cards], [16_110_000.0, 12_670_000.0, 12_790_000.0])
        self.assertFalse(any(kavak.FINANCED_ONLY in c.atributos for c in cards))

    def test_detail_reads_the_cash_price_not_the_offer(self):
        # Live page (26/12/2026), trimmed: the JSON-LD offer is the financed price.
        url = "https://www.kavak.com/ar/venta/peugeot-307-16_xs-hatchback-2011?id=575194"
        page = ('<html><head><script type="application/ld+json">{"@type": "Car", "name": "Peugeot 307",'
                ' "url": "https://www.kavak.com/ar/venta/peugeot-307-16_xs-hatchback-2011",'
                ' "offers": {"@type": "Offer", "price": 7655105, "priceCurrency": "ARS"}}</script>'
                '<script>{"car_id":575194}</script></head><body><h1>Peugeot 307 1.6 XS</h1>'
                '<p>98.000 km • Buenos Aires</p><div><span>Precio contado</span><s>$ 9.000.000</s>'
                '<span>$</span><span>7.965.105</span><span>ᴬ</span></div>'
                '<div><span>Precio financiando 45% o más con Kavak Crédito</span><s>$ 8.690.000</s>'
                '<span>$</span><span>7.655.105</span></div></body></html>')
        d = kavak.parse_detail(page, url)
        self.assertFalse(d.gone)
        self.assertEqual((d.listing.precio, d.listing.moneda), (7_965_105.0, "ARS"))
        self.assertEqual(d.listing.atributos.get(kavak.PRICE_BASIS), "contado")
        # Without the block (pages before 10/2026): the offer, with no basis.
        old = kavak.parse_detail(page.replace("Precio contado", "Precio"), url).listing
        self.assertEqual(old.precio, 7_655_105.0)
        self.assertNotIn(kavak.PRICE_BASIS, old.atributos)

    def test_detail(self):
        url = "https://www.kavak.com/ar/venta/ford-fiesta_kinetic_design-16_se-hatchback-2018?id=549997"
        d = kavak.parse_detail(html("kavak_detail.html"), url)

        self.assertFalse(d.gone)
        l = d.listing
        self.assertEqual((l.listing_id, l.version, l.transmision, l.combustible),
                         ("549997", "SE", "Manual", "Nafta"))
        self.assertEqual((l.km, l.precio, l.ubicacion), (106_000, 16_110_000.0, "Buenos Aires"))
        self.assertTrue(l.imagenes)
        self.assertFalse(any("BANNER" in i.upper() for i in l.imagenes))

    def test_sold_car_serves_another_one(self):
        url = "https://www.kavak.com/ar/venta/ford-fiesta_kinetic_design-16_se-hatchback-2018?id=549997"
        d = kavak.parse_detail(html("kavak_other_car.html"), url)
        self.assertTrue(d.gone)
        # Same slug but another car id on the page is also a different car.
        other = url.replace("549997", "549998")
        self.assertTrue(kavak.parse_detail(html("kavak_detail.html"), other).gone)


class AutoCosmosParserTests(unittest.TestCase):
    def test_search_cards_flag_down_payment_prices(self):
        cards = autocosmos.AutoCosmosScraper.parse_search(html("autocosmos_search.html"))

        self.assertEqual(len(cards), 3)
        full, anticipo = cards[0], cards[2]
        self.assertFalse(full.price_partial)
        self.assertTrue(full.marca and full.modelo and full.anio and full.precio)
        self.assertNotIn("  ", full.titulo)
        self.assertTrue(anticipo.price_partial)
        self.assertEqual(anticipo.price_partial_reason, "anticipo (autocosmos)")

    def test_detail(self):
        url = ("https://www.autocosmos.com.ar/auto/usado/ford/ecosport/s-15l/"
               "ba86b1d019c849fc9f8c07b0d5e1de16")
        l = autocosmos.AutoCosmosScraper.parse_detail(html("autocosmos_detail.html"), url).listing

        self.assertEqual(l.listing_id, "ba86b1d019c849fc9f8c07b0d5e1de16")
        self.assertEqual((l.marca, l.modelo, l.version), ("Ford", "EcoSport", "S 1.5L"))
        self.assertEqual((l.anio, l.km), (2018, 101_000))
        self.assertEqual((l.transmision, l.combustible), ("manual 5 velocidades", "nafta"))
        self.assertEqual((l.vendedor, l.vendedor_nombre), ("concesionaria", "San Vicente Automotores"))
        self.assertEqual(l.ubicacion, "Banfield, Buenos Aires (A.M.B.A.)")
        self.assertTrue(l.price_partial)          # only "Anticipo" is published
        self.assertIn("Test Drive", l.descripcion)
        self.assertTrue(all("/Large/" in i for i in l.imagenes))

    def test_404_is_gone(self):
        self.assertTrue(autocosmos.AutoCosmosScraper.parse_detail("", "u", 404).gone)

    def test_a_sold_ad_answering_200_is_gone(self):
        # Fiat Pulse 7b0c5ed1…: out of the listing, its page still has the car,
        # a "vendido" photo and "Este auto ya fue vendido".
        url = "https://www.autocosmos.com.ar/auto/usado/fiat/pulse/13-drive/7b0c5ed1262b4223b2de21ea856abf07"
        scraper = autocosmos.AutoCosmosScraper()
        full = html("autocosmos_sold_detail.html")
        for page in (full, scraper.slim_page(Page(200, url, full))):
            detail = scraper.parse_detail(page, url)
            self.assertEqual((detail.gone, detail.gone_reason), (True, "vendido"))

    def test_a_live_ad_is_not_gone_whatever_its_related_cards_say(self):
        for name in ("autocosmos_detail.html", "autocosmos_bodytype_detail.html"):
            self.assertFalse(autocosmos.AutoCosmosScraper.parse_detail(html(name), "u").gone, name)
        related = ('<article itemscope itemtype="http://schema.org/Car">'
                   '<div class="car-specifics__image m-vendido"></div>'
                   '<div class="car-specifics__no-form"><p>Este auto ya fue vendido</p></div></article>')
        page = html("autocosmos_detail.html").replace("</body>", related + "</body>")
        self.assertFalse(autocosmos.AutoCosmosScraper.parse_detail(page, "u").gone)


class FacebookParserTests(unittest.TestCase):
    def test_card(self):
        c = facebook.parse_card("/marketplace/item/123456789/?ref=search",
                                "$10.300\n2017 Ford Fiesta Titanium\nVicente López, BA\n112 mil km")

        self.assertEqual((c.listing_id, c.url), ("123456789", "https://www.facebook.com/marketplace/item/123456789/"))
        self.assertEqual((c.precio, c.moneda, c.anio, c.km), (10_300.0, "USD", 2017, 112_000))
        self.assertEqual(c.ubicacion, "Vicente López, BA")
        self.assertIsNone(c.marca)

    def test_detail(self):
        url = "https://www.facebook.com/marketplace/item/123456789/"
        l = facebook.parse_detail(html("facebook_detail.html"), url).listing

        self.assertEqual((l.listing_id, l.titulo), ("123456789", "2017 Ford Fiesta Titanium"))
        self.assertEqual((l.precio, l.moneda, l.anio, l.km), (10_300.0, "USD", 2017, 112_000))
        self.assertEqual((l.transmision, l.combustible), ("manual", "Nafta"))
        self.assertEqual((l.ubicacion, l.vendedor, l.vendedor_nombre),
                         ("Vicente López, BA", "particular", "Vendedor Ejemplo"))
        self.assertEqual(l.descripcion.splitlines()[1], "Distribución hecha a los 100.000 km. VTV vigente.")
        self.assertEqual(len(l.imagenes), 3)
        self.assertIsNotNone(l.published_at)

    def test_detail_gone(self):
        page = "<div role='main'><span>Este artículo ya no está disponible</span></div>"
        self.assertTrue(facebook.parse_detail(page, "https://www.facebook.com/marketplace/item/1/").gone)

    def test_description_stops_before_the_page_around_it(self):
        # Not expanded ("Ver más"), then the map and the ads Facebook suggests, with their prices.
        page = """<div role='main'><h1><span>2018 Ford Fiesta Kinetic</span></h1><span>$10.900</span>
          <h2><span>Descripción del vendedor</span></h2>
          <span>-PROMOCION DE CONTADO U$s10.900</span><span>-PRECIO DE PERMUTA U$s11.500</span>
          <span>Ver más fotos en Instagram</span>
          <span>Ver más</span><span>Ciudad de Buenos Aires, CF</span><span>· La ubicación es aproximada</span>
          <span>Enviar mensaje</span><span>Sugerencias de hoy</span><span>$6.900.000</span>
          <span>2001 Peugeot 306 1.9 xrd</span></div>"""
        l = facebook.parse_detail(page, "https://www.facebook.com/marketplace/item/9/").listing
        self.assertEqual(l.descripcion, "-PROMOCION DE CONTADO U$s10.900\n-PRECIO DE PERMUTA U$s11.500\n"
                                        "Ver más fotos en Instagram")

    def test_a_car_posted_as_a_general_item_keeps_its_description(self):
        # Listing 55389 (14/11/2026): no «Descripción del vendedor», only «Details».
        page = """<div role='main'><h1><span>Chevrolet corsa 1.6 mpfi 98 full</span></h1><span>$5,500,000</span>
          <span>·</span><span>In stock</span><span>Listed  in</span><span>Gregorio de Laferrere, BA</span>
          <span>Send seller a message</span><span>Send</span><span>Message</span>
          <span>Details</span><span>Condition</span><span>Used - like new</span>
          <span>Vendo o permuto Chevrolet corsa modelo 98 full titular al dia</span><span>See less</span>
          <span>Gregorio de Laferrere, BA</span><span>·</span><span>Location is approximate</span>
          <span>Seller information</span><span>Seller details</span><span>Vendedor Ejemplo</span></div>"""
        l = facebook.parse_detail(page, "https://www.facebook.com/marketplace/item/9/").listing
        self.assertEqual(l.descripcion, "Vendo o permuto Chevrolet corsa modelo 98 full titular al dia")
        self.assertEqual(l.atributos, {"Estado": "Used - like new"})
        self.assertEqual(l.vendedor_nombre, "Vendedor Ejemplo")

    def test_a_general_item_description_ends_at_the_map(self):
        # 36551: no «See less» (short text), no «Condition»; the place line ends it.
        page = """<div role='main'><h1><span>Peugeot 207</span></h1><span>$8.500.000</span>
          <span>Detalles</span><span>Se va transferido</span><span>Lomas de Zamora, BA</span>
          <span>·</span><span>La ubicación es aproximada</span></div>"""
        l = facebook.parse_detail(page, "https://www.facebook.com/marketplace/item/9/").listing
        self.assertEqual((l.descripcion, l.atributos), ("Se va transferido", {}))
        empty = page.replace("<span>Se va transferido</span>", "")
        self.assertIsNone(facebook.parse_detail(empty, "https://www.facebook.com/marketplace/item/9/").listing.descripcion)


    def test_suggested_ads_never_lend_their_price_or_words(self):
        page = """<div role='main'><h1><span>2020 Ford Ka S</span></h1><span>Consultá precio</span>
          <h2><span>Descripción del vendedor</span></h2><span>Consultá precio y coordinamos.</span>
          <img src="https://scontent.example.fbcdn.net/own.jpg">
          <span>Sugerencias de hoy</span><span>$6.900.000</span><span>2001 Peugeot 306 1.9 xrd</span>
          <img src="https://scontent.example.fbcdn.net/peugeot.jpg"><span>Concesionaria Ejemplo</span></div>"""
        l = facebook.parse_detail(page, "https://www.facebook.com/marketplace/item/9/").listing
        self.assertEqual((l.precio, l.moneda, l.vendedor), (None, None, "particular"))
        self.assertEqual(l.imagenes, ["https://scontent.example.fbcdn.net/own.jpg"])


class RawPageTests(unittest.TestCase):
    """raw_pages keep a slimmed page: every parser reads the same from it."""

    CASES = [
        (mercadolibre.MercadoLibreScraper, "mercadolibre_detail.html",
         "https://auto.mercadolibre.com.ar/MLA-1675249827-toyota-corolla-cross-18-hev-seg-ecvt-_JM"),
        (v6.V6Scraper, "v6_detail.html", "https://www.v6.com.ar/auto/ford-fiesta-kinetic-s-1-6-mt-5p-2015-8IAYEN5khz"),
        (kavak.KavakScraper, "kavak_detail.html",
         "https://www.kavak.com/ar/venta/ford-fiesta_kinetic_design-16_se-hatchback-2018?id=549997"),
        (autocosmos.AutoCosmosScraper, "autocosmos_detail.html",
         "https://www.autocosmos.com.ar/auto/usado/ford/ecosport/s-15l/ba86b1d019c849fc9f8c07b0d5e1de16"),
        (facebook.FacebookMarketplaceScraper, "facebook_detail.html",
         "https://www.facebook.com/marketplace/item/123456789/"),
    ]

    def test_the_slimmed_page_parses_the_same(self):
        for cls, name, url in self.CASES:
            with self.subTest(cls.name):
                scraper = cls()
                full = html(name)
                slim = scraper.slim_page(Page(200, url, full))
                self.assertLessEqual(len(slim), len(full))
                a, b = scraper.parse_detail(full, url), scraper.parse_detail(slim, url)
                self.assertEqual(a.gone, b.gone)
                da, db = a.listing.to_dict(), b.listing.to_dict()
                da.pop("published_at"), db.pop("published_at")      # "hace 2 días" is relative to now
                self.assertEqual(da, db)
                self.assertEqual(raw_pages.decompress(raw_pages.compress(slim)), slim)


if __name__ == "__main__":
    unittest.main()
