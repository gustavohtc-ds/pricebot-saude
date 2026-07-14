from __future__ import annotations

import unittest

from pricebot.config import filter_sites, load_sites
from pricebot.registry import build_providers
from scrapers.auto import AutoDiscoveryAdapter


class SiteRegistrationTests(unittest.TestCase):
    def assert_auto_site_registered(
        self,
        site_id: str,
        name: str,
        url: str,
        category_url: str,
        methods: list[str] | None = None,
    ) -> None:
        site = filter_sites(load_sites("config/sites.json"), [site_id])[0]
        self.assertEqual(site["id"], site_id)
        self.assertEqual(site["name"], name)
        self.assertEqual(site["url"], url)
        self.assertEqual(site["status"], "active")
        self.assertEqual(site["adapter"], "scrapers.auto:AutoDiscoveryAdapter")
        self.assertEqual(site["settings"]["methods"], methods or ["structured_data", "html"])
        self.assertEqual(site["settings"]["category_urls"]["mascara"], [category_url])

        provider = build_providers([site])[0]
        self.assertIsInstance(provider, AutoDiscoveryAdapter)
        self.assertEqual(provider.name, name)
        self.assertEqual(provider.settings["url"], url)

    def test_dental_speed_registration(self) -> None:
        self.assert_auto_site_registered(
            "dental-speed",
            "Dental Speed",
            "https://www.dentalspeed.com/",
            "https://www.dentalspeed.com/descartaveis/mascara.html",
        )

    def test_surya_dental_registration(self) -> None:
        self.assert_auto_site_registered(
            "surya-dental",
            "Surya Dental",
            "https://www.suryadental.com.br/",
            "https://www.suryadental.com.br/descartaveis/mascara.html",
            ["api", "structured_data", "html"],
        )

    def test_med_sul_registration(self) -> None:
        self.assert_auto_site_registered(
            "med-sul",
            "Med Sul",
            "https://www.dentalmedsul.com.br/",
            "https://www.dentalmedsul.com.br/descartaveis/mascara.html",
        )

    def test_dentalshop_registration(self) -> None:
        self.assert_auto_site_registered(
            "dentalshop",
            "DentalShop",
            "https://www.dentalshop.com.br/",
            "https://www.dentalshop.com.br/descartaveis/mascara.html",
            ["api", "structured_data", "html"],
        )

    def test_utilidades_clinicas_registration(self) -> None:
        self.assert_auto_site_registered(
            "utilidades-clinicas",
            "Utilidades Clínicas",
            "https://www.utilidadesclinicas.com.br/",
            "https://www.utilidadesclinicas.com.br/descartaveis/mascara.html",
        )

    def test_magazine_medica_registration(self) -> None:
        self.assert_auto_site_registered(
            "magazine-medica",
            "Magazine Médica",
            "https://magazinemedica.com.br/",
            "https://magazinemedica.com.br/busca/?q=mascara",
        )

    def test_protsaude_registration(self) -> None:
        self.assert_auto_site_registered(
            "protsaude",
            "ProtSaúde",
            "https://protsaude.com.br/",
            "https://protsaude.com.br/descartaveis/mascara",
        )

    def test_farmacias_sao_paulo_registration(self) -> None:
        self.assert_auto_site_registered(
            "farmacias-sao-paulo",
            "Farmácias São Paulo",
            "https://www.farmaciassaopaulo.com.br/",
            "https://www.farmaciassaopaulo.com.br/descartaveis/mascara.html",
        )

    def test_farmacias_sao_joao_registration(self) -> None:
        self.assert_auto_site_registered(
            "farmacias-sao-joao",
            "Farmácias São João",
            "https://www.saojoaofarmacias.com.br/",
            "https://www.saojoaofarmacias.com.br/s/mascara%20tripla%20descartavel",
            ["api", "structured_data", "html"],
        )
        site = filter_sites(load_sites("config/sites.json"), ["farmacias-sao-joao"])[0]
        self.assertTrue(site["settings"]["api_allowed"])
        self.assertEqual(site["settings"]["vtex_account"], "saojoaofarmacias")
        self.assertEqual(
            site["settings"]["vtex_api_url"],
            "https://lojavtex.saojoaofarmacias.com.br/",
        )
        self.assertEqual(site["settings"]["http_transport"], "powershell")
        self.assertEqual(
            site["settings"]["category_search_terms"]["mascara"],
            ["mascara tripla descartavel"],
        )


if __name__ == "__main__":
    unittest.main()
