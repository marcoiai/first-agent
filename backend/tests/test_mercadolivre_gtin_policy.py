from __future__ import annotations

import sys
from pathlib import Path
import unittest
from unittest.mock import AsyncMock

from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.marketplace_adapters.mercadolivre import MercadoLivreAdapter


class MercadoLivreGtinPolicyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.adapter = MercadoLivreAdapter()

    def _definition_by_id(self, *, brand_required: bool = False) -> dict[str, dict]:
        return {
            "GTIN": {
                "id": "GTIN",
                "name": "Código universal de produto",
                "value_type": "string",
                "tags": {"conditional_required": True},
            },
            "EMPTY_GTIN_REASON": {
                "id": "EMPTY_GTIN_REASON",
                "name": "Motivo de GTIN vazio",
                "value_type": "list",
                "tags": {"conditional_required": True},
                "values": [
                    {"id": "17055158", "name": "Artesanal"},
                    {"id": "17055159", "name": "Kit ou pack"},
                    {"id": "17055160", "name": "Personalizado"},
                    {"id": "17055161", "name": "Usado"},
                    {"id": "17055162", "name": "Sem código de barras"},
                ],
            },
            "BRAND": {
                "id": "BRAND",
                "name": "Marca",
                "value_type": "string",
                "tags": {"required": brand_required},
            },
        }

    @staticmethod
    def _attribute(item: dict, attribute_id: str) -> dict | None:
        for attribute in item.get("attributes", []):
            if not isinstance(attribute, dict):
                continue
            if str(attribute.get("id") or "").strip().upper() == attribute_id.upper():
                return attribute
        return None

    def _normalize(self, item: dict, *, brand_required: bool = False) -> tuple[dict, dict]:
        definitions = self._definition_by_id(brand_required=brand_required)
        normalized, gtin_metadata = self.adapter._apply_gtin_defaults(item, definitions)
        normalized, brand_metadata = self.adapter._apply_brand_defaults(normalized, definitions)
        return normalized, {**gtin_metadata, **brand_metadata}

    def test_valid_gtin_keeps_identifier_and_drops_reason(self) -> None:
        item = {
            "title": "QCY T13",
            "attributes": [
                {"id": "GTIN", "value_name": "7891234567890"},
                {"id": "EMPTY_GTIN_REASON", "value_id": "17055162"},
            ],
        }

        normalized, metadata = self._normalize(item)

        self.assertEqual(self._attribute(normalized, "GTIN")["value_name"], "7891234567890")
        self.assertIsNone(self._attribute(normalized, "EMPTY_GTIN_REASON"))
        self.assertTrue(metadata["has_gtin"])
        self.assertTrue(metadata["gtin_reason_conflict_resolved"])

    def test_missing_gtin_uses_empty_gtin_reason_mapping(self) -> None:
        item = {
            "title": "Aparador portátil",
            "ean": "",
            "empty_gtin_reason": "sem_codigo_de_barras",
            "attributes": [],
        }

        normalized, metadata = self._normalize(item)

        reason = self._attribute(normalized, "EMPTY_GTIN_REASON")
        self.assertIsNotNone(reason)
        self.assertEqual(reason["value_id"], "17055162")
        self.assertNotIn("ean", normalized)
        self.assertFalse(metadata["has_gtin"])
        self.assertEqual(metadata["empty_gtin_reason_value_id"], "17055162")

    def test_missing_gtin_uses_category_specific_reason_option_when_ids_differ(self) -> None:
        definitions = self._definition_by_id()
        definitions["EMPTY_GTIN_REASON"]["values"] = [
            {"id": "17055158", "name": "O produto é uma peça artesanal"},
            {"id": "17055159", "name": "O produto é um kit ou pack"},
            {"id": "17055160", "name": "O produto não tem código cadastrado"},
            {"id": "17055161", "name": "Outro motivo"},
        ]
        item = {
            "title": "Controle sem fio 2.4G",
            "empty_gtin_reason": "sem_codigo_de_barras",
            "attributes": [],
        }

        normalized, metadata = self.adapter._apply_gtin_defaults(item, definitions)

        reason = self._attribute(normalized, "EMPTY_GTIN_REASON")
        self.assertIsNotNone(reason)
        self.assertEqual(reason["value_id"], "17055160")
        self.assertEqual(reason["value_name"], "O produto não tem código cadastrado")
        self.assertEqual(metadata["empty_gtin_reason_value_id"], "17055160")

    def test_conflicting_gtin_and_empty_gtin_reason_never_ship_together(self) -> None:
        item = {
            "title": "Mouse Logitech",
            "gtin": "7891234567890",
            "empty_gtin_reason": "usado",
            "attributes": [],
        }

        normalized, metadata = self._normalize(item)

        gtin = self._attribute(normalized, "GTIN")
        self.assertIsNotNone(gtin)
        self.assertEqual(gtin["value_name"], "7891234567890")
        self.assertIsNone(self._attribute(normalized, "EMPTY_GTIN_REASON"))
        self.assertNotIn("gtin", normalized)
        self.assertTrue(metadata["gtin_reason_conflict_resolved"])

    def test_generic_product_uses_sem_marca_when_brand_is_required(self) -> None:
        item = {
            "title": "Fone bluetooth sem fio",
            "attributes": [],
        }

        normalized, metadata = self._normalize(item, brand_required=True)

        brand = self._attribute(normalized, "BRAND")
        self.assertIsNotNone(brand)
        self.assertEqual(brand["value_name"], "Sem marca")
        self.assertTrue(metadata["brand_placeholder_applied"])

    def test_augment_listing_error_detail_clarifies_provider_attribute_paths(self) -> None:
        detail = {
            "summary": "Validation blocked the payload.",
            "message": "The payload has required attribute errors.",
            "issues": [
                {
                    "field": "ITEM.ATTRIBUTES",
                    "message": "ITEM.ATTRIBUTES is required for category MLB1714.",
                    "code": "required_attribute_missing",
                },
                {
                    "field": "ITEM.ATTRIBUTES > ITEM.VARIATIONS.ATTRIBUTE_COMBINATIONS",
                    "message": "ITEM.ATTRIBUTES > ITEM.VARIATIONS.ATTRIBUTE_COMBINATIONS is required for category MLB1714.",
                    "code": "required_attribute_missing",
                },
                {
                    "field": "ITEM.ATTRIBUTES[2].VALUES",
                    "message": "ITEM.ATTRIBUTES[2].VALUES is required for category MLB1714.",
                    "code": "required_attribute_missing",
                },
                {
                    "field": "ITEM.NAME",
                    "message": "ITEM.NAME is required for category MLB1714.",
                    "code": "required_attribute_missing",
                },
            ],
        }
        context = {
            "normalized_item": {
                "title": "Mouse sem fio 2.4G",
                "category_id": "MLB1714",
                "attributes": [
                    {"id": "BRAND", "value_name": "kebidumei"},
                    {"id": "MODEL", "value_name": "2.4G Wireless"},
                    {"id": "COLOR", "value_name": ""},
                ],
            },
            "preflight": {
                "category_id": "MLB1714",
                "missing_required_attributes": [
                    {"id": "BRAND", "name": "Marca"},
                    {"id": "MODEL", "name": "Modelo"},
                ],
                "missing_conditional_required_attributes": [
                    {"id": "COLOR", "name": "Cor"},
                ],
            },
            "conditional_preflight": {},
            "catalog_lookup": {},
            "gtin_analysis": {},
        }

        enriched = self.adapter._augment_listing_error_detail(detail, context=context)
        issues = enriched["issues"]

        self.assertEqual(issues[0]["field"], "Item Payload JSON -> attributes")
        self.assertIn("Marca (BRAND)", issues[0]["message"])
        self.assertEqual(issues[0]["raw_field"], "ITEM.ATTRIBUTES")

        self.assertEqual(
            issues[1]["field"],
            "Item Payload JSON -> variations[].attribute_combinations",
        )
        self.assertIn("Cor (COLOR)", issues[1]["detail"])

        self.assertEqual(
            issues[2]["field"],
            "Item Payload JSON -> attributes[2] -> values (Cor (COLOR))",
        )
        self.assertIn("missing its value list", issues[2]["message"])

        self.assertEqual(issues[3]["field"], "Item Payload JSON -> title")
        self.assertIn("main listing title", issues[3]["message"])


class MercadoLivreGtinDecisionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.adapter = MercadoLivreAdapter()

    @staticmethod
    def _item_without_gtin() -> dict:
        return {
            "title": "QCY T13 Fone Bluetooth",
            "category_id": "MLB1714",
            "attributes": [
                {"id": "BRAND", "value_name": "QCY"},
                {"id": "MODEL", "value_name": "T13"},
                {"id": "EMPTY_GTIN_REASON", "value_id": "17055162", "value_name": "Sem código de barras"},
            ],
        }

    def test_conditional_reason_acceptance_wins_over_learned_gtin_blocker(self) -> None:
        analysis = self.adapter._classify_gtin_scan_result(
            item_payload=self._item_without_gtin(),
            preflight={
                "required_attributes": [],
                "conditional_required_attributes": [],
                "missing_required_attributes": [],
                "missing_conditional_required_attributes": [],
            },
            conditional_preflight={
                "available": True,
                "gtin_required": False,
                "accepted_missing_gtin": True,
            },
            catalog_lookup={"attempted": False, "matched": False},
            gtin_metadata={"has_gtin": False},
            gtin_related_attributes=[
                {"id": "GTIN", "name": "Código universal de produto"},
                {"id": "EMPTY_GTIN_REASON", "name": "Motivo de GTIN vazio"},
            ],
            learning_signals={"requires_real_gtin": True},
        )

        self.assertEqual(analysis["status"], "try_without_gtin")
        self.assertEqual(analysis["gtin_decision_source"], "conditional_validation")

    def test_gtin_reason_display_humanizes_provider_option_name(self) -> None:
        chain = self.adapter._build_gtin_decision_chain(
            gtin_metadata={
                "has_gtin": False,
                "empty_gtin_reason_value_id": "17055160",
                "empty_gtin_reason_value_name": "O produto não tem código cadastrado",
            },
            conditional_preflight={},
            catalog_lookup={},
        )

        self.assertEqual(chain[0]["label"], "Reason applied")
        self.assertIn("'O produto não tem código cadastrado'", chain[0]["detail"])
        self.assertIn("no barcode available", chain[0]["detail"])

    def test_conditional_gtin_hints_are_consolidated_when_empty_reason_exists(self) -> None:
        analysis = self.adapter._classify_gtin_scan_result(
            item_payload=self._item_without_gtin(),
            preflight={
                "required_attributes": [],
                "conditional_required_attributes": [{"id": "GTIN", "name": "Código universal de produto"}],
                "missing_required_attributes": [],
                "missing_conditional_required_attributes": [{"id": "GTIN", "name": "Código universal de produto"}],
            },
            conditional_preflight={
                "available": False,
                "gtin_required": False,
                "accepted_missing_gtin": False,
            },
            catalog_lookup={"attempted": False, "matched": False},
            gtin_metadata={"has_gtin": False},
            gtin_related_attributes=[
                {"id": "GTIN", "name": "Código universal de produto"},
                {"id": "EMPTY_GTIN_REASON", "name": "Motivo de GTIN vazio"},
            ],
            learning_signals={},
        )

        self.assertEqual(analysis["status"], "try_without_gtin")
        self.assertEqual(len(analysis["hints"]), 1)
        self.assertIn("EMPTY_GTIN_REASON", analysis["hints"][0])
        self.assertIn("real GTIN/EAN", analysis["hints"][0])

    async def test_prepare_context_attaches_catalog_after_conditional_gtin_requirement(self) -> None:
        item = self._item_without_gtin()
        self.adapter._normalize_item_payload = AsyncMock(  # type: ignore[method-assign]
            return_value=(
                item.copy(),
                {
                    "has_gtin": False,
                    "empty_gtin_reason_value_id": "17055162",
                    "empty_gtin_reason_value_name": "Sem código de barras",
                },
            )
        )
        self.adapter._get_category_attributes = AsyncMock(return_value=[])  # type: ignore[method-assign]
        self.adapter._get_conditional_preflight = AsyncMock(  # type: ignore[method-assign]
            return_value={
                "available": True,
                "gtin_required": True,
                "accepted_missing_gtin": False,
                "required_attributes": [{"id": "GTIN", "name": "Código universal de produto"}],
                "missing_required_attributes": [{"id": "GTIN", "name": "Código universal de produto"}],
            }
        )
        self.adapter._lookup_catalog_candidate = AsyncMock(  # type: ignore[method-assign]
            return_value={
                "attempted": True,
                "matched": True,
                "catalog_product_id": "MLB-PROD-1",
                "name": "QCY T13",
                "query": "QCY T13",
                "query_strategy": "brand_model",
            }
        )
        self.adapter.learning_service.get_learning_signals = lambda **kwargs: {}

        context = await self.adapter._prepare_gtin_decision_context(object(), item)

        self.assertEqual(context["normalized_item"]["catalog_product_id"], "MLB-PROD-1")
        self.assertEqual(context["gtin_analysis"]["status"], "catalog_candidate_found")
        self.assertEqual(context["gtin_analysis"]["gtin_decision_source"], "catalog_lookup")

    async def test_lookup_catalog_candidate_returns_single_exact_child_match(self) -> None:
        item = self._item_without_gtin()
        self.adapter._get_category_detail = AsyncMock(  # type: ignore[method-assign]
            return_value={"id": "MLB1714", "domain_id": "MLB-HEADPHONES"}
        )
        self.adapter._get_json = AsyncMock(  # type: ignore[method-assign]
            return_value={"results": [{"id": "MLB-PARENT"}]}
        )
        self.adapter._get_catalog_product_detail = AsyncMock(  # type: ignore[method-assign]
            side_effect=[
                {
                    "id": "MLB-PARENT",
                    "status": "active",
                    "domain_id": "MLB-HEADPHONES",
                    "name": "QCY T13",
                    "children_ids": ["MLB-CHILD-1"],
                    "attributes": [
                        {"id": "BRAND", "value_name": "QCY"},
                    ],
                },
                {
                    "id": "MLB-CHILD-1",
                    "status": "active",
                    "domain_id": "MLB-HEADPHONES",
                    "category_id": "MLB1714",
                    "name": "QCY T13 Fone Bluetooth",
                    "attributes": [
                        {"id": "BRAND", "value_name": "QCY"},
                        {"id": "MODEL", "value_name": "T13"},
                    ],
                },
            ]
        )

        lookup = await self.adapter._lookup_catalog_candidate(object(), item)

        self.assertTrue(lookup["matched"])
        self.assertEqual(lookup["catalog_product_id"], "MLB-CHILD-1")

    async def test_lookup_catalog_candidate_rejects_incompatible_result(self) -> None:
        item = self._item_without_gtin()
        self.adapter._get_category_detail = AsyncMock(  # type: ignore[method-assign]
            return_value={"id": "MLB1714", "domain_id": "MLB-HEADPHONES"}
        )
        self.adapter._get_json = AsyncMock(  # type: ignore[method-assign]
            return_value={"results": [{"id": "MLB-WRONG"}]}
        )
        self.adapter._get_catalog_product_detail = AsyncMock(  # type: ignore[method-assign]
            return_value={
                "id": "MLB-WRONG",
                "status": "active",
                "domain_id": "MLB-OTHER",
                "category_id": "MLB9999",
                "name": "Produto incompatível",
                "attributes": [
                    {"id": "BRAND", "value_name": "Other"},
                    {"id": "MODEL", "value_name": "X99"},
                ],
            }
        )

        lookup = await self.adapter._lookup_catalog_candidate(object(), item)

        self.assertFalse(lookup["matched"])
        self.assertIsNone(lookup.get("catalog_product_id"))

    async def test_validate_listing_retries_catalog_after_gtin_validator_error(self) -> None:
        context = {
            "normalized_item": self._item_without_gtin(),
            "preflight": {
                "category_id": "MLB1714",
                "missing_required_attributes": [],
                "missing_conditional_required_attributes": [],
            },
            "conditional_preflight": {
                "available": True,
                "gtin_required": False,
                "accepted_missing_gtin": True,
            },
            "catalog_lookup": {"attempted": False, "matched": False, "queries_tried": []},
            "learning_signals": {},
            "gtin": {"has_gtin": False},
            "gtin_analysis": {
                "status": "try_without_gtin",
                "gtin_decision_source": "conditional_validation",
                "decision_chain": [],
            },
            "attribute_definitions": [],
        }
        validation_error = HTTPException(
            status_code=502,
            detail={
                "summary": "Validation blocked the payload.",
                "message": "GTIN is required.",
                "issues": [
                    {
                        "field": "GTIN",
                        "code": "item.attribute.missing_conditional_required",
                        "message": "GTIN is required.",
                    }
                ],
            },
        )

        self.adapter._prepare_gtin_decision_context = AsyncMock(return_value=context)  # type: ignore[method-assign]
        self.adapter._raise_if_missing_required_attributes = lambda **kwargs: None  # type: ignore[method-assign]
        self.adapter._maybe_attach_catalog_candidate_after_gtin_error = AsyncMock(  # type: ignore[method-assign]
            side_effect=self._attach_catalog_to_context(context, "MLB-CATALOG-1")
        )
        self.adapter._request_json = AsyncMock(  # type: ignore[method-assign]
            side_effect=[validation_error, {"id": "validated"}]
        )

        result = await self.adapter.validate_listing(self._item_without_gtin())

        self.assertEqual(result["normalized_item"]["catalog_product_id"], "MLB-CATALOG-1")
        self.assertEqual(result["catalog_lookup"]["catalog_product_id"], "MLB-CATALOG-1")
        self.assertEqual(result["validation"]["id"], "validated")

    async def test_force_publish_preserves_final_ml_rejection(self) -> None:
        context = {
            "normalized_item": self._item_without_gtin(),
            "preflight": {
                "category_id": "MLB1714",
                "missing_required_attributes": [],
                "missing_conditional_required_attributes": [],
            },
            "conditional_preflight": {
                "available": True,
                "gtin_required": False,
                "accepted_missing_gtin": True,
            },
            "catalog_lookup": {"attempted": False, "matched": False, "queries_tried": []},
            "learning_signals": {},
            "gtin": {"has_gtin": False},
            "gtin_analysis": {
                "status": "try_without_gtin",
                "gtin_decision_source": "conditional_validation",
                "decision_chain": [],
            },
            "attribute_definitions": [],
        }
        validation_error = HTTPException(
            status_code=502,
            detail={
                "summary": "Validation blocked the payload.",
                "message": "GTIN is required.",
                "issues": [
                    {
                        "field": "GTIN",
                        "code": "item.attribute.missing_conditional_required",
                        "message": "GTIN is required.",
                    }
                ],
            },
        )
        publish_error = HTTPException(
            status_code=502,
            detail={
                "summary": "Publish blocked the payload.",
                "message": "GTIN is required.",
                "issues": [
                    {
                        "field": "GTIN",
                        "code": "item.attribute.missing_conditional_required",
                        "message": "GTIN is required.",
                    }
                ],
            },
        )

        self.adapter._prepare_gtin_decision_context = AsyncMock(return_value=context)  # type: ignore[method-assign]
        self.adapter._raise_if_missing_required_attributes = lambda **kwargs: None  # type: ignore[method-assign]
        self.adapter._maybe_attach_catalog_candidate_after_gtin_error = AsyncMock(return_value=False)  # type: ignore[method-assign]
        self.adapter._request_json = AsyncMock(  # type: ignore[method-assign]
            side_effect=[validation_error, publish_error]
        )

        with self.assertRaises(HTTPException) as raised:
            await self.adapter.create_listing(
                self._item_without_gtin(),
                validate_before_publish=True,
            )

        detail = raised.exception.detail
        self.assertTrue(detail["force_publish_attempted"])
        self.assertEqual(detail["final_rejection_source"], "publish")
        self.assertEqual(detail["validation_error"]["summary"], "Validation blocked the payload.")

    @staticmethod
    def _attach_catalog_to_context(context: dict, catalog_product_id: str):
        async def _side_effect(client, current_context):  # type: ignore[no-untyped-def]
            current_context["normalized_item"]["catalog_product_id"] = catalog_product_id
            current_context["catalog_lookup"] = {
                "attempted": True,
                "matched": True,
                "catalog_product_id": catalog_product_id,
            }
            current_context["gtin_analysis"] = {
                "status": "catalog_candidate_found",
                "gtin_decision_source": "catalog_lookup",
                "decision_chain": [],
            }
            return True

        return _side_effect


if __name__ == "__main__":
    unittest.main()
