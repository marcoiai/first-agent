from __future__ import annotations

import asyncio
import sys
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from schemas import (
    MarketplaceListingDraftAttributeSuggestion,
    MarketplaceListingDraftRequest,
    MarketplaceListingDraftResponse,
)
from services.marketplace_listing_draft_service import MarketplaceListingDraftService


class MarketplaceDraftLearningTests(unittest.TestCase):
    def setUp(self) -> None:
        self.service = MarketplaceListingDraftService()

    def _build_draft(self, title: str) -> MarketplaceListingDraftResponse:
        return MarketplaceListingDraftResponse(
            marketplace="mercadolivre",
            source="heuristic",
            title=title,
            description_plain_text="",
            draft_item={
                "title": title,
                "category_id": "MLB9999",
                "attributes": [
                    {"id": "BRAND", "value_name": "FooBar"},
                    {"id": "MODEL", "value_name": "X220"},
                ],
            },
        )

    def test_learning_auto_fills_missing_required_attribute_into_payload(self) -> None:
        draft = self._build_draft("Secador FooBar X220 220V")

        updated = self.service._apply_learning_signals(
            draft,
            {
                "required_attribute_ids": ["VOLTAGE"],
                "learned_attribute_values": {
                    "VOLTAGE": {
                        "name": "Voltagem",
                        "value": "220V",
                        "record_count": 1,
                    }
                },
            },
        )

        voltage_attributes = [
            attribute
            for attribute in updated.draft_item.get("attributes", [])
            if attribute.get("id") == "VOLTAGE"
        ]
        self.assertEqual(len(voltage_attributes), 1)
        self.assertEqual(voltage_attributes[0].get("value_name"), "220V")
        self.assertTrue(any(suggestion.name == "Voltagem" for suggestion in updated.suggested_attributes))
        self.assertTrue(
            any("written into the draft payload automatically" in rationale for rationale in updated.rationale)
        )
        self.assertTrue(
            any("auto-filled Voltagem" in warning for warning in updated.warnings)
        )

    def test_learning_auto_fills_required_attribute_even_without_title_hint(self) -> None:
        draft = self._build_draft("Secador FooBar X220")

        updated = self.service._apply_learning_signals(
            draft,
            {
                "required_attribute_ids": ["VOLTAGE"],
                "learned_attribute_values": {
                    "VOLTAGE": {
                        "name": "Voltagem",
                        "value": "220V",
                        "record_count": 1,
                    }
                },
            },
        )

        self.assertTrue(
            any(attribute.get("id") == "VOLTAGE" for attribute in updated.draft_item.get("attributes", []))
        )
        self.assertTrue(any(suggestion.name == "Voltagem" for suggestion in updated.suggested_attributes))
        self.assertTrue(
            any("auto-filled Voltagem" in warning for warning in updated.warnings)
        )

    def test_category_requirements_apply_learned_value_into_payload(self) -> None:
        draft = self._build_draft("Secador FooBar X220")

        updated = self.service._apply_category_requirements(
            draft,
            {
                "preflight": {
                    "missing_required_attributes": [
                        {"id": "VOLTAGE", "name": "Voltagem"},
                    ],
                    "missing_conditional_required_attributes": [],
                },
                "normalized_item": draft.draft_item,
            },
            learning_signals={
                "learned_attribute_values": {
                    "VOLTAGE": {
                        "name": "Voltagem",
                        "value": "220V",
                        "record_count": 1,
                    }
                }
            },
        )

        self.assertTrue(
            any(attribute.get("id") == "VOLTAGE" and attribute.get("value_name") == "220V"
                for attribute in updated.draft_item.get("attributes", []))
        )
        self.assertFalse(
            any("still need values for" in warning and "Voltagem" in warning for warning in updated.warnings)
        )

    def test_predicted_category_is_written_into_draft_payload(self) -> None:
        draft = self._build_draft("Depilador IPL Ice Cool 999999 Flashes")
        draft.draft_item.pop("category_id", None)
        payload = MarketplaceListingDraftRequest(
            marketplace="mercadolivre",
            item={"title": "Depilador IPL Ice Cool 999999 Flashes"},
            description_plain_text=None,
            notes=None,
        )

        with patch.object(
            self.service,
            "_predict_category_candidates",
            AsyncMock(
                return_value=[
                    {"category_id": "MLB1234", "category_name": "Depiladores"},
                    {"category_id": "MLB9999", "category_name": "Beleza"},
                ]
            ),
        ):
            updated = asyncio.run(self.service._apply_predicted_category(payload, draft))

        self.assertEqual(updated.draft_item.get("category_id"), "MLB1234")
        self.assertTrue(
            any("Depiladores (MLB1234)" in warning for warning in updated.warnings)
        )

    def test_category_prediction_search_title_prefers_device_language_for_ipl(self) -> None:
        query = self.service._category_prediction_search_title(
            "Remoção de pelos IPL com resfriamento de gelo dispositivo removedor de pelos indolor"
        )

        self.assertEqual(query, "Aparelho Depilador IPL Com Resfriamento Indolor")

    def test_draft_listing_uses_predicted_category_before_requirements_lookup(self) -> None:
        seen_category_ids: list[str] = []
        payload = MarketplaceListingDraftRequest(
            marketplace="mercadolivre",
            item={"title": "Depilador IPL Ice Cool 999999 Flashes"},
            description_plain_text=None,
            notes=None,
        )

        async def fake_requirements(
            request: MarketplaceListingDraftRequest,
            draft_item: dict[str, object],
        ) -> dict[str, object]:
            seen_category_ids.append(str(draft_item.get("category_id") or ""))
            return {}

        with patch.object(
            self.service,
            "_predict_category_candidates",
            AsyncMock(return_value=[{"category_id": "MLB1234", "category_name": "Depiladores"}]),
        ), patch.object(
            self.service,
            "_get_category_requirements",
            AsyncMock(side_effect=fake_requirements),
        ), patch.object(
            self.service,
            "_get_gtin_analysis",
            AsyncMock(return_value={}),
        ), patch(
            "services.marketplace_listing_draft_service.get_openai_client",
            return_value=None,
        ):
            result = asyncio.run(self.service.draft_listing(payload))

        self.assertEqual(seen_category_ids, ["MLB1234"])
        self.assertEqual(result.draft_item.get("category_id"), "MLB1234")

    def test_finalize_draft_response_syncs_title_and_category_into_payload(self) -> None:
        draft = MarketplaceListingDraftResponse(
            marketplace="mercadolivre",
            source="heuristic",
            title="Depilador IPL Atualizado",
            description_plain_text="",
            draft_item={"title": "Titulo antigo"},
            preflight={"category_id": "MLB277474"},
        )

        updated = self.service._finalize_draft_response(draft)

        self.assertEqual(updated.draft_item.get("title"), "Depilador IPL Atualizado")
        self.assertEqual(updated.draft_item.get("category_id"), "MLB277474")
        self.assertEqual(updated.draft_item.get("currency_id"), "BRL")
        self.assertEqual(updated.draft_item.get("available_quantity"), 10)
        self.assertEqual(updated.draft_item.get("buying_mode"), "buy_it_now")
        self.assertEqual(updated.draft_item.get("listing_type_id"), "gold_special")
        self.assertEqual(updated.draft_item.get("condition"), "new")
        self.assertTrue(
            any("selected target marketplace is Mercado Livre" in rationale for rationale in updated.rationale)
        )

    def test_finalize_draft_response_builds_richer_shopee_scaffold(self) -> None:
        draft = MarketplaceListingDraftResponse(
            marketplace="shopee",
            source="heuristic",
            title="Meias Divertidas Algodão Unissex Personagens",
            description_plain_text="Meias divertidas em algodão para uso casual.",
            draft_item={
                "title": "Meias Divertidas Algodão Unissex Personagens",
                "price": 19.9,
                "source_url": "https://shopee.com.br/product/699219853/20534532925",
                "pictures": [
                    {"source": "https://cf.shopee.com.br/file/example-image-1.jpg"},
                    {"source": "https://cf.shopee.com.br/file/example-image-2.jpg"},
                ],
            },
        )

        updated = self.service._finalize_draft_response(draft)

        self.assertEqual(updated.draft_item.get("title"), "Meias Divertidas Algodão Unissex Personagens")
        self.assertEqual(updated.draft_item.get("item_name"), "Meias Divertidas Algodão Unissex Personagens")
        self.assertEqual(updated.draft_item.get("description"), "Meias divertidas em algodão para uso casual.")
        self.assertEqual(updated.draft_item.get("currency_id"), "BRL")
        self.assertEqual(updated.draft_item.get("available_quantity"), 1)
        self.assertEqual(updated.draft_item.get("stock"), 1)
        self.assertEqual(updated.draft_item.get("condition"), "NEW")
        self.assertEqual(updated.draft_item.get("status"), "NORMAL")
        self.assertEqual(updated.draft_item.get("stock_info", {}).get("seller_stock"), 1)
        self.assertEqual(updated.draft_item.get("price"), 19.9)
        self.assertEqual(updated.draft_item.get("price_info", {}).get("current_price"), 19.9)
        self.assertEqual(updated.draft_item.get("price_info", {}).get("currency"), "BRL")
        self.assertEqual(
            updated.draft_item.get("image_info", {}).get("image_url_list"),
            [
                "https://cf.shopee.com.br/file/example-image-1.jpg",
                "https://cf.shopee.com.br/file/example-image-2.jpg",
            ],
        )
        self.assertEqual(
            updated.draft_item.get("image", {}).get("image_url_list"),
            [
                "https://cf.shopee.com.br/file/example-image-1.jpg",
                "https://cf.shopee.com.br/file/example-image-2.jpg",
            ],
        )
        self.assertEqual(updated.draft_item.get("attributes", {}).get("material"), "cotton")
        self.assertEqual(updated.draft_item.get("attributes", {}).get("gender"), "unisex")
        self.assertEqual(updated.draft_item.get("attributes", {}).get("currency_id"), "BRL")
        self.assertEqual(
            updated.draft_item.get("attributes", {}).get("source_url"),
            "https://shopee.com.br/product/699219853/20534532925",
        )
        self.assertTrue(updated.draft_item.get("attributes", {}).get("public_listing"))
        self.assertEqual(
            updated.draft_item.get("attributes", {}).get("pictures"),
            [
                {"source": "https://cf.shopee.com.br/file/example-image-1.jpg"},
                {"source": "https://cf.shopee.com.br/file/example-image-2.jpg"},
            ],
        )
        self.assertIsNone(updated.draft_item.get("attribute_list"))
        self.assertTrue(
            any("Shopee-oriented scaffold fields" in rationale for rationale in updated.rationale)
        )
        self.assertTrue(
            any("mirrored into a Shopee item structure" in rationale for rationale in updated.rationale)
        )
        self.assertTrue(
            any("image_id_list is still empty" in warning for warning in updated.warnings)
        )
        self.assertTrue(
            any("category attribute metadata was not loaded" in warning for warning in updated.warnings)
        )

    def test_marketplace_draft_prompt_intro_uses_selected_marketplace(self) -> None:
        self.assertEqual(
            self.service._marketplace_draft_prompt_intro("mercadolivre"),
            "Improve this Mercado Livre listing draft.",
        )
        self.assertEqual(
            self.service._marketplace_draft_prompt_intro("shopee"),
            "Improve this Shopee listing draft.",
        )

    def test_finalize_draft_response_applies_shopee_suggested_attributes_into_payload(self) -> None:
        draft = MarketplaceListingDraftResponse(
            marketplace="shopee",
            source="openai",
            title="Meias Divertidas Personagens",
            description_plain_text="Meias casuais para uso diario.",
            draft_item={
                "title": "Meias Divertidas Personagens",
                "price": 19.9,
            },
            suggested_attributes=[
                MarketplaceListingDraftAttributeSuggestion(name="Gênero", value="Unissex"),
                MarketplaceListingDraftAttributeSuggestion(name="Material principal", value="Algodão"),
                MarketplaceListingDraftAttributeSuggestion(name="Tipo de meia", value="Cano curto"),
                MarketplaceListingDraftAttributeSuggestion(name="Desenho da meia", value="Personagens"),
            ],
        )

        updated = self.service._finalize_draft_response(draft)

        self.assertEqual(updated.draft_item.get("attributes", {}).get("gender"), "unisex")
        self.assertEqual(updated.draft_item.get("attributes", {}).get("material"), "cotton")
        self.assertEqual(updated.draft_item.get("attributes", {}).get("sock_type"), "Cano curto")
        self.assertEqual(updated.draft_item.get("attributes", {}).get("sock_pattern"), "Personagens")
        self.assertIsNone(updated.draft_item.get("attribute_list"))
        self.assertTrue(
            any("written into the payload attributes map" in rationale for rationale in updated.rationale)
        )
        self.assertTrue(
            any("category attribute metadata was not loaded" in warning for warning in updated.warnings)
        )

    def test_finalize_draft_response_builds_shopee_attribute_list_only_when_category_metadata_exists(self) -> None:
        draft = MarketplaceListingDraftResponse(
            marketplace="shopee",
            source="heuristic",
            title="Meias Divertidas Algodão Unissex Personagens",
            description_plain_text="Meias divertidas em algodão para uso casual.",
            draft_item={
                "title": "Meias Divertidas Algodão Unissex Personagens",
                "price": 19.9,
                "category_attribute_requirements": [
                    {
                        "attribute_id": 101,
                        "name": "Material principal",
                        "allow_free_text": True,
                    },
                    {
                        "attribute_id": 102,
                        "name": "Gênero",
                        "allowed_values": ["unisex", "female", "male"],
                    },
                ],
            },
            suggested_attributes=[
                MarketplaceListingDraftAttributeSuggestion(name="Material principal", value="Algodão"),
                MarketplaceListingDraftAttributeSuggestion(name="Gênero", value="Unissex"),
            ],
        )

        updated = self.service._finalize_draft_response(draft)

        self.assertEqual(
            updated.draft_item.get("attribute_list"),
            [
                {"attribute_id": 101, "attribute_value_list": [{"value_name": "cotton"}]},
                {"attribute_id": 102, "attribute_value_list": [{"value_name": "unisex"}]},
            ],
        )
        self.assertFalse(
            any("category attribute metadata was not loaded" in warning for warning in updated.warnings)
        )


if __name__ == "__main__":
    unittest.main()
