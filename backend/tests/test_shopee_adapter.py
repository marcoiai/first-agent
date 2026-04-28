from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import HTTPException

from schemas import ListingWorkflowRequest
from services.marketplace_adapters.shopee import ShopeeAdapter


class ShopeeAdapterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        settings_patcher = patch(
            "services.marketplace_adapters.shopee.get_settings",
            return_value=SimpleNamespace(),
        )
        self.addCleanup(settings_patcher.stop)
        settings_patcher.start()

    def test_normalize_listing_reference_accepts_seo_url(self) -> None:
        adapter = ShopeeAdapter()

        normalized = adapter._normalize_listing_reference(
            "https://shopee.com.br/Mouse-Wireless-Gamer-i.123456789.987654321"
        )

        self.assertEqual(
            normalized,
            "https://shopee.com.br/product/123456789/987654321",
        )

    def test_normalize_listing_reference_accepts_shop_and_item_pair(self) -> None:
        adapter = ShopeeAdapter()

        normalized = adapter._normalize_listing_reference("123456789/987654321")

        self.assertEqual(
            normalized,
            "https://shopee.com.br/product/123456789/987654321",
        )

    async def test_get_listing_maps_public_product_page_into_adapter_shape(self) -> None:
        source_import_service = SimpleNamespace(
            _canonical_product_url=lambda url: "https://shopee.com.br/product/123456789/987654321",
            _fetch_source_page=AsyncMock(
                return_value=(
                    "<html></html>",
                    "https://shopee.com.br/product/123456789/987654321?from=share",
                )
            ),
            _extract_page_data=lambda html_text, source_url: {
                "title": "Mouse Wireless Gamer 2.4G",
                "description": "Mouse sem fio recarregavel.",
                "brand": "kebidumei",
                "model": "M-24G",
                "price": 35.49,
                "currency_id": "BRL",
                "images": [
                    "https://cf.shopee.com.br/file/example-image-1.jpg",
                    "https://cf.shopee.com.br/file/example-image-2.jpg",
                ],
            },
            _guess_product_title_from_url=lambda source_url: "",
        )
        adapter = ShopeeAdapter(source_import_service=source_import_service)

        item = await adapter.get_listing("123456789/987654321")

        self.assertEqual(item["item_id"], "987654321")
        self.assertEqual(item["shop_id"], "123456789")
        self.assertEqual(item["item_name"], "Mouse Wireless Gamer 2.4G")
        self.assertEqual(item["price_info"]["current_price"], 35.49)
        self.assertEqual(item["price_info"]["currency"], "BRL")
        self.assertEqual(item["source_url"], "https://shopee.com.br/product/123456789/987654321")
        self.assertEqual(
            item["image_info"]["image_url_list"],
            [
                "https://cf.shopee.com.br/file/example-image-1.jpg",
                "https://cf.shopee.com.br/file/example-image-2.jpg",
            ],
        )

    async def test_get_listing_requires_public_price(self) -> None:
        source_import_service = SimpleNamespace(
            _canonical_product_url=lambda url: "https://shopee.com.br/product/123456789/987654321",
            _fetch_source_page=AsyncMock(
                return_value=(
                    "<html></html>",
                    "https://shopee.com.br/product/123456789/987654321",
                )
            ),
            _extract_page_data=lambda html_text, source_url: {
                "title": "Mouse Wireless Gamer 2.4G",
                "description": "Mouse sem fio recarregavel.",
                "brand": "kebidumei",
                "model": "M-24G",
                "price": None,
                "currency_id": "BRL",
                "images": [],
            },
            _guess_product_title_from_url=lambda source_url: "",
        )
        adapter = ShopeeAdapter(source_import_service=source_import_service)

        with self.assertRaises(HTTPException) as context:
            await adapter.get_listing("123456789/987654321")

        self.assertEqual(context.exception.status_code, 422)
        self.assertIn("reliable numeric price", str(context.exception.detail))

    async def test_to_listing_context_keeps_public_listing_metadata(self) -> None:
        adapter = ShopeeAdapter(
            source_import_service=SimpleNamespace(
                _canonical_product_url=lambda url: url,
            )
        )

        context = adapter.to_listing_context(
            {
                "item_id": "987654321",
                "shop_id": "123456789",
                "item_name": "Mouse Wireless Gamer 2.4G",
                "category_id": "unknown",
                "price_info": {"current_price": 35.49, "currency": "BRL"},
                "stock_info": {"seller_stock": 0},
                "image_info": {
                    "image_url_list": ["https://cf.shopee.com.br/file/example-image-1.jpg"]
                },
                "source_url": "https://shopee.com.br/product/123456789/987654321",
                "attributes": {"brand": "kebidumei", "public_listing": True},
            },
            ListingWorkflowRequest(
                marketplace="shopee",
                listing_id="987654321",
                cost=12.0,
                competitor_prices=[39.9],
                views_last_7d=5,
                sales_last_30d=2,
                conversion_rate=0.04,
                business_goal="maximize_profit_and_engagement",
            ),
        )

        self.assertEqual(context.marketplace, "shopee")
        self.assertEqual(context.listing_id, "987654321")
        self.assertEqual(context.price, 35.49)
        self.assertEqual(context.attributes["shop_id"], "123456789")
        self.assertEqual(
            context.attributes["pictures"],
            [{"source": "https://cf.shopee.com.br/file/example-image-1.jpg"}],
        )


if __name__ == "__main__":
    unittest.main()
