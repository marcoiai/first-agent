from __future__ import annotations

import json
import sys
from pathlib import Path
import unittest
from unittest.mock import AsyncMock


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import HTTPException

from schemas import MarketplaceListingDraftRequest, MarketplaceSourceImportRequest
from services.marketplace_source_import_service import MarketplaceSourceImportService


class MarketplaceSourceImportJsonTests(unittest.TestCase):
    def setUp(self) -> None:
        self.service = MarketplaceSourceImportService()

    def test_extracts_product_links_from_json_payload(self) -> None:
        payload = {
            "items": [
                {
                    "name": "Kit 10 Marmita",
                    "productUrl": "https://shopee.com.br/Kit-10-Marmita-i.1340752713.22998068286",
                },
                {
                    "title": "Outro produto",
                    "url": "https://pt.aliexpress.com/item/1005007106647577.html?spm=abc",
                },
            ]
        }

        links = self.service._extract_product_links(
            json.dumps(payload),
            "https://example.com/feed.json",
            10,
        )

        self.assertEqual(len(links), 2)
        self.assertEqual(links[0]["url"], "https://shopee.com.br/product/1340752713/22998068286")
        self.assertEqual(links[0]["title"], "Kit 10 Marmita")
        self.assertEqual(links[1]["url"], "https://pt.aliexpress.com/item/1005007106647577.html")

    def test_extracts_product_data_from_json_payload(self) -> None:
        payload = {
            "product": {
                "title": "Kit 10 Marmita Potes 800ml",
                "description": "Conjunto BPA free",
                "brand": {"name": "Sem marca"},
                "model": "KIT800",
                "price": "49.90",
                "currency": "BRL",
                "images": [
                    "https://cf.shopee.com.br/file/example-image-1.jpg",
                    "https://cf.shopee.com.br/file/example-image-2.jpg",
                ],
            }
        }

        extracted = self.service._extract_page_data(
            json.dumps(payload),
            "https://shopee.com.br/product/1340752713/22998068286",
        )

        self.assertEqual(extracted["title"], "Kit 10 Marmita Potes 800ml")
        self.assertEqual(extracted["description"], "Conjunto BPA free")
        self.assertEqual(extracted["brand"], "Sem marca")
        self.assertEqual(extracted["model"], "KIT800")
        self.assertEqual(extracted["price"], 49.9)
        self.assertEqual(extracted["currency_id"], "BRL")
        self.assertEqual(len(extracted["images"]), 2)

    def test_direct_shopee_seo_url_keeps_title_for_fast_scan(self) -> None:
        result = self.service.discover_source_urls_for_scan

        async def run():  # type: ignore[no-untyped-def]
            return await result(
                "https://shopee.com.br/Cadeirinha-Infantil-Traseira-Para-Bagageiro-Com-Cinto-Para-Bike-Bicicleta-i.791991043.19198093590"
            )

        import asyncio

        discovered = asyncio.run(run())

        self.assertTrue(discovered["is_product_page"])
        self.assertEqual(
            discovered["product_urls"][0],
            "https://shopee.com.br/product/791991043/19198093590",
        )
        self.assertEqual(
            discovered["extracted"]["title"],
            "Cadeirinha Infantil Traseira Para Bagageiro Com Cinto Para Bike Bicicleta",
        )
        self.assertEqual(
            discovered["product_links"][0]["title"],
            "Cadeirinha Infantil Traseira Para Bagageiro Com Cinto Para Bike Bicicleta",
        )

    def test_direct_shopee_seo_url_decodes_percent_encoded_title(self) -> None:
        title = self.service._guess_product_title_from_url(
            "https://shopee.com.br/SACE-LADY-Creme-para-Sobrancelhas-2-em-1-Gel-com-Pincel-Efeito-Tattoo-%C3%A0-Prova-d'%C3%81gua-i.1613760239.52053311924"
        )

        self.assertEqual(
            title,
            "SACE LADY Creme para Sobrancelhas 2 em 1 Gel com Pincel Efeito Tattoo à Prova d'Água",
        )

    def test_prepare_source_item_prefers_canonical_shopee_product_url_for_fetch(self) -> None:
        self.service._fetch_source_page = AsyncMock(  # type: ignore[method-assign]
            return_value=(
                """
                <html>
                  <head>
                    <meta property="og:title" content="Meias Divertidas de Personagens em Algodao Unissex" />
                  </head>
                </html>
                """,
                "https://shopee.com.br/product/699219853/20534532925",
            )
        )

        import asyncio

        prepared = asyncio.run(
            self.service.prepare_source_item(
                MarketplaceSourceImportRequest(
                    marketplace="mercadolivre",
                    source_url="https://shopee.com.br/Meias-Divertidas-de-Personagens-em-Algod%C3%A3o-Unissex-i.699219853.20534532925",
                )
            )
        )

        self.assertEqual(
            self.service._fetch_source_page.await_args.args[0],  # type: ignore[attr-defined]
            "https://shopee.com.br/product/699219853/20534532925",
        )
        self.assertEqual(
            prepared["source_url"],
            "https://shopee.com.br/Meias-Divertidas-de-Personagens-em-Algod%C3%A3o-Unissex-i.699219853.20534532925",
        )
        self.assertEqual(
            prepared["item"]["title"],
            "Meias Divertidas de Personagens em Algodao Unissex",
        )

    def test_prepare_source_item_falls_back_to_url_only_import_for_blocked_shopee_product_page(self) -> None:
        self.service._fetch_source_page = AsyncMock(  # type: ignore[method-assign]
            side_effect=HTTPException(
                status_code=502,
                detail={
                    "summary": "The source page appears to be blocked, redirected, or promotional instead of a normal product page.",
                    "message": "Blocked by challenge page.",
                    "issues": [
                        {
                            "field": "source_url",
                            "message": "The page content did not look like a normal product or product-listing page.",
                            "code": "source_page_blocked_or_redirected",
                        }
                    ],
                },
            )
        )

        import asyncio

        prepared = asyncio.run(
            self.service.prepare_source_item(
                MarketplaceSourceImportRequest(
                    marketplace="mercadolivre",
                    source_url="https://shopee.com.br/Meias-Divertidas-de-Personagens-em-Algod%C3%A3o-Unissex-i.699219853.20534532925",
                )
            )
        )

        self.assertEqual(
            prepared["source_url"],
            "https://shopee.com.br/Meias-Divertidas-de-Personagens-em-Algod%C3%A3o-Unissex-i.699219853.20534532925",
        )
        self.assertEqual(
            prepared["extracted"]["title"],
            "Meias Divertidas de Personagens em Algodão Unissex",
        )
        self.assertEqual(
            prepared["item"]["title"],
            "Meias Divertidas de Personagens em Algodão Unissex",
        )
        self.assertEqual(prepared["item"]["available_quantity"], 1)
        self.assertIn("blocked server-side page fetch", prepared["notes"])

    def test_prepare_source_item_falls_back_to_url_only_import_for_blocked_canonical_shopee_product_page(self) -> None:
        self.service._fetch_source_page = AsyncMock(  # type: ignore[method-assign]
            side_effect=HTTPException(
                status_code=502,
                detail={
                    "summary": "The source page appears to be blocked, redirected, or promotional instead of a normal product page.",
                    "message": "Blocked by challenge page.",
                    "issues": [
                        {
                            "field": "source_url",
                            "message": "The page content did not look like a normal product or product-listing page.",
                            "code": "source_page_blocked_or_redirected",
                        }
                    ],
                },
            )
        )

        import asyncio

        prepared = asyncio.run(
            self.service.prepare_source_item(
                MarketplaceSourceImportRequest(
                    marketplace="mercadolivre",
                    source_url="https://shopee.com.br/product/699219853/20534532925",
                )
            )
        )

        self.assertEqual(
            prepared["source_url"],
            "https://shopee.com.br/product/699219853/20534532925",
        )
        self.assertEqual(prepared["extracted"]["title"], "Produto Shopee 20534532925")
        self.assertEqual(prepared["item"]["title"], "Produto Shopee 20534532925")
        self.assertEqual(prepared["item"]["available_quantity"], 1)
        self.assertIn("blocked server-side page fetch", prepared["notes"])

    def test_import_source_uses_fast_local_draft_when_source_fallback_was_needed(self) -> None:
        self.service._fetch_source_page = AsyncMock(  # type: ignore[method-assign]
            side_effect=HTTPException(
                status_code=502,
                detail={
                    "summary": "The source page appears to be blocked, redirected, or promotional instead of a normal product page.",
                    "message": "Blocked by challenge page.",
                    "issues": [
                        {
                            "field": "source_url",
                            "message": "The page content did not look like a normal product or product-listing page.",
                            "code": "source_page_blocked_or_redirected",
                        }
                    ],
                },
            )
        )
        self.service.draft_service.draft_listing_heuristic_only = AsyncMock(  # type: ignore[method-assign]
            return_value=self.service.draft_service._finalize_draft_response(
                self.service.draft_service._build_heuristic_draft(
                    MarketplaceListingDraftRequest(
                        marketplace="mercadolivre",
                        item={"title": "Produto Shopee 20534532925"},
                    )
                )
            )
        )
        self.service.draft_service.draft_listing = AsyncMock()  # type: ignore[method-assign]

        import asyncio

        response = asyncio.run(
            self.service.import_source(
                MarketplaceSourceImportRequest(
                    marketplace="mercadolivre",
                    source_url="https://shopee.com.br/product/699219853/20534532925",
                )
            )
        )

        self.service.draft_service.draft_listing_heuristic_only.assert_awaited_once()  # type: ignore[attr-defined]
        self.service.draft_service.draft_listing.assert_not_awaited()  # type: ignore[attr-defined]
        self.assertEqual(response.source_url, "https://shopee.com.br/product/699219853/20534532925")

    def test_direct_mercadolivre_up_url_is_treated_as_product_page(self) -> None:
        result = self.service.discover_source_urls_for_scan

        async def run():  # type: ignore[no-untyped-def]
            return await result(
                "https://www.mercadolivre.com.br/organizador-de-fios-e-cabos-baixo-mesa-oculto--05-mt-cnfe/up/MLBU1447303328?item_id=MLB5668094640"
            )

        import asyncio

        discovered = asyncio.run(run())

        self.assertTrue(discovered["is_product_page"])
        self.assertEqual(
            discovered["product_urls"][0],
            "https://www.mercadolivre.com.br/MLB5668094640",
        )
        self.assertEqual(
            discovered["product_links"][0]["title"],
            "organizador de fios e cabos baixo mesa oculto 05 mt cnfe",
        )

    def test_direct_aliexpress_item_url_fetches_page_when_url_has_no_title_slug(self) -> None:
        result = self.service.discover_source_urls_for_scan
        self.service._fetch_source_page = AsyncMock(  # type: ignore[method-assign]
            return_value=(
                """
                <html>
                  <head>
                    <meta property="og:title" content="Fone Bluetooth Gamer RGB" />
                  </head>
                </html>
                """,
                "https://pt.aliexpress.com/item/1005010149081308.html",
            )
        )

        async def run():  # type: ignore[no-untyped-def]
            return await result(
                "https://pt.aliexpress.com/item/1005010149081308.html?spm=abc&pdp_ext_f=%7B%22sku_id%22%3A%22123%22%7D"
            )

        import asyncio

        discovered = asyncio.run(run())

        self.assertTrue(discovered["is_product_page"])
        self.assertEqual(
            discovered["product_urls"][0],
            "https://pt.aliexpress.com/item/1005010149081308.html",
        )
        self.assertEqual(discovered["extracted"]["title"], "Fone Bluetooth Gamer RGB")
        self.assertEqual(discovered["product_links"][0]["title"], "Fone Bluetooth Gamer RGB")

    def test_canonical_product_url_unwraps_google_redirect_to_aliexpress_item(self) -> None:
        canonical = self.service._canonical_product_url(
            "https://www.google.com/url?q=https%3A%2F%2Fpt.aliexpress.com%2Fitem%2F1005006383798622.html%3Fspm%3Dabc&sa=U"
        )

        self.assertEqual(
            canonical,
            "https://pt.aliexpress.com/item/1005006383798622.html",
        )

    def test_aliexpress_embedded_dcdata_adds_images_and_price(self) -> None:
        extracted = self.service._extract_page_data(
            """
            <html>
              <head>
                <meta property="og:title" content="Depilador IPL com Resfriamento - AliExpress 6" />
                <meta property="og:image" content="https://ae01.alicdn.com/kf/primary.jpg" />
                <script>
                  window._d_c_.DCData = {
                    "imagePathList": [
                      "https://ae01.alicdn.com/kf/primary.jpg",
                      "https://ae01.alicdn.com/kf/secondary.jpg"
                    ],
                    "price": "199.90",
                    "currency": "BRL"
                  };
                </script>
              </head>
            </html>
            """,
            "https://pt.aliexpress.com/item/1005008987784225.html",
        )

        self.assertEqual(extracted["title"], "Depilador IPL com Resfriamento")
        self.assertEqual(
            extracted["images"],
            [
                "https://ae01.alicdn.com/kf/primary.jpg",
                "https://ae01.alicdn.com/kf/secondary.jpg",
            ],
        )
        self.assertEqual(extracted["price"], 199.9)
        self.assertEqual(extracted["currency_id"], "BRL")

    def test_extracts_aliexpress_mtop_jsonp_payload(self) -> None:
        extracted = self.service._extract_page_data(
            """
            mtopjsonp4({
              "data": {
                "result": {
                  "PRODUCT_TITLE": {
                    "text": "2.4G Wireless Mouse 2.4Ghz Gaming Mouse 6D Optical Wireless Mouse Slim Mini Noiseless Mice DPI1600 for Macbook PC Laptop"
                  },
                  "HEADER_IMAGE_PC": {
                    "imagePathList": [
                      "https://ae01.alicdn.com/kf/S0f2232b004fb48d6ab55d1e7a74f4f80f.jpg?has_lang=1&ver=2",
                      "https://ae01.alicdn.com/kf/S7c8b9cba44814f56827dec1895aa12856.jpg?has_lang=1&ver=2"
                    ]
                  },
                  "PRODUCT_PROP_PC": {
                    "showedProps": [
                      {"attrName": "Brand Name", "attrValue": "kebidumei"},
                      {"attrName": "Model Number", "attrValue": "M100"}
                    ]
                  },
                  "PRICE": {
                    "targetSkuPriceInfo": {
                      "originalPrice": {
                        "currency": "BRL",
                        "formatedAmount": "R$35,49",
                        "value": 35.49
                      },
                      "salePriceString": "R$5,99"
                    }
                  },
                  "GLOBAL_DATA": {
                    "globalData": {
                      "subject": "Fallback title",
                      "currencyCode": "BRL"
                    }
                  }
                }
              },
              "ret": ["SUCCESS::调用成功"]
            })
            """,
            "https://pt.aliexpress.com/item/1005006383798622.html",
        )

        self.assertEqual(
            extracted["title"],
            "2.4G Wireless Mouse 2.4Ghz Gaming Mouse 6D Optical Wireless Mouse Slim Mini Noiseless Mice DPI1600 for Macbook PC Laptop",
        )
        self.assertEqual(extracted["brand"], "kebidumei")
        self.assertEqual(extracted["model"], "M100")
        self.assertEqual(extracted["price"], 5.99)
        self.assertEqual(extracted["currency_id"], "BRL")
        self.assertEqual(
            extracted["images"],
            [
                "https://ae01.alicdn.com/kf/S0f2232b004fb48d6ab55d1e7a74f4f80f.jpg?has_lang=1&ver=2",
                "https://ae01.alicdn.com/kf/S7c8b9cba44814f56827dec1895aa12856.jpg?has_lang=1&ver=2",
            ],
        )

    def test_direct_aliexpress_item_url_falls_back_when_fetch_is_blocked(self) -> None:
        result = self.service.discover_source_urls_for_scan
        self.service._fetch_source_page = AsyncMock(  # type: ignore[method-assign]
            side_effect=HTTPException(status_code=502, detail={"summary": "blocked"})
        )

        async def run():  # type: ignore[no-untyped-def]
            return await result(
                "https://pt.aliexpress.com/item/1005010149081308.html?spm=abc&pdp_ext_f=%7B%22sku_id%22%3A%22123%22%7D"
            )

        import asyncio

        discovered = asyncio.run(run())

        self.assertTrue(discovered["is_product_page"])
        self.assertEqual(
            discovered["product_urls"][0],
            "https://pt.aliexpress.com/item/1005010149081308.html",
        )
        self.assertEqual(discovered["extracted"]["title"], "")
        self.assertEqual(discovered["product_links"][0]["title"], "")

    def test_aliexpress_jsonp_api_url_is_rejected_with_browser_token_hint(self) -> None:
        detail = self.service._browser_capture_only_detail(
            "https://acs.aliexpress.com/h5/mtop.aliexpress.pdp.pc.query/1.0/?api=mtop.aliexpress.pdp.pc.query&dataType=originaljsonp"
        )

        self.assertIsNotNone(detail)
        self.assertEqual(detail["issues"][0]["code"], "browser_token_api_url_not_supported")

    def test_seeded_demo_payload_is_ignored_during_source_import(self) -> None:
        payload = MarketplaceSourceImportRequest(
            marketplace="mercadolivre",
            source_url="https://pt.aliexpress.com/item/1005010744964802.html",
            item={
                "title": "Mouse Gamer RGB 7200 DPI USB",
                "category_id": "MLB1714",
                "price": 129.9,
                "currency_id": "BRL",
                "available_quantity": 10,
                "buying_mode": "buy_it_now",
                "listing_type_id": "gold_special",
                "condition": "new",
                "pictures": [{"source": "https://httpbin.org/image/jpeg"}],
                "attributes": [{"id": "BRAND", "value_name": "Logitech"}],
            },
            description_plain_text=(
                "Mouse gamer USB com iluminacao RGB, sensor preciso e uso ideal em notebook ou desktop."
            ),
            notes="Keep only verified claims and prefer a short title that is safer for Mercado Livre limits.",
        )

        item, description_plain_text, notes = self.service._build_imported_draft_input(
            payload,
            {
                "source_url": "https://pt.aliexpress.com/item/1005010744964802.html",
                "title": "",
                "description": "",
                "images": [],
                "brand": "",
                "model": "",
                "price": None,
                "currency_id": "",
            },
        )

        self.assertEqual(item, {"available_quantity": 1})
        self.assertIsNone(description_plain_text)
        self.assertEqual(
            notes,
            "Imported from source URL: https://pt.aliexpress.com/item/1005010744964802.html",
        )

    def test_import_forces_available_quantity_to_one(self) -> None:
        payload = MarketplaceSourceImportRequest(
            marketplace="mercadolivre",
            source_url="https://pt.aliexpress.com/item/1005008987784225.html",
            item={
                "title": "Produto Antigo",
                "available_quantity": 9,
                "currency_id": "BRL",
            },
        )

        item, _, _ = self.service._build_imported_draft_input(
            payload,
            {
                "source_url": "https://pt.aliexpress.com/item/1005008987784225.html",
                "title": "Novo Produto",
                "description": "",
                "images": [],
                "brand": "",
                "model": "",
                "price": None,
                "currency_id": "",
            },
        )

        self.assertEqual(item["available_quantity"], 1)

    def test_estimate_market_price_from_aliexpress_search_uses_sampled_product_pages(self) -> None:
        async def run():  # type: ignore[no-untyped-def]
            self.service.discover_source_urls_for_scan = AsyncMock(  # type: ignore[method-assign]
                return_value={
                    "source_url": "https://pt.aliexpress.com/w/wholesale-mouse-wireless.html?SearchText=mouse+wireless",
                    "product_links": [
                        {
                            "url": "https://pt.aliexpress.com/item/1005006383798622.html",
                            "title": "Mouse Sem Fio 1",
                        },
                        {
                            "url": "https://pt.aliexpress.com/item/1005006383798623.html",
                            "title": "Mouse Sem Fio 2",
                        },
                        {
                            "url": "https://pt.aliexpress.com/item/1005006383798624.html",
                            "title": "Mouse Sem Fio 3",
                        },
                    ],
                }
            )
            self.service._estimate_market_price_sample = AsyncMock(  # type: ignore[method-assign]
                side_effect=[
                    {
                        "source_url": "https://pt.aliexpress.com/item/1005006383798622.html",
                        "title": "Mouse Sem Fio 1",
                        "price": 49.9,
                        "currency_id": "BRL",
                    },
                    {
                        "source_url": "https://pt.aliexpress.com/item/1005006383798623.html",
                        "title": "Mouse Sem Fio 2",
                        "price": 59.9,
                        "currency_id": "BRL",
                    },
                    {
                        "source_url": "https://pt.aliexpress.com/item/1005006383798624.html",
                        "title": "Mouse Sem Fio 3",
                        "price": 199.9,
                        "currency_id": "BRL",
                    },
                ]
            )
            return await self.service.estimate_market_price_from_search(
                query="mouse wireless",
                source_marketplace="aliexpress",
                limit=3,
            )

        import asyncio

        result = asyncio.run(run())

        self.assertEqual(result["marketplace"], "aliexpress")
        self.assertEqual(result["currency_id"], "BRL")
        self.assertEqual(result["sample_count"], 3)
        self.assertEqual(result["median_price"], 59.9)
        self.assertEqual(result["suggested_price"], 59.9)
        self.assertEqual(
            result["sample_urls"],
            [
                "https://pt.aliexpress.com/item/1005006383798622.html",
                "https://pt.aliexpress.com/item/1005006383798623.html",
                "https://pt.aliexpress.com/item/1005006383798624.html",
            ],
        )

    def test_estimate_market_price_returns_warning_when_discovery_times_out(self) -> None:
        async def run():  # type: ignore[no-untyped-def]
            self.service.discover_source_urls_for_scan = AsyncMock(  # type: ignore[method-assign]
                side_effect=TimeoutError()
            )
            return await self.service.estimate_market_price_from_search(
                query="mouse wireless",
                source_marketplace="aliexpress",
                limit=3,
            )

        import asyncio

        result = asyncio.run(run())

        self.assertEqual(result["marketplace"], "aliexpress")
        self.assertEqual(result["sample_count"], 0)
        self.assertIsNone(result["suggested_price"])
        self.assertIn(
            "The source marketplace search page took too long to respond for price research. The draft continued without sampled price data.",
            result["warnings"],
        )

    def test_estimate_market_price_retries_aliexpress_discovery_with_google_search(self) -> None:
        async def run():  # type: ignore[no-untyped-def]
            self.service.discover_source_urls_for_scan = AsyncMock(  # type: ignore[method-assign]
                side_effect=[
                    TimeoutError(),
                    {
                        "source_url": "https://www.google.com/search?hl=pt-BR&num=10&q=site%3Apt.aliexpress.com%2Fitem+mouse+wireless",
                        "product_links": [
                            {
                                "url": "https://www.google.com/url?q=https%3A%2F%2Fpt.aliexpress.com%2Fitem%2F1005006383798622.html%3Fspm%3Dabc&sa=U",
                                "title": "Mouse Sem Fio 1",
                            },
                            {
                                "url": "https://www.google.com/url?q=https%3A%2F%2Fpt.aliexpress.com%2Fitem%2F1005006383798623.html%3Fspm%3Ddef&sa=U",
                                "title": "Mouse Sem Fio 2",
                            },
                        ],
                    },
                ]
            )
            self.service._estimate_market_price_sample = AsyncMock(  # type: ignore[method-assign]
                side_effect=[
                    {
                        "source_url": "https://pt.aliexpress.com/item/1005006383798622.html",
                        "title": "Mouse Sem Fio 1",
                        "price": 49.9,
                        "currency_id": "BRL",
                    },
                    {
                        "source_url": "https://pt.aliexpress.com/item/1005006383798623.html",
                        "title": "Mouse Sem Fio 2",
                        "price": 59.9,
                        "currency_id": "BRL",
                    },
                ]
            )
            return await self.service.estimate_market_price_from_search(
                query="mouse wireless",
                source_marketplace="aliexpress",
                limit=2,
            )

        import asyncio

        result = asyncio.run(run())

        self.assertTrue(result["search_url"].startswith("https://www.google.com/search?"))
        self.assertEqual(result["sample_count"], 2)
        self.assertEqual(result["suggested_price"], 54.9)
        self.assertIn(
            "Used Google site search to discover AliExpress product links because the direct marketplace search page was slow or unavailable.",
            result["warnings"],
        )
        discovery_calls = [
            call.args[0]
            for call in self.service.discover_source_urls_for_scan.await_args_list
        ]
        self.assertTrue(
            discovery_calls[0].startswith("https://pt.aliexpress.com/w/wholesale-")
        )
        self.assertTrue(
            discovery_calls[1].startswith("https://www.google.com/search?")
        )

    def test_estimate_market_price_uses_captured_source_items_before_search_page(self) -> None:
        async def run():  # type: ignore[no-untyped-def]
            self.service.discover_source_urls_for_scan = AsyncMock(  # type: ignore[method-assign]
                side_effect=AssertionError("search page should not be used when captured source items are available")
            )
            self.service._estimate_market_price_sample = AsyncMock(  # type: ignore[method-assign]
                side_effect=[
                    {
                        "source_url": "https://pt.aliexpress.com/item/1005006383798622.html",
                        "title": "Mouse Sem Fio 1",
                        "price": 49.9,
                        "currency_id": "BRL",
                    },
                    {
                        "source_url": "https://pt.aliexpress.com/item/1005006383798623.html",
                        "title": "Mouse Sem Fio 2",
                        "price": 59.9,
                        "currency_id": "BRL",
                    },
                ]
            )
            return await self.service.estimate_market_price_from_search(
                query="mouse wireless",
                source_marketplace="aliexpress",
                limit=2,
                captured_source_items=[
                    {
                        "source_url": "https://pt.aliexpress.com/item/1005006383798622.html?spm=abc",
                        "title": "Mouse Sem Fio 1",
                    },
                    {
                        "source_url": "https://pt.aliexpress.com/item/1005006383798623.html?spm=def",
                        "title": "Mouse Sem Fio 2",
                    },
                ],
            )

        import asyncio

        result = asyncio.run(run())

        self.assertEqual(result["marketplace"], "aliexpress")
        self.assertEqual(result["sample_count"], 2)
        self.assertEqual(result["suggested_price"], 54.9)
        self.assertEqual(
            result["sample_urls"],
            [
                "https://pt.aliexpress.com/item/1005006383798622.html",
                "https://pt.aliexpress.com/item/1005006383798623.html",
            ],
        )
        self.assertIn(
            "Used browser-captured source product URLs for price research instead of a server-side marketplace search page.",
            result["warnings"],
        )


if __name__ == "__main__":
    unittest.main()
