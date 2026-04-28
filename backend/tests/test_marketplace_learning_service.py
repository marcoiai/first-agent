from __future__ import annotations

import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi import HTTPException


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.marketplace_adapters.mercadolivre import MercadoLivreAdapter
from services.marketplace_listing_learning_service import MarketplaceListingLearningService


class MarketplaceListingLearningServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.service = MarketplaceListingLearningService()
        self.service.storage_path = Path(self.temp_dir.name) / "learning.json"

    def test_repeated_shipping_failures_are_consolidated_as_account_blockers(self) -> None:
        detail = {
            "summary": "Shipping policy blocked publish.",
            "message": "Mercado Livre blocked the shipping configuration.",
            "hints": [
                "Run Draft With Agent again so the draft can use the category attribute rules before publish.",
            ],
            "issues": [
                {
                    "field": "shipping_preferences",
                    "message": "The seller lost ME1 shipping mode.",
                    "code": "shipping.lost_me1_by_user",
                },
                {
                    "field": "shipping",
                    "message": "Mandatory free shipping applies.",
                    "code": "item.shipping.mandatory_free_shipping",
                },
            ],
        }
        item = {"category_id": "MLB1714", "listing_type_id": "gold_special", "attributes": []}

        self.service.record_feedback(
            marketplace="mercadolivre",
            operation="POST /items",
            item=item,
            detail=detail,
        )
        self.service.record_feedback(
            marketplace="mercadolivre",
            operation="POST /items",
            item=item,
            detail=detail,
        )

        signals = self.service.get_learning_signals(marketplace="mercadolivre", item=item)

        self.assertTrue(signals["account_blockers"])
        self.assertFalse(signals["is_stuck"])
        self.assertEqual(len(signals["account_blockers"]), 1)
        self.assertTrue(
            any("free shipping is mandatory" in blocker.lower() for blocker in signals["account_blockers"])
        )
        self.assertTrue(
            any("shipping mode" in blocker.lower() for blocker in signals["account_blockers"])
        )
        self.assertTrue(
            any("MANDATORY_FREE_SHIPPING" in code for code in signals["repeated_issue_codes"])
        )

    def test_missing_gtin_creates_payload_blocker(self) -> None:
        detail = {
            "summary": "GTIN required.",
            "message": "A real GTIN is required.",
            "hints": [
                "Mercado Livre validation has already indicated that this item needs a real GTIN/EAN. EMPTY_GTIN_REASON will not satisfy this requirement.",
            ],
            "issues": [
                {
                    "field": "GTIN",
                    "message": "GTIN is required for category MLB1714.",
                    "code": "item.attribute.missing_conditional_required",
                },
            ],
        }

        self.service.record_feedback(
            marketplace="mercadolivre",
            operation="POST /items/validate",
            item={"category_id": "MLB1714", "attributes": [{"id": "BRAND", "value_name": "QCY"}]},
            detail=detail,
        )

        signals = self.service.get_learning_signals(
            marketplace="mercadolivre",
            item={"category_id": "MLB1714", "attributes": [{"id": "BRAND", "value_name": "QCY"}]},
        )

        self.assertTrue(signals["requires_real_gtin"])
        self.assertIn("GTIN", signals["required_attribute_ids"])
        self.assertTrue(signals["payload_blockers"])

    def test_gtin_blocker_does_not_leak_to_different_model(self) -> None:
        detail = {
            "summary": "GTIN required.",
            "message": "A real GTIN is required.",
            "hints": [
                "Mercado Livre validation has already indicated that this item needs a real GTIN/EAN. EMPTY_GTIN_REASON will not satisfy this requirement.",
            ],
            "issues": [
                {
                    "field": "GTIN",
                    "message": "GTIN is required for category MLB1714.",
                    "code": "item.attribute.missing_conditional_required",
                },
            ],
        }

        self.service.record_feedback(
            marketplace="mercadolivre",
            operation="POST /items/validate",
            item={
                "category_id": "MLB1714",
                "attributes": [
                    {"id": "BRAND", "value_name": "QCY"},
                    {"id": "MODEL", "value_name": "T13"},
                ],
            },
            detail=detail,
        )

        same_model_signals = self.service.get_learning_signals(
            marketplace="mercadolivre",
            item={
                "category_id": "MLB1714",
                "attributes": [
                    {"id": "BRAND", "value_name": "QCY"},
                    {"id": "MODEL", "value_name": "T13"},
                ],
            },
        )
        different_model_signals = self.service.get_learning_signals(
            marketplace="mercadolivre",
            item={
                "category_id": "MLB1714",
                "attributes": [
                    {"id": "BRAND", "value_name": "QCY"},
                    {"id": "MODEL", "value_name": "T20"},
                ],
            },
        )

        self.assertTrue(same_model_signals["requires_real_gtin"])
        self.assertFalse(different_model_signals["requires_real_gtin"])
        self.assertFalse(different_model_signals["payload_blockers"])

    def test_gtin_blocker_does_not_apply_to_generic_brand_with_low_signal_model(self) -> None:
        detail = {
            "summary": "GTIN required.",
            "message": "A real GTIN is required.",
            "hints": [
                "Mercado Livre validation has already indicated that this item needs a real GTIN/EAN. EMPTY_GTIN_REASON will not satisfy this requirement.",
            ],
            "issues": [
                {
                    "field": "GTIN",
                    "message": "GTIN is required for category MLB1714.",
                    "code": "item.attribute.missing_conditional_required",
                },
            ],
        }

        self.service.record_feedback(
            marketplace="mercadolivre",
            operation="POST /items/validate",
            item={
                "category_id": "MLB1714",
                "attributes": [
                    {"id": "BRAND", "value_name": "Genérica"},
                    {"id": "MODEL", "value_name": "2"},
                ],
            },
            detail=detail,
        )

        signals = self.service.get_learning_signals(
            marketplace="mercadolivre",
            item={
                "category_id": "MLB1714",
                "attributes": [
                    {"id": "BRAND", "value_name": "Genérica"},
                    {"id": "MODEL", "value_name": "2"},
                ],
            },
        )

        self.assertFalse(signals["requires_real_gtin"])
        self.assertFalse(signals["payload_blockers"])

    def test_low_signal_hints_do_not_become_lessons(self) -> None:
        self.service.record_feedback(
            marketplace="mercadolivre",
            operation="LOCAL preflight /items",
            item={"category_id": "MLB1714", "attributes": []},
            detail={
                "summary": "Missing required attributes.",
                "message": "Local preflight failed.",
                "hints": [
                    "Run Draft With Agent again so the draft can use the category attribute rules before publish.",
                    "Confirm that the category_id is the best category for this exact product.",
                ],
                "issues": [],
            },
        )

        lessons = self.service.get_applicable_lessons(
            marketplace="mercadolivre",
            item={"category_id": "MLB1714", "attributes": []},
        )

        self.assertEqual(lessons, [])

    def test_stats_report_record_count_and_latest_timestamp(self) -> None:
        self.service.record_feedback(
            marketplace="mercadolivre",
            operation="POST /items/validate",
            item={"category_id": "MLB1714", "attributes": []},
            detail={
                "summary": "Validation error",
                "message": "Missing required attributes.",
                "hints": [],
                "issues": [],
            },
        )

        stats = self.service.get_stats()

        self.assertEqual(stats["record_count"], 1)
        self.assertIsNotNone(stats["latest_recorded_at"])

    def test_accepted_payload_examples_expose_learned_attribute_values(self) -> None:
        self.service.record_accepted_payload(
            marketplace="mercadolivre",
            operation="POST /items/validate",
            item={
                "title": "Secador FooBar X220 220V Preto",
                "category_id": "MLB9999",
                "attributes": [
                    {"id": "BRAND", "value_name": "FooBar"},
                    {"id": "MODEL", "value_name": "X220"},
                    {"id": "VOLTAGE", "name": "Voltagem", "value_name": "220V"},
                ],
            },
        )

        signals = self.service.get_learning_signals(
            marketplace="mercadolivre",
            item={
                "title": "Secador FooBar X220 220V",
                "category_id": "MLB9999",
                "attributes": [
                    {"id": "BRAND", "value_name": "FooBar"},
                    {"id": "MODEL", "value_name": "X220"},
                ],
            },
        )

        self.assertIn("VOLTAGE", signals["learned_attribute_values"])
        self.assertEqual(
            signals["learned_attribute_values"]["VOLTAGE"]["value"],
            "220V",
        )

    def test_learned_attribute_values_do_not_leak_to_different_model(self) -> None:
        self.service.record_accepted_payload(
            marketplace="mercadolivre",
            operation="POST /items/validate",
            item={
                "title": "Secador FooBar X220 220V Preto",
                "category_id": "MLB9999",
                "attributes": [
                    {"id": "BRAND", "value_name": "FooBar"},
                    {"id": "MODEL", "value_name": "X220"},
                    {"id": "VOLTAGE", "name": "Voltagem", "value_name": "220V"},
                ],
            },
        )

        signals = self.service.get_learning_signals(
            marketplace="mercadolivre",
            item={
                "title": "Secador FooBar X330 220V",
                "category_id": "MLB9999",
                "attributes": [
                    {"id": "BRAND", "value_name": "FooBar"},
                    {"id": "MODEL", "value_name": "X330"},
                ],
            },
        )

        self.assertEqual(signals["learned_attribute_values"], {})


class MercadoLivrePreflightLearningTests(unittest.TestCase):
    class _FakeLearningService:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        def record_feedback(self, **kwargs):  # type: ignore[no-untyped-def]
            self.calls.append(kwargs)
            return {"ok": True}

    def test_local_preflight_failure_is_recorded_for_learning(self) -> None:
        adapter = MercadoLivreAdapter()
        fake_learning = self._FakeLearningService()
        adapter.learning_service = fake_learning

        with self.assertRaises(HTTPException) as context:
            adapter._raise_if_missing_required_attributes(
                preflight={
                    "category_id": "MLB1714",
                    "missing_required_attributes": [
                        {
                            "id": "MODEL",
                            "name": "Modelo",
                            "value_type": "string",
                            "attribute_group_name": "Outros",
                        }
                    ],
                    "missing_conditional_required_attributes": [],
                },
                payload={"category_id": "MLB1714", "attributes": []},
                learning_signals={},
            )

        detail = context.exception.detail
        self.assertEqual(len(fake_learning.calls), 1)
        self.assertTrue(detail["learning_recorded"])
        self.assertIn("saved as feedback", detail["hints"][-1])


if __name__ == "__main__":
    unittest.main()
