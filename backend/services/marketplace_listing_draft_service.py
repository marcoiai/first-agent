from __future__ import annotations

import asyncio
import json
from copy import deepcopy
import logging
from pathlib import Path
import re
from typing import Any
import unicodedata

from config import get_settings
from schemas import (
    MarketplaceListingDraftAttributeSuggestion,
    MarketplaceListingDraftRequest,
    MarketplaceListingDraftResponse,
)
from services.marketplace_adapters.mercadolivre import MercadoLivreAdapter
from services.marketplace_listing_learning_service import MarketplaceListingLearningService
from services.openai_service import generate_text, get_openai_client, get_openai_unavailability_reason

logger = logging.getLogger(__name__)


class MarketplaceListingDraftService:
    _generic_title_tokens = {
        "acessorio",
        "adaptador",
        "aparador",
        "barbeador",
        "barbeiro",
        "base",
        "bluetooth",
        "caixa",
        "cabo",
        "camera",
        "capa",
        "carregador",
        "case",
        "cabelo",
        "clipper",
        "corte",
        "earbud",
        "earbuds",
        "eletrico",
        "fone",
        "fio",
        "headphone",
        "headset",
        "in-ear",
        "kit",
        "maquina",
        "mouse",
        "portatil",
        "pelicula",
        "produto",
        "rapido",
        "relogio",
        "sem",
        "smartwatch",
        "suporte",
        "tws",
        "usb",
        "vintage",
    }

    def __init__(self) -> None:
        self.prompt_path = Path(__file__).resolve().parent.parent / "prompts" / "marketplace_listing_draft.txt"
        self.safe_title_length = 60
        self.learning_service = MarketplaceListingLearningService()

    async def draft_listing(
        self,
        payload: MarketplaceListingDraftRequest,
    ) -> MarketplaceListingDraftResponse:
        heuristic = self._build_heuristic_draft(payload)
        heuristic = await self._apply_predicted_category(payload, heuristic)
        learning_signals = self.learning_service.get_learning_signals(
            marketplace=payload.marketplace,
            item=payload.item,
        )
        learned_lessons = list(learning_signals.get("lessons") or [])
        heuristic = self._apply_learning_signals(heuristic, learning_signals)
        category_requirements = await self._get_category_requirements(payload, heuristic.draft_item)
        heuristic = self._apply_category_requirements(
            heuristic,
            category_requirements,
            learning_signals=learning_signals,
        )
        gtin_analysis = await self._get_gtin_analysis(payload, heuristic.draft_item)
        heuristic = self._apply_gtin_analysis(heuristic, gtin_analysis)
        client = get_openai_client()
        if client is None:
            heuristic.warnings.append(
                f"{get_openai_unavailability_reason() or 'No OpenAI-compatible LLM is configured.'} This draft was generated with local heuristics."
            )
            return self._finalize_draft_response(heuristic)

        try:
            prompt = self.prompt_path.read_text(encoding="utf-8")
            settings = get_settings()
            response_text = await generate_text(
                [
                    {"role": "system", "content": prompt},
                    {
                        "role": "user",
                        "content": (
                            f"{self._marketplace_draft_prompt_intro(payload.marketplace)}\n"
                            f"{self._learning_prompt_block(learned_lessons, learning_signals)}"
                            f"{self._category_requirements_prompt_block(category_requirements)}"
                            f"{self._gtin_analysis_prompt_block(gtin_analysis)}"
                            f"Payload: {payload.model_dump_json(indent=2, exclude_none=True, exclude={'refinement_origin'})}"
                        ),
                    },
                ],
                model=settings.openai_model,
            )
            structured = self._parse_response_json(response_text)
        except Exception as exc:
            logger.exception("LLM draft generation failed")
            heuristic.warnings.append(
                f"LLM draft generation failed ({self._summarize_openai_error(exc)}), so the heuristic draft was kept."
            )
            return self._finalize_draft_response(heuristic)

        merged = self._merge_openai_draft(payload, heuristic, structured)
        final_category_requirements = await self._get_category_requirements(payload, merged.draft_item)
        merged = self._apply_category_requirements(
            merged,
            final_category_requirements,
            learning_signals=learning_signals,
        )
        final_gtin_analysis = await self._get_gtin_analysis(payload, merged.draft_item)
        return self._finalize_draft_response(self._apply_gtin_analysis(merged, final_gtin_analysis))

    async def draft_listing_heuristic_only(
        self,
        payload: MarketplaceListingDraftRequest,
        *,
        reason: str | None = None,
    ) -> MarketplaceListingDraftResponse:
        heuristic = self._build_heuristic_draft(payload)
        heuristic = await self._apply_predicted_category(payload, heuristic)
        learning_signals = self.learning_service.get_learning_signals(
            marketplace=payload.marketplace,
            item=payload.item,
        )
        heuristic = self._apply_learning_signals(heuristic, learning_signals)
        category_requirements = await self._get_category_requirements(payload, heuristic.draft_item)
        heuristic = self._apply_category_requirements(
            heuristic,
            category_requirements,
            learning_signals=learning_signals,
        )
        gtin_analysis = await self._get_gtin_analysis(payload, heuristic.draft_item)
        heuristic = self._apply_gtin_analysis(heuristic, gtin_analysis)
        finalized = self._finalize_draft_response(heuristic)
        if not reason:
            return finalized
        return finalized.model_copy(
            update={
                "source": f"{finalized.source}+fast_local",
                "warnings": [*finalized.warnings, reason],
            }
        )

    def _apply_learning_signals(
        self,
        draft: MarketplaceListingDraftResponse,
        learning_signals: dict[str, Any],
    ) -> MarketplaceListingDraftResponse:
        learned_lessons = list(learning_signals.get("lessons") or [])
        has_learning = bool(
            learned_lessons
            or learning_signals.get("required_attribute_ids")
            or learning_signals.get("learned_attribute_values")
            or learning_signals.get("issue_codes")
            or learning_signals.get("blocking_issues")
            or learning_signals.get("needs_brand_match")
            or learning_signals.get("needs_real_images")
            or learning_signals.get("needs_title_shortening")
            or learning_signals.get("needs_category_review")
            or learning_signals.get("needs_listing_type_review")
            or learning_signals.get("requires_free_shipping")
            or learning_signals.get("has_shipping_mode_issue")
            or learning_signals.get("requires_real_gtin")
            or learning_signals.get("is_stuck")
        )
        if not has_learning:
            return draft

        item = deepcopy(draft.draft_item)
        title = str(item.get("title") or draft.title).strip() or draft.title
        brand = self._attribute_brand(item)
        model = self._extract_model(title, brand)
        suggested_attributes = list(draft.suggested_attributes)
        applied_warnings = list(draft.warnings)
        applied_rationale = list(draft.rationale)
        blocking_issues = list(draft.blocking_issues)
        applied_changes: list[str] = []

        required_attribute_ids = {
            str(attribute_id).strip().upper()
            for attribute_id in learning_signals.get("required_attribute_ids") or []
            if str(attribute_id).strip()
        }
        learned_attribute_values = (
            learning_signals.get("learned_attribute_values")
            if isinstance(learning_signals.get("learned_attribute_values"), dict)
            else {}
        )

        if learning_signals.get("needs_brand_match") and brand and not self._title_starts_with_brand(title, brand):
            title = self._move_brand_to_title_front(title, brand, model)
            item["title"] = title
            applied_changes.append(
                "The brand was moved to the front of the title because previous Mercado Livre errors indicated a title and BRAND mismatch."
            )

        if "MODEL" in required_attribute_ids:
            if model:
                if not self._item_has_attribute(item, "MODEL"):
                    self._upsert_attribute(item, "MODEL", model)
                    applied_changes.append(
                        "The MODEL attribute was added from the detected product model because Mercado Livre previously required it for this category."
                    )
                self._ensure_suggested_attribute(
                    suggested_attributes,
                    "Modelo",
                    model,
                )
            else:
                applied_warnings.append(
                    "Mercado Livre previously required MODEL for this category, but the current title did not expose a reliable model to auto-fill."
                )

        for attribute_id in sorted(required_attribute_ids):
            learned_attribute = learned_attribute_values.get(attribute_id)
            if not isinstance(learned_attribute, dict):
                continue
            if self._item_has_attribute(item, attribute_id):
                continue

            attribute_value = str(learned_attribute.get("value") or "").strip()
            if not attribute_value:
                continue
            attribute_name = str(
                learned_attribute.get("name") or self._humanize_attribute_label(attribute_id)
            ).strip() or self._humanize_attribute_label(attribute_id)

            self._ensure_suggested_attribute(
                suggested_attributes,
                attribute_name,
                attribute_value,
            )
            self._upsert_attribute(item, attribute_id, attribute_value)
            if attribute_id == "BRAND" and not brand:
                brand = attribute_value
            if attribute_id == "MODEL" and not model:
                model = attribute_value
            applied_changes.append(
                f"The {attribute_name} attribute was reused from a confirmed similar Mercado Livre payload and written into the draft payload automatically."
            )
            self._append_unique(
                applied_warnings,
                f"The draft auto-filled {attribute_name} with the learned value '{attribute_value}'. Review it before publish.",
            )

        if learning_signals.get("requires_real_gtin"):
            self._remove_attribute(item, "EMPTY_GTIN_REASON")
            applied_warnings.append(
                "Mercado Livre previously required a real GTIN/EAN for this category or brand. EMPTY_GTIN_REASON is not enough in this case."
            )
            applied_rationale.append(
                "The draft removed EMPTY_GTIN_REASON because previous Mercado Livre validation indicated that a real GTIN/EAN is required."
            )
        if learning_signals.get("needs_category_review"):
            applied_warnings.append(
                "Recent Mercado Livre validation errors suggest this product may need a manual category review."
            )
        if learning_signals.get("needs_listing_type_review"):
            applied_warnings.append(
                "Recent Mercado Livre validation errors suggest this listing_type_id may not be available for this seller or category."
            )
        for blocker in learning_signals.get("blocking_issues") or []:
            blocker_text = str(blocker).strip()
            if not blocker_text:
                continue
            self._append_unique(blocking_issues, blocker_text)
            self._append_unique(applied_warnings, blocker_text)

        if learning_signals.get("payload_blockers"):
            self._append_unique(
                applied_rationale,
                "The draft found repeated payload blockers from earlier Mercado Livre failures and preserved them as explicit guardrails instead of retrying the same bad payload silently.",
            )
        if learning_signals.get("account_blockers"):
            self._append_unique(
                applied_rationale,
                "The draft detected account or shipping-policy blockers that cannot be fixed only by rewriting the listing payload.",
            )
        if learning_signals.get("is_stuck"):
            stuck_message = (
                "Recent Mercado Livre failures are repeating the same blockers. Another draft without changing the blocking condition is unlikely to help."
            )
            self._append_unique(blocking_issues, stuck_message)
            self._append_unique(applied_warnings, stuck_message)

        for lesson in learned_lessons[:3]:
            applied_warnings.append(f"Learned from previous add-listing errors: {lesson}")

        if applied_changes:
            applied_rationale.extend(applied_changes)
        applied_rationale.append(
            "Recent Mercado Livre validation and publish errors were reused as guardrails for this draft."
        )

        return MarketplaceListingDraftResponse(
            marketplace=draft.marketplace,
            source=f"{draft.source}+learning",
            title=title,
            description_plain_text=draft.description_plain_text,
            draft_item=item,
            suggested_attributes=suggested_attributes,
            rationale=applied_rationale,
            warnings=applied_warnings,
            blocking_issues=blocking_issues,
            preflight=draft.preflight,
            conditional_preflight=draft.conditional_preflight,
            catalog_lookup=draft.catalog_lookup,
            gtin_decision_source=draft.gtin_decision_source,
            gtin_analysis=draft.gtin_analysis,
        )

    def _learning_prompt_block(
        self,
        learned_lessons: list[str],
        learning_signals: dict[str, Any] | None = None,
    ) -> str:
        blocking_issues = list((learning_signals or {}).get("blocking_issues") or [])
        if not learned_lessons and not blocking_issues:
            return ""
        lines = ["Lessons learned from previous Mercado Livre listing errors:"]
        for lesson in learned_lessons[:5]:
            lines.append(f"- {lesson}")
        if blocking_issues:
            lines.append("Known blockers that the draft should respect instead of retrying blindly:")
            for blocker in blocking_issues[:4]:
                lines.append(f"- {blocker}")
        learned_attribute_values = (
            (learning_signals or {}).get("learned_attribute_values")
            if isinstance((learning_signals or {}).get("learned_attribute_values"), dict)
            else {}
        )
        if learned_attribute_values:
            lines.append("Learned attribute values from confirmed similar Mercado Livre payloads:")
            for attribute_id, payload in list(learned_attribute_values.items())[:6]:
                if not isinstance(payload, dict):
                    continue
                attribute_name = str(payload.get("name") or self._humanize_attribute_label(attribute_id)).strip()
                attribute_value = str(payload.get("value") or "").strip()
                if not attribute_value:
                    continue
                lines.append(f"- {attribute_name or attribute_id}: {attribute_value}")
        lines.append("")
        return "\n".join(lines)

    async def _get_category_requirements(
        self,
        payload: MarketplaceListingDraftRequest,
        draft_item: dict[str, Any],
    ) -> dict[str, Any]:
        if payload.marketplace != "mercadolivre":
            return {}
        category_id = str(draft_item.get("category_id") or payload.item.get("category_id") or "").strip()
        if not category_id:
            return {}

        try:
            adapter = MercadoLivreAdapter()
            inspection = await adapter.inspect_item_requirements(draft_item)
        except Exception:
            return {}

        return inspection if isinstance(inspection, dict) else {}

    async def _apply_predicted_category(
        self,
        payload: MarketplaceListingDraftRequest,
        draft: MarketplaceListingDraftResponse,
    ) -> MarketplaceListingDraftResponse:
        if payload.marketplace != "mercadolivre":
            return draft

        item = deepcopy(draft.draft_item)
        existing_category_id = str(item.get("category_id") or payload.item.get("category_id") or "").strip()
        if existing_category_id:
            return draft

        predictions = await self._predict_category_candidates(
            self._category_prediction_queries(payload, draft),
        )
        if not predictions:
            return draft

        top_prediction = next(
            (
                candidate
                for candidate in predictions
                if isinstance(candidate, dict) and str(candidate.get("category_id") or "").strip()
            ),
            None,
        )
        if not isinstance(top_prediction, dict):
            return draft

        predicted_category_id = str(top_prediction.get("category_id") or "").strip()
        if not predicted_category_id:
            return draft

        item["category_id"] = predicted_category_id
        rationale = list(draft.rationale)
        warnings = list(draft.warnings)
        top_label = self._format_category_candidate_label(top_prediction)
        if top_label:
            self._append_unique(
                rationale,
                f"The category_id was predicted from the listing title using Mercado Livre domain discovery: {top_label}.",
            )
            self._append_unique(
                warnings,
                f"Review the predicted Mercado Livre category before publish: {top_label}.",
            )

        alternative_labels = [
            self._format_category_candidate_label(candidate)
            for candidate in predictions[1:3]
            if isinstance(candidate, dict) and self._format_category_candidate_label(candidate)
        ]
        if alternative_labels:
            self._append_unique(
                warnings,
                f"Other Mercado Livre category candidates from the predictor: {', '.join(alternative_labels)}.",
            )

        return draft.model_copy(
            update={
                "draft_item": item,
                "rationale": rationale,
                "warnings": warnings,
            }
        )

    async def _predict_category_candidates(
        self,
        title_queries: list[str],
    ) -> list[dict[str, Any]]:
        queries = [str(query).strip() for query in title_queries if str(query).strip()]
        if not queries:
            return []

        adapter = MercadoLivreAdapter()
        timeout_seconds = min(get_settings().request_timeout_seconds, 4.0)
        for query in queries:
            try:
                predictions = await asyncio.wait_for(
                    adapter.predict_categories(query, limit=3),
                    timeout=timeout_seconds,
                )
            except Exception:
                predictions = []

            normalized_predictions = [item for item in predictions if isinstance(item, dict)]
            if normalized_predictions:
                return normalized_predictions
        return []

    def _category_prediction_queries(
        self,
        payload: MarketplaceListingDraftRequest,
        draft: MarketplaceListingDraftResponse,
    ) -> list[str]:
        queries: list[str] = []
        for candidate in (
            self._category_prediction_search_title(str(payload.item.get("title") or "").strip()),
            str(draft.title or "").strip(),
            str(draft.draft_item.get("title") or "").strip(),
            self._sanitize_marketplace_title(str(payload.item.get("title") or "").strip()),
        ):
            if not candidate:
                continue
            if candidate.casefold() in {query.casefold() for query in queries}:
                continue
            queries.append(candidate)
        return queries

    def _category_prediction_search_title(self, raw_title: str) -> str:
        cleaned = self._sanitize_marketplace_title(raw_title)
        normalized = cleaned.casefold()
        if not cleaned:
            return ""

        hair_removal_tokens = (
            "depil",
            "remoção de pelos",
            "remocao de pelos",
            "removedor de pelos",
            "hair removal",
            "epilator",
        )
        if any(token in normalized for token in ("ipl", "laser")) and any(
            token in normalized for token in hair_removal_tokens
        ):
            parts = ["Aparelho Depilador"]
            if "ipl" in normalized:
                parts.append("IPL")
            elif "laser" in normalized:
                parts.append("Laser")
            if "resfriamento" in normalized or "gelo" in normalized or "ice cool" in normalized:
                parts.append("Com Resfriamento")
            if "indolor" in normalized or "sem dor" in normalized:
                parts.append("Indolor")
            return " ".join(parts)

        return cleaned

    def _format_category_candidate_label(self, candidate: dict[str, Any]) -> str:
        category_id = str(candidate.get("category_id") or "").strip()
        category_name = str(candidate.get("category_name") or "").strip()
        if category_name and category_id:
            return f"{category_name} ({category_id})"
        return category_name or category_id

    async def _get_gtin_analysis(
        self,
        payload: MarketplaceListingDraftRequest,
        draft_item: dict[str, Any],
    ) -> dict[str, Any]:
        if payload.marketplace != "mercadolivre":
            return {}

        try:
            adapter = MercadoLivreAdapter()
            analysis = await adapter.analyze_gtin_requirement(draft_item)
        except Exception:
            return {}
        return analysis if isinstance(analysis, dict) else {}

    def _apply_category_requirements(
        self,
        draft: MarketplaceListingDraftResponse,
        inspection: dict[str, Any] | None,
        learning_signals: dict[str, Any] | None = None,
    ) -> MarketplaceListingDraftResponse:
        if not isinstance(inspection, dict):
            return draft

        preflight = inspection.get("preflight") if isinstance(inspection.get("preflight"), dict) else {}
        conditional_preflight = (
            inspection.get("conditional_preflight")
            if isinstance(inspection.get("conditional_preflight"), dict)
            else {}
        )
        catalog_lookup = (
            inspection.get("catalog_lookup")
            if isinstance(inspection.get("catalog_lookup"), dict)
            else {}
        )
        gtin_decision_source = str(inspection.get("gtin_decision_source") or "").strip() or None
        gtin = inspection.get("gtin") if isinstance(inspection.get("gtin"), dict) else {}
        normalized_item = inspection.get("normalized_item")
        item = deepcopy(normalized_item) if isinstance(normalized_item, dict) else deepcopy(draft.draft_item)
        suggested_attributes = list(draft.suggested_attributes)
        warnings = list(draft.warnings)
        rationale = list(draft.rationale)
        title = str(item.get("title") or draft.title).strip() or draft.title

        brand = self._attribute_brand(item)
        model = self._extract_model(title, brand)
        changed = False

        missing_required = [
            attribute
            for attribute in preflight.get("missing_required_attributes") or []
            if isinstance(attribute, dict)
        ]
        missing_conditional = [
            attribute
            for attribute in preflight.get("missing_conditional_required_attributes") or []
            if isinstance(attribute, dict)
        ]

        missing_required_ids = {
            str(attribute.get("id") or "").strip().upper()
            for attribute in missing_required
            if str(attribute.get("id") or "").strip()
        }
        learned_attribute_values = (
            (learning_signals or {}).get("learned_attribute_values")
            if isinstance((learning_signals or {}).get("learned_attribute_values"), dict)
            else {}
        )

        if "BRAND" in missing_required_ids and brand:
            self._upsert_attribute(item, "BRAND", brand)
            changed = True
            rationale.append(
                "The BRAND attribute was auto-filled because Mercado Livre marks it as required for this category."
            )
            self._ensure_suggested_attribute(suggested_attributes, "Marca", brand)
            missing_required = [
                attribute
                for attribute in missing_required
                if str(attribute.get("id") or "").strip().upper() != "BRAND"
            ]
        elif "BRAND" in missing_required_ids:
            generic_brand = self._resolve_generic_brand_value(missing_required)
            if generic_brand:
                self._upsert_attribute(item, "BRAND", generic_brand)
                self._ensure_suggested_attribute(suggested_attributes, "Marca", generic_brand)
                changed = True
                warnings.append(
                    f"Mercado Livre requires Marca for this category, so the draft used a generic placeholder brand: {generic_brand}. Review it before publish."
                )
                rationale.append(
                    "Because the source did not expose a reliable brand and Mercado Livre requires Marca, the draft inserted a generic brand placeholder."
                )
                missing_required = [
                    attribute
                    for attribute in missing_required
                    if str(attribute.get("id") or "").strip().upper() != "BRAND"
                ]

        if "MODEL" in missing_required_ids and model:
            self._upsert_attribute(item, "MODEL", model)
            self._ensure_suggested_attribute(suggested_attributes, "Modelo", model)
            changed = True
            rationale.append(
                "The MODEL attribute was auto-filled from the title because Mercado Livre marks it as required for this category."
            )
            missing_required = [
                attribute
                for attribute in missing_required
                if str(attribute.get("id") or "").strip().upper() != "MODEL"
            ]

        applied_learned_attribute_ids: set[str] = set()
        for attribute in missing_required + missing_conditional:
            if not isinstance(attribute, dict):
                continue
            attribute_id = str(attribute.get("id") or "").strip().upper()
            if not attribute_id or attribute_id in applied_learned_attribute_ids:
                continue
            if self._item_has_attribute(item, attribute_id):
                continue

            learned_attribute = learned_attribute_values.get(attribute_id)
            if not isinstance(learned_attribute, dict):
                continue

            attribute_value = str(learned_attribute.get("value") or "").strip()
            if not attribute_value:
                continue

            attribute_name = str(
                learned_attribute.get("name")
                or attribute.get("name")
                or self._humanize_attribute_label(attribute_id)
            ).strip() or self._humanize_attribute_label(attribute_id)

            self._upsert_attribute(item, attribute_id, attribute_value)
            self._ensure_suggested_attribute(suggested_attributes, attribute_name, attribute_value)
            changed = True
            applied_learned_attribute_ids.add(attribute_id)
            warnings.append(
                f"The draft auto-filled {attribute_name} with the learned value '{attribute_value}'. Review it before publish."
            )
            rationale.append(
                f"The {attribute_name} attribute was reused from a confirmed similar Mercado Livre payload and written into the draft payload automatically."
            )

        if applied_learned_attribute_ids:
            missing_required = [
                attribute
                for attribute in missing_required
                if str(attribute.get("id") or "").strip().upper() not in applied_learned_attribute_ids
            ]
            missing_conditional = [
                attribute
                for attribute in missing_conditional
                if str(attribute.get("id") or "").strip().upper() not in applied_learned_attribute_ids
            ]

        required_labels = [
            str(attribute.get("name") or attribute.get("id") or "").strip()
            for attribute in missing_required
            if str(attribute.get("name") or attribute.get("id") or "").strip()
        ]
        conditional_labels = [
            str(attribute.get("name") or attribute.get("id") or "").strip()
            for attribute in missing_conditional
            if str(attribute.get("name") or attribute.get("id") or "").strip()
        ]

        if required_labels:
            warnings.append(
                f"Mercado Livre category requirements still need values for: {', '.join(required_labels)}."
            )
        if conditional_labels:
            warnings.append(
                f"Mercado Livre marks these attributes as conditional-required for this category, so review them before publish: {', '.join(conditional_labels)}."
            )
        if gtin.get("empty_gtin_reason_applied"):
            reason_label = str(gtin.get("empty_gtin_reason_value_name") or "").strip()
            warnings.append(
                (
                    "No GTIN/EAN was provided, so the draft filled EMPTY_GTIN_REASON automatically"
                    + (
                        f" with the Mercado Livre option '{reason_label}'."
                        if reason_label
                        else "."
                    )
                    + " Replace it with a real GTIN if the product has one."
                )
            )
            rationale.append(
                "GTIN handling is now deterministic: when no GTIN/EAN is present, the draft fills EMPTY_GTIN_REASON with a Mercado Livre-compatible option."
            )
        if gtin.get("has_gtin") and gtin.get("empty_gtin_reason_removed"):
            rationale.append(
                "Because a GTIN/EAN is present, the draft removed EMPTY_GTIN_REASON to avoid conflicting identifiers."
            )
        if changed and "category requirements" not in " ".join(rationale).lower():
            rationale.append(
                "The draft used the category attribute rules from Mercado Livre before publish."
            )

        return MarketplaceListingDraftResponse(
            marketplace=draft.marketplace,
            source=draft.source,
            title=title,
            description_plain_text=draft.description_plain_text,
            draft_item=item,
            suggested_attributes=suggested_attributes,
            rationale=rationale,
            warnings=warnings,
            blocking_issues=draft.blocking_issues,
            preflight=preflight,
            conditional_preflight=conditional_preflight or draft.conditional_preflight,
            catalog_lookup=catalog_lookup or draft.catalog_lookup,
            gtin_decision_source=gtin_decision_source or draft.gtin_decision_source,
            gtin_analysis=inspection.get("gtin_analysis")
            if isinstance(inspection.get("gtin_analysis"), dict)
            else draft.gtin_analysis,
        )

    def _apply_gtin_analysis(
        self,
        draft: MarketplaceListingDraftResponse,
        gtin_analysis: dict[str, Any] | None,
    ) -> MarketplaceListingDraftResponse:
        if not isinstance(gtin_analysis, dict) or not gtin_analysis:
            return draft

        warnings = list(draft.warnings)
        rationale = list(draft.rationale)
        status = str(gtin_analysis.get("status") or "").strip()
        summary = str(gtin_analysis.get("summary") or "").strip()
        recommended_action = str(gtin_analysis.get("recommended_action") or "").strip()

        if status == "real_gtin_required":
            self._append_unique(
                warnings,
                "GTIN scan: Mercado Livre is likely to require a real GTIN/EAN for this item. Find it before publish.",
            )
            if recommended_action:
                self._append_unique(warnings, recommended_action)
            self._append_unique(
                rationale,
                "The draft used the GTIN scanner and detected that this item is unlikely to publish without a real GTIN/EAN.",
            )
        elif status == "try_without_gtin":
            message = summary or "This item may publish without GTIN depending on Mercado Livre validation."
            self._append_unique(warnings, f"GTIN scan: {message}")
            if recommended_action:
                self._append_unique(
                    rationale,
                    f"The GTIN scanner recommends validating first: {recommended_action}",
                )
        elif status == "catalog_candidate_found":
            self._append_unique(
                warnings,
                "GTIN scan: Mercado Livre still asked for GTIN, but the flow found a compatible catalog candidate to try before giving up.",
            )
            if recommended_action:
                self._append_unique(warnings, recommended_action)
            self._append_unique(
                rationale,
                "The draft found a conservative catalog match that can be tried before requiring a real GTIN/EAN manually.",
            )
        elif status == "gtin_present":
            self._append_unique(
                rationale,
                "The GTIN scanner confirmed that a real GTIN/EAN is already present in the draft payload.",
            )
        elif status == "review_needed":
            self._append_unique(
                warnings,
                f"GTIN scan: {summary or 'This item still needs a GTIN review before publish.'}",
            )

        for hint in gtin_analysis.get("hints") or []:
            hint_text = str(hint).strip()
            if hint_text:
                self._append_unique(warnings, hint_text)

        return MarketplaceListingDraftResponse(
            marketplace=draft.marketplace,
            source=draft.source,
            title=draft.title,
            description_plain_text=draft.description_plain_text,
            draft_item=draft.draft_item,
            suggested_attributes=draft.suggested_attributes,
            rationale=rationale,
            warnings=warnings,
            blocking_issues=draft.blocking_issues,
            preflight=draft.preflight,
            conditional_preflight=(
                gtin_analysis.get("conditional_preflight")
                if isinstance(gtin_analysis.get("conditional_preflight"), dict)
                else draft.conditional_preflight
            ),
            catalog_lookup=(
                gtin_analysis.get("catalog_lookup")
                if isinstance(gtin_analysis.get("catalog_lookup"), dict)
                else draft.catalog_lookup
            ),
            gtin_decision_source=str(gtin_analysis.get("gtin_decision_source") or "").strip()
            or draft.gtin_decision_source,
            gtin_analysis=gtin_analysis,
        )

    def _finalize_draft_response(
        self,
        draft: MarketplaceListingDraftResponse,
    ) -> MarketplaceListingDraftResponse:
        item = deepcopy(draft.draft_item) if isinstance(draft.draft_item, dict) else {}
        title = str(draft.title or item.get("title") or "").strip()
        rationale = list(draft.rationale)
        warnings = list(draft.warnings)
        if title:
            item["title"] = title

        category_id = item.get("category_id")
        if category_id in (None, ""):
            category_id = (draft.preflight or {}).get("category_id")
        if not category_id:
            category_id = (draft.conditional_preflight or {}).get("category_id")
        if not category_id:
            category_id = (draft.gtin_analysis or {}).get("category_id")
        normalized_category_id = self._normalize_marketplace_category_id(
            draft.marketplace,
            category_id,
        )
        if normalized_category_id not in (None, ""):
            item["category_id"] = normalized_category_id

        applied_defaults = self._apply_marketplace_listing_defaults(
            marketplace=draft.marketplace,
            item=item,
            description_plain_text=draft.description_plain_text,
        )
        applied_shopee_suggestions, shopee_suggestion_warnings = self._apply_shopee_suggested_attributes(
            marketplace=draft.marketplace,
            item=item,
            suggested_attributes=draft.suggested_attributes,
        )
        if applied_defaults:
            self._append_unique(
                rationale,
                self._marketplace_defaults_rationale(draft.marketplace, applied_defaults),
            )
        if applied_shopee_suggestions:
            self._append_unique(
                rationale,
                "Shopee essential attributes suggested by the draft were also written into the payload attributes map.",
            )
        for warning in shopee_suggestion_warnings:
            self._append_unique(warnings, warning)
        shopee_payload_fields, shopee_payload_warnings = self._align_shopee_payload_shape(
            marketplace=draft.marketplace,
            item=item,
            description_plain_text=draft.description_plain_text,
        )
        if shopee_payload_fields:
            self._append_unique(
                rationale,
                "The payload was also mirrored into a Shopee item structure with item_name, description, price, stock, image, and attribute_list fields.",
            )
        for warning in shopee_payload_warnings:
            self._append_unique(warnings, warning)

        return draft.model_copy(
            update={
                "title": title or draft.title,
                "draft_item": item,
                "rationale": rationale,
                "warnings": warnings,
            }
        )

    def _marketplace_draft_prompt_intro(self, marketplace: str) -> str:
        label = self._marketplace_label(marketplace)
        return f"Improve this {label} listing draft."

    def _marketplace_label(self, marketplace: str) -> str:
        normalized_marketplace = str(marketplace or "").strip().lower()
        if normalized_marketplace == "mercadolivre":
            return "Mercado Livre"
        if normalized_marketplace == "shopee":
            return "Shopee"
        return str(marketplace or "marketplace").strip() or "marketplace"

    def _apply_marketplace_listing_defaults(
        self,
        *,
        marketplace: str,
        item: dict[str, Any],
        description_plain_text: str | None = None,
    ) -> list[str]:
        if not isinstance(item, dict):
            return []

        normalized_marketplace = str(marketplace or "").strip().lower()
        applied: list[str] = []
        if normalized_marketplace == "mercadolivre":
            defaults = (
                ("currency_id", "BRL"),
                ("available_quantity", 10),
                ("buying_mode", "buy_it_now"),
                ("listing_type_id", "gold_special"),
                ("condition", "new"),
            )
            for field_name, default_value in defaults:
                current_value = item.get(field_name)
                if current_value not in (None, ""):
                    continue
                item[field_name] = default_value
                applied.append(field_name)
            return applied

        if normalized_marketplace == "shopee":
            title = str(item.get("title") or "").strip()
            brand = self._attribute_brand(item)
            model = self._attribute_value(item, "model")
            material = self._extract_material(title)
            gender = self._extract_gender(title)
            if title and not str(item.get("item_name") or "").strip():
                item["item_name"] = title
                applied.append("item_name")

            if item.get("currency_id") in (None, ""):
                item["currency_id"] = "BRL"
                applied.append("currency_id")

            if item.get("available_quantity") in (None, "", 0):
                item["available_quantity"] = 1
                applied.append("available_quantity")
            if item.get("stock") in (None, "", 0):
                item["stock"] = int(item.get("available_quantity") or 1)
                applied.append("stock")

            stock_info = item.get("stock_info")
            if not isinstance(stock_info, dict):
                stock_info = {}
                item["stock_info"] = stock_info
            if stock_info.get("seller_stock") in (None, "", 0):
                stock_info["seller_stock"] = int(item.get("available_quantity") or 1)
                applied.append("stock_info.seller_stock")

            if item.get("condition") in (None, ""):
                item["condition"] = "NEW"
                applied.append("condition")

            if item.get("status") in (None, ""):
                item["status"] = "NORMAL"
                applied.append("status")

            raw_price = item.get("price")
            if isinstance(raw_price, (int, float)) and float(raw_price) > 0:
                    price_info = item.get("price_info")
                    if not isinstance(price_info, dict):
                        price_info = {}
                        item["price_info"] = price_info
                    item["price"] = round(float(raw_price), 2)
                    applied.append("price")
                    if price_info.get("current_price") in (None, "", 0):
                        price_info["current_price"] = round(float(raw_price), 2)
                        applied.append("price_info.current_price")
                    if price_info.get("currency") in (None, "") and item.get("currency_id"):
                        price_info["currency"] = str(item.get("currency_id") or "").strip().upper() or None
                    applied.append("price_info.currency")

            pictures = item.get("pictures")
            if isinstance(pictures, list):
                image_urls = [
                    str(picture.get("source") or "").strip()
                    for picture in pictures
                    if isinstance(picture, dict) and str(picture.get("source") or "").strip()
                ]
                if image_urls:
                    image_info = item.get("image_info")
                    if not isinstance(image_info, dict):
                        image_info = {}
                        item["image_info"] = image_info
                    if not isinstance(image_info.get("image_url_list"), list) or not image_info.get("image_url_list"):
                        image_info["image_url_list"] = image_urls
                        applied.append("image_info.image_url_list")

            attributes = self._normalize_shopee_attribute_map(item)
            if brand and not str(attributes.get("brand") or "").strip():
                attributes["brand"] = brand
                applied.append("attributes.brand")
            if model and not str(attributes.get("model") or "").strip():
                attributes["model"] = model
                applied.append("attributes.model")
            if material and not str(attributes.get("material") or "").strip():
                attributes["material"] = material
                applied.append("attributes.material")
            if gender and not str(attributes.get("gender") or "").strip():
                attributes["gender"] = gender
                applied.append("attributes.gender")
            if description_plain_text and not str(attributes.get("description_plain_text") or "").strip():
                attributes["description_plain_text"] = description_plain_text.strip()
                applied.append("attributes.description_plain_text")
            if item.get("currency_id") and not str(attributes.get("currency_id") or "").strip():
                attributes["currency_id"] = str(item.get("currency_id") or "").strip().upper()
                applied.append("attributes.currency_id")
            if item.get("source_url") and not str(attributes.get("source_url") or "").strip():
                attributes["source_url"] = str(item.get("source_url") or "").strip()
                applied.append("attributes.source_url")
            if "public_listing" not in attributes:
                attributes["public_listing"] = True
                applied.append("attributes.public_listing")
            if isinstance(pictures, list):
                picture_payload = [
                    {"source": str(picture.get("source") or "").strip()}
                    for picture in pictures
                    if isinstance(picture, dict) and str(picture.get("source") or "").strip()
                ]
                if picture_payload and not attributes.get("pictures"):
                    attributes["pictures"] = picture_payload
                    applied.append("attributes.pictures")
            item["attributes"] = attributes
        return applied

    def _marketplace_defaults_rationale(
        self,
        marketplace: str,
        applied_fields: list[str],
    ) -> str:
        normalized_marketplace = str(marketplace or "").strip().lower()
        if normalized_marketplace == "mercadolivre":
            return (
                "Because the selected target marketplace is Mercado Livre, the draft filled standard Mercado Livre "
                "listing defaults for missing top-level fields such as currency, quantity, buying mode, listing type, "
                "and condition."
            )
        if normalized_marketplace == "shopee":
            return (
                "The draft filled Shopee-oriented scaffold fields for the current source data, such as item_name, "
                "description, price, stock, image, attribute_list, and condition."
            )
        return (
            f"The draft filled default scaffold fields for {marketplace or 'the selected marketplace'}: "
            f"{', '.join(applied_fields)}."
        )

    def _normalize_marketplace_category_id(self, marketplace: str, value: Any) -> str | int | None:
        if value in (None, ""):
            return None
        text = str(value).strip()
        if not text:
            return None
        if str(marketplace or "").strip().lower() == "shopee" and text.isdigit():
            return int(text)
        return text

    def _align_shopee_payload_shape(
        self,
        *,
        marketplace: str,
        item: dict[str, Any],
        description_plain_text: str | None = None,
    ) -> tuple[list[str], list[str]]:
        if str(marketplace or "").strip().lower() != "shopee" or not isinstance(item, dict):
            return [], []

        applied: list[str] = []
        warnings: list[str] = []
        title = str(item.get("item_name") or item.get("title") or "").strip()
        if title and not str(item.get("item_name") or "").strip():
            item["item_name"] = title
            applied.append("item_name")

        description = str(item.get("description") or description_plain_text or "").strip()
        if description and not str(item.get("description") or "").strip():
            item["description"] = description
            applied.append("description")

        stock = self._as_positive_int(item.get("stock"))
        if stock is None:
            stock = self._as_positive_int(item.get("available_quantity"))
        if stock is None:
            stock = self._as_positive_int((item.get("stock_info") or {}).get("seller_stock"))
        if stock is not None:
            if item.get("stock") != stock:
                item["stock"] = stock
                applied.append("stock")

        price = self._as_positive_float(item.get("price"))
        if price is None:
            price = self._as_positive_float((item.get("price_info") or {}).get("current_price"))
        if price is not None:
            normalized_price = round(price, 2)
            if item.get("price") != normalized_price:
                item["price"] = normalized_price
                applied.append("price")

        if str(item.get("condition") or "").strip() != "NEW":
            item["condition"] = "NEW"
            applied.append("condition")

        image_payload = item.get("image")
        if not isinstance(image_payload, dict):
            image_payload = {}
        image_ids = [
            str(value).strip()
            for value in image_payload.get("image_id_list", [])
            if str(value).strip()
        ]
        if image_ids:
            image_payload["image_id_list"] = image_ids
        else:
            image_urls = self._collect_shopee_image_urls(item)
            if image_urls and image_payload.get("image_url_list") != image_urls:
                image_payload["image_url_list"] = image_urls
                applied.append("image.image_url_list")
                warnings.append(
                    "Shopee image_id_list is still empty. The draft kept image URLs, but real Shopee image ids will require the media upload integration."
                )
        if image_payload:
            item["image"] = image_payload

        attribute_list, attribute_warnings = self._build_shopee_attribute_list(item)
        if attribute_list:
            item["attribute_list"] = attribute_list
            applied.append("attribute_list")
        for warning in attribute_warnings:
            self._append_unique(warnings, warning)

        dimension = self._normalize_shopee_dimension(item)
        if dimension:
            item["dimension"] = dimension
            applied.append("dimension")

        weight = self._as_positive_float(item.get("weight"))
        if weight is None:
            weight = self._as_positive_float(item.get("package_weight"))
        if weight is not None and item.get("weight") != weight:
            item["weight"] = weight
            applied.append("weight")

        return applied, warnings

    def _apply_shopee_suggested_attributes(
        self,
        *,
        marketplace: str,
        item: dict[str, Any],
        suggested_attributes: list[MarketplaceListingDraftAttributeSuggestion],
    ) -> tuple[list[str], list[str]]:
        if str(marketplace or "").strip().lower() != "shopee":
            return [], []
        if not isinstance(item, dict) or not suggested_attributes:
            return [], []

        attributes = self._normalize_shopee_attribute_map(item)
        applied: list[str] = []
        warnings: list[str] = []
        has_category_metadata = bool(self._shopee_category_attribute_metadata(item))
        for suggestion in suggested_attributes:
            if not isinstance(suggestion, MarketplaceListingDraftAttributeSuggestion):
                continue
            attribute_key = self._shopee_suggested_attribute_key(suggestion.name)
            if not attribute_key:
                continue
            if attribute_key in {"brand", "model"} and not has_category_metadata:
                self._append_unique(
                    warnings,
                    "Shopee brand/model suggestions were not written into the payload automatically because the category attribute metadata has not been loaded yet. Fetch the category attributes first so the draft can verify the real attribute IDs, allowed values, and free-text rules.",
                )
                continue
            if str(attributes.get(attribute_key) or "").strip():
                continue
            normalized_value = self._normalize_shopee_attribute_value(attribute_key, suggestion.value)
            if not normalized_value:
                continue
            attributes[attribute_key] = normalized_value
            applied.append(attribute_key)

        if applied:
            item["attributes"] = attributes
        return applied, warnings

    def _shopee_suggested_attribute_key(self, attribute_name: str) -> str:
        normalized = self._normalize_attribute_text(attribute_name)
        mapping = {
            "marca": "brand",
            "modelo": "model",
            "genero": "gender",
            "materialprincipal": "material",
            "material": "material",
            "tipodemeia": "sock_type",
            "tipomeia": "sock_type",
            "desenhodameia": "sock_pattern",
            "desenho": "sock_pattern",
        }
        return mapping.get(normalized, "")

    def _normalize_shopee_attribute_value(self, attribute_key: str, value: str) -> str:
        text = " ".join(str(value or "").split()).strip()
        if not text:
            return ""

        normalized = self._normalize_attribute_text(text)
        if attribute_key == "gender":
            if normalized in {"unissex", "unisex", "semgenero"}:
                return "unisex"
            if normalized.startswith("femin") or normalized in {"mulher", "women", "woman"}:
                return "female"
            if normalized.startswith("mascul") or normalized in {"homem", "men", "man"}:
                return "male"
            if normalized in {"infantil", "crianca", "criancas", "kids", "bebe", "bebes"}:
                return "kids"

        if attribute_key == "material":
            material_map = {
                "algodao": "cotton",
                "cotton": "cotton",
                "poliester": "polyester",
                "polyester": "polyester",
                "silicone": "silicone",
                "couro": "leather",
                "leather": "leather",
                "borracha": "rubber",
                "rubber": "rubber",
                "plastico": "plastic",
                "plastic": "plastic",
                "metal": "metal",
            }
            if normalized in material_map:
                return material_map[normalized]

        return text

    def _build_shopee_attribute_list(self, item: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
        existing = item.get("attribute_list")
        if isinstance(existing, list) and existing:
            normalized_existing = [deepcopy(attribute) for attribute in existing if isinstance(attribute, dict)]
            if normalized_existing:
                return normalized_existing, []

        raw_attributes = item.get("attributes")
        normalized_attributes = self._normalize_shopee_attribute_map(item)
        entries: list[dict[str, Any]] = []
        warnings: list[str] = []
        metadata_index = self._shopee_category_attribute_metadata(item)

        if isinstance(raw_attributes, list):
            for attribute in raw_attributes:
                if not isinstance(attribute, dict):
                    continue
                attribute_id = attribute.get("id")
                attribute_name = attribute.get("name")
                value_name = str(attribute.get("value_name") or attribute.get("value") or "").strip()
                if not value_name:
                    continue
                if isinstance(attribute_id, int):
                    entries.append(
                        {
                            "attribute_id": attribute_id,
                            "attribute_value_list": [{"value_name": value_name}],
                        }
                    )
                    continue
        skip_keys = {"description_plain_text", "currency_id", "source_url", "public_listing", "pictures"}
        candidate_keys = [
            key
            for key, value in normalized_attributes.items()
            if key not in skip_keys and str(value or "").strip()
        ]
        if not metadata_index:
            if candidate_keys:
                warnings.append(
                    "Shopee category attribute metadata was not loaded, so the draft did not synthesize attribute_list from inferred attributes. Fetch the category attributes first to get the required fields, allowed values, attribute IDs, and free-text rules."
                )
            return entries, warnings

        for key, value in normalized_attributes.items():
            if key in skip_keys:
                continue
            value_text = " ".join(str(value or "").split()).strip()
            if not value_text:
                continue
            if self._shopee_attribute_list_contains_value(entries, key, value_text):
                continue
            metadata = self._lookup_shopee_attribute_metadata(metadata_index, key)
            if not metadata:
                self._append_unique(
                    warnings,
                    f"Shopee category metadata did not expose an attribute definition for {self._shopee_attribute_payload_name(key)}, so it was left out of attribute_list.",
                )
                continue
            attribute_id = self._as_positive_int(metadata.get("attribute_id"))
            if attribute_id is None:
                self._append_unique(
                    warnings,
                    f"Shopee category metadata for {self._shopee_attribute_payload_name(key)} did not include a usable numeric attribute_id, so it was left out of attribute_list.",
                )
                continue
            if not self._shopee_attribute_value_is_allowed(metadata, value_text):
                self._append_unique(
                    warnings,
                    f"Shopee category metadata for {self._shopee_attribute_payload_name(key)} did not accept the value '{value_text}', so it was left out of attribute_list.",
                )
                continue
            entry = {
                "attribute_id": attribute_id,
                "attribute_value_list": [{"value_name": value_text}],
            }
            entries.append(entry)

        return entries, warnings

    def _lookup_shopee_attribute_metadata(
        self,
        metadata_index: dict[str, dict[str, Any]],
        key: str,
    ) -> dict[str, Any] | None:
        for candidate in self._shopee_attribute_metadata_keys(key):
            metadata = metadata_index.get(candidate)
            if metadata:
                return metadata
        return None

    def _shopee_attribute_metadata_keys(self, key: str) -> list[str]:
        normalized_key = self._normalize_attribute_text(key)
        alias_map = {
            "brand": ["brand", "marca"],
            "model": ["model", "modelo"],
            "gender": ["gender", "genero"],
            "material": ["material", "materialprincipal"],
            "sock_type": ["socktype", "tipodemeia", "tipomeia"],
            "sock_pattern": ["sockpattern", "desenhodameia", "desenho"],
        }
        candidates = alias_map.get(normalized_key, [normalized_key])
        payload_name_key = self._normalize_attribute_text(self._shopee_attribute_payload_name(key))
        if payload_name_key and payload_name_key not in candidates:
            candidates.append(payload_name_key)
        return candidates

    def _shopee_category_attribute_metadata(self, item: dict[str, Any]) -> dict[str, dict[str, Any]]:
        metadata_sources = (
            item.get("category_attribute_requirements"),
            item.get("category_attributes"),
            item.get("shopee_category_attributes"),
        )
        index: dict[str, dict[str, Any]] = {}
        for source in metadata_sources:
            if not isinstance(source, list):
                continue
            for attribute in source:
                if not isinstance(attribute, dict):
                    continue
                normalized_key = self._normalize_attribute_text(
                    attribute.get("name")
                    or attribute.get("attribute_name")
                    or attribute.get("display_name")
                    or attribute.get("attribute_id")
                    or attribute.get("id")
                    or ""
                )
                if not normalized_key:
                    continue
                value_candidates = attribute.get("allowed_values")
                if not isinstance(value_candidates, list):
                    value_candidates = attribute.get("values")
                if not isinstance(value_candidates, list):
                    value_candidates = attribute.get("attribute_value_list")
                index[normalized_key] = {
                    "attribute_id": attribute.get("attribute_id") or attribute.get("id"),
                    "allow_free_text": self._shopee_attribute_allows_free_text(attribute),
                    "allowed_values": value_candidates if isinstance(value_candidates, list) else [],
                    "required": bool(attribute.get("required") or attribute.get("is_required")),
                    "name": attribute.get("name")
                    or attribute.get("attribute_name")
                    or attribute.get("display_name")
                    or self._shopee_attribute_payload_name(normalized_key),
                }
        return index

    def _shopee_attribute_allows_free_text(self, attribute: dict[str, Any]) -> bool:
        if attribute.get("allow_free_text") is True or attribute.get("allow_custom_value") is True:
            return True
        input_type = str(attribute.get("input_type") or attribute.get("value_type") or "").strip().lower()
        return input_type in {"text", "input", "free_text", "string"}

    def _shopee_attribute_value_is_allowed(
        self,
        metadata: dict[str, Any],
        value_text: str,
    ) -> bool:
        allowed_values = metadata.get("allowed_values")
        if not isinstance(allowed_values, list) or not allowed_values:
            return bool(metadata.get("allow_free_text"))

        normalized_target = self._normalize_attribute_text(value_text)
        for candidate in allowed_values:
            if isinstance(candidate, dict):
                candidate_text = str(
                    candidate.get("value_name")
                    or candidate.get("name")
                    or candidate.get("display_name")
                    or candidate.get("value")
                    or ""
                ).strip()
            else:
                candidate_text = str(candidate or "").strip()
            if candidate_text and self._normalize_attribute_text(candidate_text) == normalized_target:
                return True

        return bool(metadata.get("allow_free_text"))

    def _shopee_attribute_list_contains_value(
        self,
        entries: list[dict[str, Any]],
        key: str,
        value: str,
    ) -> bool:
        normalized_key = self._normalize_attribute_text(key)
        normalized_value = self._normalize_attribute_text(value)
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            entry_key = self._normalize_attribute_text(
                entry.get("attribute_name") or entry.get("attribute_id") or ""
            )
            value_list = entry.get("attribute_value_list")
            if not isinstance(value_list, list):
                continue
            entry_values = [
                self._normalize_attribute_text(item.get("value_name") or "")
                for item in value_list
                if isinstance(item, dict)
            ]
            if normalized_value in entry_values and (
                not entry_key or entry_key == normalized_key
            ):
                return True
        return False

    def _shopee_attribute_payload_name(self, key: str) -> str:
        mapping = {
            "brand": "Marca",
            "model": "Modelo",
            "gender": "Gênero",
            "material": "Material principal",
            "sock_type": "Tipo de meia",
            "sock_pattern": "Desenho da meia",
        }
        return mapping.get(key, key.replace("_", " ").strip().title())

    def _collect_shopee_image_urls(self, item: dict[str, Any]) -> list[str]:
        image_urls: list[str] = []

        image_payload = item.get("image")
        if isinstance(image_payload, dict):
            for image_url in image_payload.get("image_url_list", []):
                text = str(image_url or "").strip()
                if text and text not in image_urls:
                    image_urls.append(text)

        image_info = item.get("image_info")
        if isinstance(image_info, dict):
            for image_url in image_info.get("image_url_list", []):
                text = str(image_url or "").strip()
                if text and text not in image_urls:
                    image_urls.append(text)

        for picture in item.get("pictures", []):
            if not isinstance(picture, dict):
                continue
            text = str(picture.get("source") or "").strip()
            if text and text not in image_urls:
                image_urls.append(text)

        return image_urls

    def _normalize_shopee_dimension(self, item: dict[str, Any]) -> dict[str, int]:
        raw_dimension = item.get("dimension")
        if isinstance(raw_dimension, dict):
            dimension = {}
            for key in ("package_length", "package_width", "package_height"):
                number = self._as_positive_int(raw_dimension.get(key))
                if number is not None:
                    dimension[key] = number
            return dimension

        dimension = {}
        field_mapping = {
            "package_length": "package_length",
            "package_width": "package_width",
            "package_height": "package_height",
            "length": "package_length",
            "width": "package_width",
            "height": "package_height",
        }
        for source_key, target_key in field_mapping.items():
            number = self._as_positive_int(item.get(source_key))
            if number is not None and target_key not in dimension:
                dimension[target_key] = number
        return dimension

    def _as_positive_int(self, value: Any) -> int | None:
        if value in (None, ""):
            return None
        try:
            parsed = int(float(value))
        except (TypeError, ValueError):
            return None
        return parsed if parsed > 0 else None

    def _as_positive_float(self, value: Any) -> float | None:
        if value in (None, ""):
            return None
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return None
        return parsed if parsed > 0 else None

    def _category_requirements_prompt_block(self, preflight: dict[str, Any] | None) -> str:
        if not isinstance(preflight, dict):
            return ""

        gtin = preflight.get("gtin") if isinstance(preflight.get("gtin"), dict) else {}
        if isinstance(preflight.get("preflight"), dict):
            preflight = preflight["preflight"]

        required_attributes = [
            str(attribute.get("id") or attribute.get("name") or "").strip()
            for attribute in preflight.get("required_attributes") or []
            if isinstance(attribute, dict) and str(attribute.get("id") or attribute.get("name") or "").strip()
        ]
        conditional_attributes = [
            str(attribute.get("id") or attribute.get("name") or "").strip()
            for attribute in preflight.get("conditional_required_attributes") or []
            if isinstance(attribute, dict) and str(attribute.get("id") or attribute.get("name") or "").strip()
        ]
        missing_required = [
            str(attribute.get("id") or attribute.get("name") or "").strip()
            for attribute in preflight.get("missing_required_attributes") or []
            if isinstance(attribute, dict) and str(attribute.get("id") or attribute.get("name") or "").strip()
        ]
        missing_conditional = [
            str(attribute.get("id") or attribute.get("name") or "").strip()
            for attribute in preflight.get("missing_conditional_required_attributes") or []
            if isinstance(attribute, dict) and str(attribute.get("id") or attribute.get("name") or "").strip()
        ]
        if not any((required_attributes, conditional_attributes, missing_required, missing_conditional)):
            return ""

        lines = ["Mercado Livre category attribute rules for this listing:"]
        if required_attributes:
            lines.append(f"- Required attributes: {', '.join(required_attributes[:12])}")
        if conditional_attributes:
            lines.append(
                f"- Conditional-required attributes: {', '.join(conditional_attributes[:12])}"
            )
        if missing_required:
            lines.append(
                f"- Missing required attributes in the current payload: {', '.join(missing_required[:12])}"
            )
        if missing_conditional:
            lines.append(
                f"- Missing conditional-required attributes in the current payload: {', '.join(missing_conditional[:12])}"
            )
        if gtin.get("empty_gtin_reason_applied"):
            lines.append("- GTIN note: if no GTIN/EAN is provided, keep EMPTY_GTIN_REASON and do not invent a GTIN.")
        if gtin.get("has_gtin"):
            lines.append("- GTIN note: a GTIN/EAN exists, so do not add EMPTY_GTIN_REASON.")
        lines.append("")
        return "\n".join(lines)

    def _gtin_analysis_prompt_block(self, gtin_analysis: dict[str, Any] | None) -> str:
        if not isinstance(gtin_analysis, dict) or not gtin_analysis:
            return ""

        status = str(gtin_analysis.get("status") or "").strip()
        summary = str(gtin_analysis.get("summary") or "").strip()
        recommended_action = str(gtin_analysis.get("recommended_action") or "").strip()
        if not any((status, summary, recommended_action)):
            return ""

        lines = ["GTIN scan for this draft:"]
        if status:
            lines.append(f"- Status: {status}")
        decision_source = str(gtin_analysis.get("gtin_decision_source") or "").strip()
        if decision_source:
            lines.append(f"- Decision source: {decision_source}")
        if summary:
            lines.append(f"- Summary: {summary}")
        if recommended_action:
            lines.append(f"- Recommended action: {recommended_action}")
        conditional_preflight = gtin_analysis.get("conditional_preflight")
        if isinstance(conditional_preflight, dict) and conditional_preflight.get("available"):
            lines.append(
                "- Conditional check: Mercado Livre returned a payload-specific conditional attribute decision."
            )
            if conditional_preflight.get("accepted_missing_gtin"):
                lines.append("- Conditional outcome: EMPTY_GTIN_REASON was accepted for the current payload.")
            elif conditional_preflight.get("gtin_required"):
                lines.append("- Conditional outcome: Mercado Livre still requested a real GTIN/EAN.")
        catalog_lookup = gtin_analysis.get("catalog_lookup")
        if isinstance(catalog_lookup, dict) and catalog_lookup.get("attempted"):
            if catalog_lookup.get("matched"):
                lines.append(
                    f"- Catalog outcome: matched catalog_product_id {catalog_lookup.get('catalog_product_id')}."
                )
            else:
                lines.append("- Catalog outcome: no safe active catalog product match was found.")
        for hint in gtin_analysis.get("hints") or []:
            hint_text = str(hint).strip()
            if hint_text:
                lines.append(f"- Hint: {hint_text}")
        lines.append("")
        return "\n".join(lines)

    def _build_heuristic_draft(
        self,
        payload: MarketplaceListingDraftRequest,
    ) -> MarketplaceListingDraftResponse:
        item = deepcopy(payload.item)
        raw_title = self._sanitize_marketplace_title(str(item.get("title") or "").strip())
        item["title"] = raw_title
        normalized_title = raw_title.lower()
        original_brand = self._attribute_brand(item)
        title_brand = self._title_brand(raw_title) if self._can_confidently_infer_brand(raw_title) else ""
        brand = original_brand or title_brand
        model = self._extract_model(raw_title, brand)
        bluetooth_version = self._extract_bluetooth_version(raw_title)
        is_earbud = any(
            token in normalized_title
            for token in ("fone", "earbud", "earbuds", "headset", "bluetooth", "in-ear")
        )
        supports_anc = "anc" in normalized_title
        supports_enc = "enc" in normalized_title
        has_tws = "tws" in normalized_title
        in_ear = any(token in normalized_title for token in ("in-ear", "in ear", "inear"))
        microphone_count = self._extract_microphone_count(raw_title)
        can_compact_title = bool(
            is_earbud
            or bluetooth_version
            or supports_anc
            or supports_enc
            or has_tws
            or microphone_count
            or (brand and model)
        )

        title_parts = []
        if can_compact_title and brand:
            title_parts.append(brand)
        if can_compact_title and model:
            title_parts.append(model)
        if is_earbud:
            title_parts.append("Fone Bluetooth")
        if supports_anc:
            title_parts.append("ANC")
        if has_tws:
            title_parts.append("TWS")
        if bluetooth_version:
            title_parts.append(f"Bluetooth {bluetooth_version}")
        if microphone_count:
            title_parts.append(f"{microphone_count} Microfones")
        elif supports_enc:
            title_parts.append("ENC")

        improved_title = (
            self._fit_title(title_parts, raw_title)
            if can_compact_title
            else self._build_generic_compact_title(raw_title)
        )
        item["title"] = improved_title
        if brand:
            self._upsert_attribute(item, "BRAND", brand)

        suggested_attributes: list[MarketplaceListingDraftAttributeSuggestion] = []
        if model:
            suggested_attributes.append(
                MarketplaceListingDraftAttributeSuggestion(name="Modelo", value=model)
            )
        if bluetooth_version:
            suggested_attributes.append(
                MarketplaceListingDraftAttributeSuggestion(
                    name="Versão do Bluetooth",
                    value=bluetooth_version,
                )
            )
        if supports_anc:
            suggested_attributes.append(
                MarketplaceListingDraftAttributeSuggestion(
                    name="Cancelamento de ruído",
                    value="ANC",
                )
            )
        if supports_enc:
            suggested_attributes.append(
                MarketplaceListingDraftAttributeSuggestion(
                    name="Microfones para chamada",
                    value="ENC",
                )
            )
        if in_ear:
            suggested_attributes.append(
                MarketplaceListingDraftAttributeSuggestion(name="Formato", value="In-ear")
            )

        description_lines = [improved_title]
        feature_lines = []
        if bluetooth_version:
            feature_lines.append(f"Bluetooth {bluetooth_version} para conexao sem fio mais atual.")
        if supports_anc:
            feature_lines.append("ANC para reduzir ruido externo no uso do dia a dia.")
        if supports_enc:
            feature_lines.append("ENC para chamadas mais limpas e melhor captura de voz.")
        if microphone_count:
            feature_lines.append(f"{microphone_count} microfones para reforcar a qualidade nas chamadas.")
        if in_ear:
            feature_lines.append("Formato in-ear para encaixe pratico no uso continuo.")
        if not feature_lines:
            feature_lines.append("Destaque os diferenciais reais do produto nas primeiras linhas do anuncio.")

        description_lines.extend(["", *feature_lines, ""])
        description_lines.append(
            "Revise as fotos reais, atributos obrigatorios da categoria e o que vai na caixa antes de publicar."
        )
        if payload.notes:
            description_lines.extend(["", f"Observacoes do operador: {payload.notes.strip()}"])
        description_plain_text = "\n".join(line for line in description_lines if line is not None).strip()

        rationale = [
            "O titulo foi encurtado para ficar mais legivel e reduzir risco de exceder o limite da categoria.",
            "A marca foi alinhada com o nome do produto para evitar inconsistencia entre titulo e atributo.",
            "A descricao foi reescrita com foco em beneficios verificaveis e sem promessas nao confirmadas.",
        ]

        warnings = []
        if len(raw_title) > self.safe_title_length:
            warnings.append(
                f"The original title had {len(raw_title)} characters, so the draft uses a shorter safer version."
            )
        picture_sources = [
            str(picture.get("source") or "").strip()
            for picture in item.get("pictures", [])
            if isinstance(picture, dict)
        ]
        if any("httpbin.org" in source or "example.com" in source for source in picture_sources):
            warnings.append(
                "Replace test image URLs with real public product image URLs before validation or publish."
            )
        if original_brand and title_brand and original_brand.lower() != title_brand.lower():
            warnings.append(
                f"Brand was adjusted from '{original_brand}' to '{title_brand}' to match the product title."
            )
        if brand and "brand" in raw_title.lower() and brand.lower() not in raw_title.lower():
            warnings.append(
                "The detected brand was normalized from the payload and may need a manual review."
            )
        if not payload.description_plain_text:
            warnings.append(
                "This draft created a fresh plain-text description because no description was provided."
            )

        return MarketplaceListingDraftResponse(
            marketplace=payload.marketplace,
            source="heuristic",
            title=improved_title,
            description_plain_text=description_plain_text,
            draft_item=item,
            suggested_attributes=suggested_attributes,
            rationale=rationale,
            warnings=warnings,
            blocking_issues=[],
            preflight=None,
            conditional_preflight=None,
            catalog_lookup=None,
            gtin_decision_source=None,
            gtin_analysis=None,
        )

    def _merge_openai_draft(
        self,
        payload: MarketplaceListingDraftRequest,
        heuristic: MarketplaceListingDraftResponse,
        structured: dict[str, Any],
    ) -> MarketplaceListingDraftResponse:
        item = deepcopy(heuristic.draft_item)
        title = str(structured.get("title") or heuristic.title).strip() or heuristic.title
        title = self._truncate_text(title, self.safe_title_length)
        item["title"] = title

        brand = str(structured.get("brand") or "").strip()
        if brand:
            self._upsert_attribute(item, "BRAND", brand)

        description_plain_text = str(
            structured.get("description_plain_text") or heuristic.description_plain_text
        ).strip() or heuristic.description_plain_text

        suggested_attributes = self._normalize_suggested_attributes(
            structured.get("suggested_attributes")
        )
        rationale = self._normalize_string_list(structured.get("rationale")) or heuristic.rationale
        warnings = heuristic.warnings + self._normalize_string_list(structured.get("warnings"))
        source = "openai+learning" if "learning" in heuristic.source else "openai"

        return MarketplaceListingDraftResponse(
            marketplace=payload.marketplace,
            source=source,
            title=title,
            description_plain_text=description_plain_text,
            draft_item=item,
            suggested_attributes=suggested_attributes or heuristic.suggested_attributes,
            rationale=rationale,
            warnings=warnings,
            blocking_issues=heuristic.blocking_issues,
            preflight=heuristic.preflight,
            conditional_preflight=heuristic.conditional_preflight,
            catalog_lookup=heuristic.catalog_lookup,
            gtin_decision_source=heuristic.gtin_decision_source,
            gtin_analysis=heuristic.gtin_analysis,
        )

    def _parse_response_json(self, text: str) -> dict[str, Any]:
        candidate = text.strip()
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            start = candidate.find("{")
            end = candidate.rfind("}")
            if start < 0 or end <= start:
                raise
            parsed = json.loads(candidate[start : end + 1])
        if not isinstance(parsed, dict):
            raise ValueError("Model output was not a JSON object.")
        return parsed

    def _summarize_openai_error(self, exc: Exception) -> str:
        class_name = exc.__class__.__name__
        message = " ".join(str(exc).split()).strip()
        normalized = f"{class_name} {message}".lower()

        if "authentication" in normalized or "invalid api key" in normalized:
            return "check API key and project access"
        if "permission" in normalized or "insufficient_quota" in normalized or "rate limit" in normalized:
            return "check billing, model access, and rate limits"
        if "connection" in normalized or "timeout" in normalized or "apiconnectionerror" in normalized:
            return "check network access to the configured LLM API"
        if "no text output" in normalized:
            return "the model returned no text output"
        if "json" in normalized or "model output was not a json object" in normalized:
            return "the model response was not valid JSON"
        if message:
            return message[:200]
        return class_name

    def _attribute_brand(self, item: dict[str, Any]) -> str:
        attributes = item.get("attributes")
        if isinstance(attributes, dict):
            for key in ("brand", "marca"):
                value = str(attributes.get(key) or "").strip()
                if value:
                    return value
        for attribute in item.get("attributes", []):
            if not isinstance(attribute, dict):
                continue
            attribute_id = str(attribute.get("id") or attribute.get("name") or "").strip().upper()
            if attribute_id == "BRAND":
                value = str(attribute.get("value_name") or attribute.get("value") or "").strip()
                if value:
                    return value
        return ""

    def _attribute_value(self, item: dict[str, Any], key: str) -> str:
        attributes = item.get("attributes")
        if isinstance(attributes, dict):
            return str(attributes.get(key) or "").strip()
        if isinstance(attributes, list):
            target = key.strip().upper()
            for attribute in attributes:
                if not isinstance(attribute, dict):
                    continue
                attribute_id = str(attribute.get("id") or attribute.get("name") or "").strip().upper()
                if attribute_id == target:
                    value = str(attribute.get("value_name") or attribute.get("value") or "").strip()
                    if value:
                        return value
        return ""

    def _normalize_shopee_attribute_map(self, item: dict[str, Any]) -> dict[str, Any]:
        raw_attributes = item.get("attributes")
        if isinstance(raw_attributes, dict):
            return dict(raw_attributes)

        normalized: dict[str, Any] = {}
        if not isinstance(raw_attributes, list):
            return normalized

        for attribute in raw_attributes:
            if not isinstance(attribute, dict):
                continue
            attribute_id = str(attribute.get("id") or attribute.get("name") or "").strip()
            value = str(attribute.get("value_name") or attribute.get("value") or "").strip()
            if not attribute_id or not value:
                continue
            normalized_key = {
                "BRAND": "brand",
                "MODEL": "model",
            }.get(attribute_id.upper(), attribute_id.lower())
            normalized.setdefault(normalized_key, value)
        return normalized

    def _normalize_attribute_text(self, value: str) -> str:
        ascii_text = (
            unicodedata.normalize("NFKD", str(value or ""))
            .encode("ascii", "ignore")
            .decode("ascii")
        )
        return re.sub(r"[^a-z0-9]+", "", ascii_text.casefold())

    def _title_brand(self, raw_title: str) -> str:
        return self._title_leading_brand_candidate(raw_title)

    def _sanitize_marketplace_title(self, raw_title: str) -> str:
        cleaned = self._truncate_text(" ".join(raw_title.split()).strip(), 180)
        if not cleaned:
            return ""
        cleaned = re.sub(r"\s*[-|]\s*AliExpress(?:\s+\d+)?\s*$", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s+AliExpress(?:\s+\d+)?\s*$", "", cleaned, flags=re.IGNORECASE)
        return cleaned.strip(" -|")

    def _can_confidently_infer_brand(self, raw_title: str) -> bool:
        tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]*", raw_title)
        if not tokens:
            return False

        first = tokens[0].strip(" -_,.")
        if not first or first.casefold() in self._generic_title_tokens:
            return False

        if first.isupper() and len(first) >= 2:
            return True

        second = tokens[1].strip(" -_,.") if len(tokens) > 1 else ""
        if second and re.fullmatch(r"[A-Za-z]*\d+[A-Za-z0-9\-]*", second):
            return True

        return False

    def _extract_model(self, raw_title: str, brand: str) -> str:
        if not raw_title:
            return ""
        normalized = raw_title.replace("_", " ").replace("/", " ")
        if brand:
            normalized = re.sub(rf"^{re.escape(brand)}[\s\-]*", "", normalized, flags=re.IGNORECASE)
        match = re.search(r"\b([A-Za-z]*\d+[A-Za-z0-9\-]*)\b", normalized)
        return match.group(1).upper() if match else ""

    def _extract_bluetooth_version(self, raw_title: str) -> str:
        match = re.search(r"bluetooth\s*([0-9]+(?:\.[0-9]+)?)", raw_title, flags=re.IGNORECASE)
        return match.group(1) if match else ""

    def _extract_microphone_count(self, raw_title: str) -> str:
        match = re.search(r"(\d+)\s*microfones?", raw_title, flags=re.IGNORECASE)
        return match.group(1) if match else ""

    def _extract_material(self, raw_title: str) -> str:
        normalized = str(raw_title or "").casefold()
        material_map = (
            ("algod", "cotton"),
            ("coton", "cotton"),
            ("silicone", "silicone"),
            ("poliester", "polyester"),
            ("polyester", "polyester"),
            ("couro", "leather"),
            ("leather", "leather"),
            ("borracha", "rubber"),
            ("rubber", "rubber"),
            ("plast", "plastic"),
            ("alumin", "aluminum"),
            ("inox", "stainless_steel"),
            ("metal", "metal"),
        )
        for token, value in material_map:
            if token in normalized:
                return value
        return ""

    def _extract_gender(self, raw_title: str) -> str:
        normalized = str(raw_title or "").casefold()
        if "unissex" in normalized or "unisex" in normalized:
            return "unisex"
        if "femin" in normalized:
            return "female"
        if "mascul" in normalized:
            return "male"
        if "infantil" in normalized or "crianca" in normalized or "criança" in normalized:
            return "kids"
        return ""

    def _fit_title(self, title_parts: list[str], fallback_title: str) -> str:
        cleaned_parts = [part.strip() for part in title_parts if part and part.strip()]
        if not cleaned_parts:
            return self._truncate_text(fallback_title, self.safe_title_length)

        working_parts = cleaned_parts[:]
        while working_parts:
            candidate = " ".join(working_parts)
            if len(candidate) <= self.safe_title_length:
                return candidate
            working_parts.pop()

        return self._truncate_text(" ".join(cleaned_parts), self.safe_title_length)

    def _build_generic_compact_title(self, raw_title: str) -> str:
        segments = [
            segment.strip(" -|,")
            for segment in re.split(r"\s*[,;|]\s*", raw_title)
            if segment and segment.strip(" -|,")
        ]
        if not segments:
            return self._truncate_text(raw_title, self.safe_title_length)

        compact_segments: list[str] = []
        for segment in segments:
            normalized_segment = segment.casefold()
            if "aliexpress" in normalized_segment:
                continue
            if segment.casefold() in {part.casefold() for part in compact_segments}:
                continue
            candidate = " ".join(compact_segments + [segment]).strip()
            if len(candidate) <= self.safe_title_length:
                compact_segments.append(segment)
                continue
            if not compact_segments:
                compact_segments.append(self._truncate_text(segment, self.safe_title_length))
            break

        fallback = " ".join(compact_segments).strip() or raw_title
        return self._truncate_text(fallback, self.safe_title_length)

    def _resolve_generic_brand_value(
        self,
        missing_required: list[dict[str, Any]],
    ) -> str:
        brand_definition = next(
            (
                attribute
                for attribute in missing_required
                if str(attribute.get("id") or "").strip().upper() == "BRAND"
            ),
            None,
        )
        if not isinstance(brand_definition, dict):
            return ""

        value_type = str(brand_definition.get("value_type") or "").strip().lower()
        sample_values = [
            str(value).strip()
            for value in brand_definition.get("sample_values") or []
            if str(value).strip()
        ]

        generic_keywords = ("gener", "sem marca", "no brand", "outra")
        for sample in sample_values:
            normalized = sample.casefold()
            if any(keyword in normalized for keyword in generic_keywords):
                return sample

        if value_type not in {"list"}:
            return "Sem marca"
        return ""

    def _truncate_text(self, value: str, max_length: int) -> str:
        value = " ".join(value.split()).strip()
        if len(value) <= max_length:
            return value
        truncated = value[: max_length + 1]
        if " " in truncated:
            truncated = truncated.rsplit(" ", 1)[0]
        return truncated.strip(" -|,")

    def _upsert_attribute(self, item: dict[str, Any], attribute_id: str, value_name: str) -> None:
        attributes = item.get("attributes")
        if not isinstance(attributes, list):
            attributes = []
            item["attributes"] = attributes

        for attribute in attributes:
            if not isinstance(attribute, dict):
                continue
            current_id = str(attribute.get("id") or attribute.get("name") or "").strip().upper()
            if current_id == attribute_id.upper():
                attribute["id"] = attribute_id
                attribute["value_name"] = value_name
                return

        attributes.append({"id": attribute_id, "value_name": value_name})

    def _humanize_attribute_label(self, attribute_id: str) -> str:
        text = str(attribute_id or "").strip().replace("_", " ")
        return text.title() if text else "Attribute"

    def _remove_attribute(self, item: dict[str, Any], attribute_id: str) -> None:
        target = attribute_id.strip().upper()
        attributes = item.get("attributes")
        if isinstance(attributes, list):
            item["attributes"] = [
                attribute
                for attribute in attributes
                if not (
                    isinstance(attribute, dict)
                    and str(attribute.get("id") or attribute.get("name") or "").strip().upper() == target
                )
            ]

        variations = item.get("variations")
        if not isinstance(variations, list):
            return
        normalized_variations = []
        for variation in variations:
            if not isinstance(variation, dict):
                normalized_variations.append(variation)
                continue
            normalized_variation = dict(variation)
            for key in ("attributes", "attribute_combinations"):
                current = normalized_variation.get(key)
                if not isinstance(current, list):
                    continue
                normalized_variation[key] = [
                    attribute
                    for attribute in current
                    if not (
                        isinstance(attribute, dict)
                        and str(attribute.get("id") or attribute.get("name") or "").strip().upper() == target
                    )
                ]
            normalized_variations.append(normalized_variation)
        item["variations"] = normalized_variations

    def _item_has_attribute(self, item: dict[str, Any], attribute_id: str) -> bool:
        for attribute in item.get("attributes", []):
            if not isinstance(attribute, dict):
                continue
            current_id = str(attribute.get("id") or attribute.get("name") or "").strip().upper()
            if current_id == attribute_id.upper():
                return True
        return False

    def _ensure_suggested_attribute(
        self,
        suggestions: list[MarketplaceListingDraftAttributeSuggestion],
        name: str,
        value: str,
    ) -> None:
        if not name or not value:
            return
        normalized_name = name.strip().lower()
        normalized_value = value.strip().lower()
        for suggestion in suggestions:
            if suggestion.name.strip().lower() == normalized_name:
                suggestion.value = value
                return
            if suggestion.value.strip().lower() == normalized_value:
                return
        suggestions.append(
            MarketplaceListingDraftAttributeSuggestion(name=name, value=value)
        )

    def _title_starts_with_brand(self, title: str, brand: str) -> bool:
        candidate = self._title_leading_brand_candidate(title)
        return bool(candidate and brand and candidate.upper() == brand.strip().upper())

    def _title_leading_brand_candidate(self, title: str) -> str:
        tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]*", title)
        for token in tokens:
            normalized = token.strip().strip(" -_,.").upper()
            if not normalized or normalized.isdigit():
                continue
            if normalized.lower() in self._generic_title_tokens:
                continue
            return normalized
        return ""

    def _move_brand_to_title_front(self, title: str, brand: str, model: str | None = None) -> str:
        tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]*", title)
        rebuilt: list[str] = []
        if brand:
            rebuilt.append(brand)
        if model and model.upper() != brand.upper():
            rebuilt.append(model)

        seen = {part.upper() for part in rebuilt}
        for token in tokens:
            normalized = token.strip().strip(" -_,.").upper()
            if not normalized or normalized in seen:
                continue
            rebuilt.append(token)
            seen.add(normalized)
        return self._truncate_text(" ".join(rebuilt), self.safe_title_length)

    def _normalize_string_list(self, value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        normalized: list[str] = []
        for item in value:
            text = str(item).strip()
            if text:
                normalized.append(text)
        return normalized

    def _normalize_suggested_attributes(
        self,
        value: Any,
    ) -> list[MarketplaceListingDraftAttributeSuggestion]:
        if not isinstance(value, list):
            return []
        normalized: list[MarketplaceListingDraftAttributeSuggestion] = []
        for item in value:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            attribute_value = str(item.get("value") or "").strip()
            if not name or not attribute_value:
                continue
            normalized.append(
                MarketplaceListingDraftAttributeSuggestion(name=name, value=attribute_value)
            )
        return normalized

    def _append_unique(self, items: list[str], value: str) -> None:
        normalized = value.strip()
        if not normalized:
            return
        if normalized not in items:
            items.append(normalized)
