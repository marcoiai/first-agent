from __future__ import annotations

import asyncio
import sys
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from routes.catalog import router as catalog_router
from schemas import (
    MarketplaceIdeaDraftRequest,
    MarketplaceIdeaDraftResponse,
    MarketplaceIdeaPriceAnalysis,
    MarketplaceListingDraftResponse,
)
from services.catalog_service import CatalogService


class MarketplaceIdeaDraftServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_draft_marketplace_idea_seeds_category_price_and_quantity(self) -> None:
        service = CatalogService()
        service.draft_marketplace_listing = AsyncMock(  # type: ignore[method-assign]
            return_value=MarketplaceListingDraftResponse(
                marketplace="mercadolivre",
                source="heuristic",
                title="Mouse Sem Fio",
                description_plain_text="Descricao base",
                draft_item={
                    "title": "Mouse Sem Fio",
                    "category_id": "MLB1714",
                    "price": 59.9,
                    "currency_id": "BRL",
                    "available_quantity": 1,
                },
                warnings=[],
                rationale=[],
            )
        )
        fake_adapter = type("FakeAdapter", (), {})()
        fake_adapter.predict_categories = AsyncMock(
            return_value=[{"category_id": "MLB1714", "category_name": "Mouses"}]
        )
        service.source_import_service.estimate_market_price_from_search = AsyncMock(  # type: ignore[method-assign]
            return_value={
                "marketplace": "aliexpress",
                "query": "mouse wireless",
                "source": "source_marketplace_search",
                "search_url": "https://pt.aliexpress.com/w/wholesale-mouse-wireless.html?SearchText=mouse+wireless",
                "currency_id": "BRL",
                "category_id": None,
                "category_name": None,
                "sample_count": 8,
                "average_price": 61.23,
                "median_price": 59.9,
                "min_price": 39.9,
                "max_price": 89.9,
                "suggested_price": 59.9,
                "example_titles": ["Mouse Sem Fio 2.4G", "Mouse Wireless USB"],
                "sample_urls": [
                    "https://pt.aliexpress.com/item/1005006383798622.html",
                ],
                "warnings": ["Extreme price outliers were ignored before calculating the suggested price."],
            }
        )

        with patch("services.catalog_service.get_marketplace_adapter", return_value=fake_adapter):
            result = await service.draft_marketplace_idea(
                MarketplaceIdeaDraftRequest(
                    marketplace="mercadolivre",
                    product_idea="mouse wireless",
                )
            )

        self.assertEqual(result.product_idea, "mouse wireless")
        self.assertIsNotNone(result.market_analysis)
        self.assertEqual(result.market_analysis.marketplace, "aliexpress")
        self.assertEqual(result.market_analysis.suggested_price, 59.9)
        self.assertIn(
            "This generic draft does not include product images yet. Add real public image URLs before validation or publish.",
            result.draft.warnings,
        )
        self.assertIn(
            "Extreme price outliers were ignored before calculating the suggested price.",
            result.draft.warnings,
        )

        draft_request = service.draft_marketplace_listing.await_args.args[0]
        self.assertEqual(draft_request.marketplace, "mercadolivre")
        self.assertEqual(draft_request.refinement_origin, "idea-draft")
        self.assertEqual(draft_request.item["title"], "mouse wireless")
        self.assertEqual(draft_request.item["category_id"], "MLB1714")
        self.assertEqual(draft_request.item["price"], 59.9)
        self.assertEqual(draft_request.item["available_quantity"], 1)
        self.assertIn("generic product idea: mouse wireless", draft_request.notes.lower())
        self.assertIn("source-marketplace scan on aliexpress suggested price 59.90 brl", draft_request.notes.lower())

    async def test_draft_marketplace_idea_continues_after_price_research_timeout(self) -> None:
        service = CatalogService()
        service.draft_marketplace_listing = AsyncMock(  # type: ignore[method-assign]
            return_value=MarketplaceListingDraftResponse(
                marketplace="mercadolivre",
                source="heuristic",
                title="Mouse Sem Fio",
                description_plain_text="Descricao base",
                draft_item={
                    "title": "Mouse Sem Fio",
                    "category_id": "MLB1714",
                    "available_quantity": 1,
                },
                warnings=[],
                rationale=[],
            )
        )
        fake_adapter = type("FakeAdapter", (), {})()
        fake_adapter.predict_categories = AsyncMock(
            return_value=[{"category_id": "MLB1714", "category_name": "Mouses"}]
        )
        service.source_import_service.estimate_market_price_from_search = AsyncMock(  # type: ignore[method-assign]
            side_effect=asyncio.TimeoutError()
        )

        with patch("services.catalog_service.get_marketplace_adapter", return_value=fake_adapter):
            result = await service.draft_marketplace_idea(
                MarketplaceIdeaDraftRequest(
                    marketplace="mercadolivre",
                    product_idea="mouse wireless",
                )
            )

        self.assertIsNone(result.market_analysis)
        self.assertIn(
            "Source-marketplace price research timed out after about 20 seconds, so the draft continued without sampled price data.",
            result.draft.warnings,
        )
        draft_request = service.draft_marketplace_listing.await_args.args[0]
        self.assertEqual(draft_request.item["category_id"], "MLB1714")
        self.assertEqual(draft_request.item["available_quantity"], 1)

    async def test_draft_marketplace_idea_passes_captured_source_items_to_price_research(self) -> None:
        service = CatalogService()
        service.draft_marketplace_listing = AsyncMock(  # type: ignore[method-assign]
            return_value=MarketplaceListingDraftResponse(
                marketplace="mercadolivre",
                source="heuristic",
                title="Mouse Sem Fio",
                description_plain_text="Descricao base",
                draft_item={
                    "title": "Mouse Sem Fio",
                    "category_id": "MLB1714",
                    "available_quantity": 1,
                },
                warnings=[],
                rationale=[],
            )
        )
        fake_adapter = type("FakeAdapter", (), {})()
        fake_adapter.predict_categories = AsyncMock(
            return_value=[{"category_id": "MLB1714", "category_name": "Mouses"}]
        )
        service.source_import_service.estimate_market_price_from_search = AsyncMock(  # type: ignore[method-assign]
            return_value=None
        )

        with patch("services.catalog_service.get_marketplace_adapter", return_value=fake_adapter):
            await service.draft_marketplace_idea(
                MarketplaceIdeaDraftRequest(
                    marketplace="mercadolivre",
                    product_idea="mouse wireless",
                    captured_source_items=[
                        {
                            "source_url": "https://pt.aliexpress.com/item/1005006383798622.html",
                            "title": "Mouse Sem Fio 1",
                        }
                    ],
                )
            )

        price_research_call = service.source_import_service.estimate_market_price_from_search.await_args.kwargs
        self.assertEqual(
            price_research_call["captured_source_items"],
            [
                {
                    "source_url": "https://pt.aliexpress.com/item/1005006383798622.html",
                    "title": "Mouse Sem Fio 1",
                    "image_url": None,
                    "source_page_url": None,
                    "source_page_title": None,
                }
            ],
        )


class MarketplaceIdeaDraftRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        app = FastAPI()
        app.include_router(catalog_router)
        self.client = TestClient(app)

    def test_route_exposes_product_idea_draft_endpoint(self) -> None:
        mocked_response = MarketplaceIdeaDraftResponse(
            marketplace="mercadolivre",
            product_idea="mouse wireless",
            market_analysis=MarketplaceIdeaPriceAnalysis(
                marketplace="aliexpress",
                query="mouse wireless",
                source="source_marketplace_search",
                search_url="https://pt.aliexpress.com/w/wholesale-mouse-wireless.html?SearchText=mouse+wireless",
                currency_id="BRL",
                category_id=None,
                category_name=None,
                sample_count=5,
                suggested_price=59.9,
                average_price=61.2,
                median_price=59.9,
                min_price=45.0,
                max_price=79.9,
                example_titles=["Mouse Sem Fio Gamer"],
                sample_urls=["https://pt.aliexpress.com/item/1005006383798622.html"],
            ),
            draft=MarketplaceListingDraftResponse(
                marketplace="mercadolivre",
                source="heuristic",
                title="Mouse Sem Fio",
                description_plain_text="Descricao base",
                draft_item={"title": "Mouse Sem Fio", "price": 59.9},
                warnings=[],
                rationale=[],
            ),
        )

        with patch(
            "routes.catalog.service.draft_marketplace_idea",
            new=AsyncMock(return_value=mocked_response),
        ) as draft_idea:
            response = self.client.post(
                "/catalog/draft-marketplace-idea",
                json={"marketplace": "mercadolivre", "product_idea": "mouse wireless"},
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["product_idea"], "mouse wireless")
        self.assertEqual(body["market_analysis"]["marketplace"], "aliexpress")
        self.assertEqual(body["market_analysis"]["suggested_price"], 59.9)
        self.assertEqual(body["draft"]["title"], "Mouse Sem Fio")
        draft_idea.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
