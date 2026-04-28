import asyncio
import logging
from copy import deepcopy

from fastapi import HTTPException
from sqlalchemy.orm import Session

from repositories import ListingRepository
from schemas import (
    MarketplaceIdeaDraftRequest,
    MarketplaceIdeaDraftResponse,
    MarketplaceIdeaPriceAnalysis,
    MarketplaceListingDraftRequest,
    MarketplaceListingDraftResponse,
    ListingWorkflowRequest,
    MarketplaceListingPublishRequest,
    MarketplaceListingPublishResponse,
    MarketplaceProductRecordRequest,
    MarketplaceSourceImportRequest,
    MarketplaceSourceImportResponse,
    ProductRecordRequest,
    ProductRecordResponse,
)
from services.marketplace_listing_draft_service import MarketplaceListingDraftService
from services.marketplace_listing_learning_service import MarketplaceListingLearningService
from services.marketplace_registry import get_marketplace_adapter
from services.marketplace_source_import_service import MarketplaceSourceImportService


logger = logging.getLogger(__name__)


class CatalogService:
    _idea_price_research_timeout_seconds = 20.0

    def __init__(self) -> None:
        self.draft_service = MarketplaceListingDraftService()
        self.learning_service = MarketplaceListingLearningService()
        self.source_import_service = MarketplaceSourceImportService()

    async def record_product(
        self,
        payload: ProductRecordRequest,
        session: Session,
    ) -> ProductRecordResponse:
        repository = ListingRepository(session)
        snapshot = repository.create_snapshot(payload.listing)
        session.commit()
        session.refresh(snapshot)
        return ProductRecordResponse(
            snapshot_id=snapshot.id,
            marketplace=snapshot.marketplace,
            listing_id=snapshot.external_listing_id,
            title=snapshot.title,
            category=snapshot.category,
            price=snapshot.current_price,
            cost=snapshot.cost,
            available_stock=snapshot.available_stock,
        )

    async def record_product_from_marketplace(
        self,
        payload: MarketplaceProductRecordRequest,
        session: Session,
    ) -> ProductRecordResponse:
        try:
            adapter = get_marketplace_adapter(payload.marketplace)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        try:
            item = await adapter.get_listing(payload.listing_id)
        except NotImplementedError as exc:
            raise HTTPException(status_code=501, detail=str(exc)) from exc

        listing = adapter.to_listing_context(
            item,
            ListingWorkflowRequest(
                marketplace=payload.marketplace,
                listing_id=payload.listing_id,
                cost=payload.cost,
                competitor_prices=payload.competitor_prices,
                views_last_7d=payload.views_last_7d,
                sales_last_30d=payload.sales_last_30d,
                conversion_rate=payload.conversion_rate,
                business_goal="catalog_record",
            ),
        )
        return await self.record_product(ProductRecordRequest(listing=listing), session=session)

    async def validate_marketplace_listing(
        self,
        payload: MarketplaceListingPublishRequest,
    ) -> MarketplaceListingPublishResponse:
        try:
            adapter = get_marketplace_adapter(payload.marketplace)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        try:
            validation = await adapter.validate_listing(payload.item)
        except NotImplementedError as exc:
            raise HTTPException(status_code=501, detail=str(exc)) from exc

        normalized_item = (validation or {}).get("normalized_item")
        if isinstance(normalized_item, dict) and normalized_item:
            try:
                self.learning_service.record_accepted_payload(
                    marketplace=payload.marketplace,
                    operation="POST /items/validate",
                    item=normalized_item,
                    summary="Mercado Livre accepted this validation payload.",
                )
            except Exception:
                logger.exception("Could not persist accepted marketplace validation payload for learning.")

        return MarketplaceListingPublishResponse(
            marketplace=payload.marketplace,
            validate_only=True,
            validation_passed=True,
            validation=(validation or {}).get("validation") or {},
            validation_error=(validation or {}).get("validation_error") or {},
            listing=None,
            description=None,
            normalized_item=normalized_item,
            preflight=(validation or {}).get("preflight"),
            conditional_preflight=(validation or {}).get("conditional_preflight"),
            catalog_lookup=(validation or {}).get("catalog_lookup"),
            gtin_decision_source=(validation or {}).get("gtin_decision_source"),
            gtin_analysis=(validation or {}).get("gtin_analysis"),
            force_publish_attempted=bool((validation or {}).get("force_publish_attempted")),
        )

    async def publish_marketplace_listing(
        self,
        payload: MarketplaceListingPublishRequest,
    ) -> MarketplaceListingPublishResponse:
        try:
            adapter = get_marketplace_adapter(payload.marketplace)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        try:
            result = await adapter.create_listing(
                payload.item,
                description_plain_text=payload.description_plain_text,
                validate_before_publish=payload.validate_before_publish,
            )
        except NotImplementedError as exc:
            raise HTTPException(status_code=501, detail=str(exc)) from exc

        normalized_item = result.get("normalized_item")
        if isinstance(normalized_item, dict) and normalized_item:
            try:
                self.learning_service.record_accepted_payload(
                    marketplace=payload.marketplace,
                    operation="POST /items",
                    item=normalized_item,
                    summary="Mercado Livre accepted this publish payload.",
                )
            except Exception:
                logger.exception("Could not persist accepted marketplace publish payload for learning.")

        return MarketplaceListingPublishResponse(
            marketplace=payload.marketplace,
            validate_only=False,
            validation_passed=bool(result.get("validation_passed", True)),
            validation=result.get("validation") or {},
            validation_error=result.get("validation_error") or {},
            listing=result.get("listing"),
            description=result.get("description") or {},
            normalized_item=normalized_item,
            preflight=result.get("preflight"),
            conditional_preflight=result.get("conditional_preflight"),
            catalog_lookup=result.get("catalog_lookup"),
            gtin_decision_source=result.get("gtin_decision_source"),
            gtin_analysis=result.get("gtin_analysis"),
            force_publish_attempted=bool(result.get("force_publish_attempted")),
        )

    async def draft_marketplace_listing(
        self,
        payload: MarketplaceListingDraftRequest,
    ) -> MarketplaceListingDraftResponse:
        title = str(payload.item.get("title") or "").strip()
        logger.warning(
            "catalog.draft_marketplace_listing.start marketplace=%s origin=%s title=%s has_notes=%s",
            payload.marketplace,
            payload.refinement_origin or "unspecified",
            title[:120],
            bool(str(payload.notes or "").strip()),
        )
        result = await self.draft_service.draft_listing(payload)
        logger.warning(
            "catalog.draft_marketplace_listing.done marketplace=%s origin=%s source=%s blocking_issues=%s",
            payload.marketplace,
            payload.refinement_origin or "unspecified",
            result.source,
            len(result.blocking_issues),
        )
        return result

    async def draft_marketplace_idea(
        self,
        payload: MarketplaceIdeaDraftRequest,
    ) -> MarketplaceIdeaDraftResponse:
        logger.warning(
            "catalog.draft_marketplace_idea.start marketplace=%s idea=%s research_marketplace=%s limit=%s has_search_url=%s has_seed_item=%s",
            payload.marketplace,
            str(payload.product_idea or "").strip()[:120],
            payload.price_research_marketplace,
            payload.price_research_limit,
            bool(str(payload.price_research_url or "").strip()),
            bool(payload.item),
        )
        try:
            adapter = get_marketplace_adapter(payload.marketplace)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        product_idea = " ".join(str(payload.product_idea or "").split()).strip()
        if len(product_idea) < 2:
            raise HTTPException(status_code=400, detail="Product idea must have at least 2 characters.")

        item = deepcopy(payload.item or {})
        item["title"] = product_idea
        if payload.marketplace == "mercadolivre" and item.get("available_quantity") in (None, "", 0):
            item["available_quantity"] = 1

        market_analysis_payload: dict[str, object] | None = None
        predict_categories = getattr(adapter, "predict_categories", None)

        predicted_category_id = str(item.get("category_id") or "").strip() or None
        predicted_category_name: str | None = None
        if callable(predict_categories) and not predicted_category_id:
            logger.warning(
                "catalog.draft_marketplace_idea.category_predict.start marketplace=%s idea=%s",
                payload.marketplace,
                product_idea[:120],
            )
            try:
                predicted_categories = await predict_categories(product_idea, limit=3)
            except Exception:
                logger.exception("Could not predict Mercado Livre categories for generic product idea draft.")
                predicted_categories = []
            if predicted_categories:
                top_category = predicted_categories[0] if isinstance(predicted_categories[0], dict) else {}
                predicted_category_id = str(
                    top_category.get("category_id")
                    or top_category.get("category")
                    or top_category.get("id")
                    or ""
                ).strip() or None
                predicted_category_name = str(
                    top_category.get("category_name")
                    or top_category.get("name")
                    or top_category.get("domain_name")
                    or ""
                ).strip() or None
                if predicted_category_id and not item.get("category_id"):
                    item["category_id"] = predicted_category_id
            logger.warning(
                "catalog.draft_marketplace_idea.category_predict.done marketplace=%s category_id=%s category_name=%s candidates=%s",
                payload.marketplace,
                predicted_category_id,
                predicted_category_name,
                len(predicted_categories),
            )

        market_analysis_warning: str | None = None
        try:
            logger.warning(
                "catalog.draft_marketplace_idea.price_research.start marketplace=%s idea=%s research_marketplace=%s limit=%s",
                payload.marketplace,
                product_idea[:120],
                payload.price_research_marketplace,
                payload.price_research_limit,
            )
            raw_market_analysis = await asyncio.wait_for(
                self.source_import_service.estimate_market_price_from_search(
                    query=payload.price_research_query or product_idea,
                    source_marketplace=payload.price_research_marketplace,
                    search_url=payload.price_research_url,
                    limit=payload.price_research_limit,
                    captured_source_items=[item.model_dump() for item in payload.captured_source_items],
                ),
                timeout=self._idea_price_research_timeout_seconds,
            )
        except TimeoutError:
            logger.warning(
                "catalog.draft_marketplace_idea.price_research.timeout marketplace=%s idea=%s timeout_seconds=%s",
                payload.marketplace,
                product_idea[:120],
                self._idea_price_research_timeout_seconds,
            )
            market_analysis_warning = (
                f"Source-marketplace price research timed out after about "
                f"{int(self._idea_price_research_timeout_seconds)} seconds, so the draft continued without sampled price data."
            )
            raw_market_analysis = None
        except Exception:
            logger.exception("Could not estimate source-marketplace price for generic product idea draft.")
            market_analysis_warning = (
                "Source-marketplace price research failed, so the draft continued without sampled price data."
            )
            raw_market_analysis = None
        if isinstance(raw_market_analysis, dict):
            market_analysis_payload = dict(raw_market_analysis)
            suggested_price = market_analysis_payload.get("suggested_price")
            research_currency = str(market_analysis_payload.get("currency_id") or "").strip().upper()
            if (
                item.get("price") in (None, "", 0)
                and isinstance(suggested_price, (int, float))
                and research_currency in {"", "BRL"}
            ):
                item["price"] = round(float(suggested_price), 2)
            logger.warning(
                "catalog.draft_marketplace_idea.price_research.done marketplace=%s research_marketplace=%s sample_count=%s suggested_price=%s currency=%s",
                payload.marketplace,
                market_analysis_payload.get("marketplace"),
                market_analysis_payload.get("sample_count"),
                market_analysis_payload.get("suggested_price"),
                research_currency or None,
            )

        notes_parts = []
        if payload.notes:
            notes_parts.append(payload.notes.strip())
        notes_parts.append(
            f"This draft started from a generic product idea: {product_idea}. Keep the listing generic unless brand, model, and claims are verified."
        )
        if isinstance(market_analysis_payload, dict) and isinstance(market_analysis_payload.get("suggested_price"), (int, float)):
            sample_count = int(market_analysis_payload.get("sample_count") or 0)
            suggested_price = float(market_analysis_payload["suggested_price"])
            research_marketplace = str(market_analysis_payload.get("marketplace") or payload.price_research_marketplace or "").strip()
            research_currency = str(market_analysis_payload.get("currency_id") or "").strip().upper() or "unknown currency"
            notes_parts.append(
                f"Source-marketplace scan on {research_marketplace} suggested price {suggested_price:.2f} {research_currency} based on {sample_count} comparable listing(s)."
            )

        logger.warning(
            "catalog.draft_marketplace_idea.draft.start marketplace=%s idea=%s category_id=%s seeded_price=%s",
            payload.marketplace,
            product_idea[:120],
            item.get("category_id"),
            item.get("price"),
        )
        draft = await self.draft_marketplace_listing(
            MarketplaceListingDraftRequest(
                marketplace=payload.marketplace,
                item=item,
                description_plain_text=payload.description_plain_text,
                notes="\n".join(notes_parts),
                refinement_origin="idea-draft",
            )
        )

        draft_warnings = list(draft.warnings)
        draft_rationale = list(draft.rationale)
        if isinstance(market_analysis_payload, dict):
            suggested_price = market_analysis_payload.get("suggested_price")
            sample_count = int(market_analysis_payload.get("sample_count") or 0)
            research_marketplace = str(market_analysis_payload.get("marketplace") or payload.price_research_marketplace or "").strip()
            research_currency = str(market_analysis_payload.get("currency_id") or "").strip().upper()
            if isinstance(suggested_price, (int, float)) and sample_count > 0:
                draft_rationale.append(
                    f"The payload price was researched from {research_marketplace} listings for '{product_idea}', using a median-like estimate across {sample_count} sampled result(s)."
                )
            if research_currency and research_currency != "BRL":
                draft_warnings.append(
                    f"The sampled source listings used {research_currency}, so the suggested price was not copied directly into the Mercado Livre payload."
                )
            for warning in market_analysis_payload.get("warnings") or []:
                warning_text = str(warning or "").strip()
                if warning_text:
                    draft_warnings.append(warning_text)
        if market_analysis_warning:
            draft_warnings.append(market_analysis_warning)
        if not draft.draft_item.get("pictures"):
            draft_warnings.append(
                "This generic draft does not include product images yet. Add real public image URLs before validation or publish."
            )
        draft = draft.model_copy(
            update={
                "warnings": self._dedupe_strings(draft_warnings),
                "rationale": self._dedupe_strings(draft_rationale),
            }
        )

        market_analysis = (
            MarketplaceIdeaPriceAnalysis.model_validate(market_analysis_payload)
            if isinstance(market_analysis_payload, dict)
            else None
        )
        logger.warning(
            "catalog.draft_marketplace_idea.done marketplace=%s idea=%s source=%s category_id=%s sample_count=%s warnings=%s",
            payload.marketplace,
            product_idea[:120],
            draft.source,
            draft.draft_item.get("category_id"),
            market_analysis.sample_count if market_analysis else 0,
            len(draft.warnings),
        )
        return MarketplaceIdeaDraftResponse(
            marketplace=payload.marketplace,
            product_idea=product_idea,
            market_analysis=market_analysis,
            draft=draft,
        )

    async def import_marketplace_source(
        self,
        payload: MarketplaceSourceImportRequest,
    ) -> MarketplaceSourceImportResponse:
        return await self.source_import_service.import_source(payload)

    @staticmethod
    def _dedupe_strings(values: list[str]) -> list[str]:
        deduped: list[str] = []
        seen: set[str] = set()
        for value in values:
            text = str(value or "").strip()
            if not text:
                continue
            if text in seen:
                continue
            deduped.append(text)
            seen.add(text)
        return deduped
