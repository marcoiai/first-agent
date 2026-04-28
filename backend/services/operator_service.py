import asyncio
from datetime import datetime, timezone
from threading import Lock, Thread
from typing import Any
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy.orm import Session

from config import get_settings
from schemas import (
    DirectListingWorkflowRequest,
    MarketplaceCapturedSourceItem,
    ListingDecisionRequest,
    MarketplaceGtinScanItem,
    MarketplaceGtinScanJobResponse,
    MarketplaceGtinScanRequest,
    MarketplaceGtinScanResponse,
    MarketplaceSourceImportRequest,
    SellerSyncRequest,
    SellerSyncResponse,
    ListingWorkflowRequest,
    ListingWorkflowResponse,
)
from services.agent_service import AgentService
from services.marketplace_registry import get_marketplace_adapter
from services.marketplace_source_import_service import MarketplaceSourceImportService


class OperatorService:
    _gtin_scan_jobs: dict[str, dict[str, Any]] = {}
    _gtin_scan_jobs_lock = Lock()

    def __init__(self) -> None:
        self.settings = get_settings()
        self.agent_service = AgentService()
        self.source_import_service = MarketplaceSourceImportService()

    @staticmethod
    def _utc_now() -> datetime:
        return datetime.now(timezone.utc)

    def _resolve_gtin_scan_marketplace(self, payload: MarketplaceGtinScanRequest) -> str:
        requested = str(payload.marketplace or "").strip() or "mercadolivre"
        normalized = requested.lower()
        has_source_urls = any(str(source_url).strip() for source_url in payload.source_urls)
        external_source_aliases = {
            "aliexpress",
            "ali_express",
            "shopee",
            "amazon",
            "shein",
            "temu",
        }
        if has_source_urls and normalized in external_source_aliases:
            return "mercadolivre"
        return requested

    async def evaluate_listing_from_marketplace(
        self,
        payload: ListingWorkflowRequest,
        session: Session | None,
    ) -> ListingWorkflowResponse:
        try:
            adapter = get_marketplace_adapter(payload.marketplace)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        try:
            item = await adapter.get_listing(payload.listing_id)
        except NotImplementedError as exc:
            raise HTTPException(status_code=501, detail=str(exc)) from exc

        listing = adapter.to_listing_context(item, payload)
        evaluation = await self.agent_service.evaluate_listing(
            ListingDecisionRequest(
                listing=listing,
                business_goal=payload.business_goal,
            ),
            session=session,
        )
        return ListingWorkflowResponse(listing=listing, evaluation=evaluation)

    async def evaluate_direct_listing(
        self,
        payload: DirectListingWorkflowRequest,
        session: Session | None,
    ) -> ListingWorkflowResponse:
        evaluation = await self.agent_service.evaluate_listing(
            ListingDecisionRequest(
                listing=payload.listing,
                business_goal=payload.business_goal,
            ),
            session=session,
        )
        return ListingWorkflowResponse(listing=payload.listing, evaluation=evaluation)

    async def sync_seller_listings(
        self,
        payload: SellerSyncRequest,
        session: Session | None,
    ) -> SellerSyncResponse:
        try:
            adapter = get_marketplace_adapter(payload.marketplace)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        try:
            listing_ids = await adapter.list_seller_listing_ids(
                seller_id=payload.seller_id,
                limit=payload.limit,
            )
        except NotImplementedError as exc:
            raise HTTPException(status_code=501, detail=str(exc)) from exc

        results: list[ListingWorkflowResponse] = []
        for listing_id in listing_ids:
            result = await self.evaluate_listing_from_marketplace(
                ListingWorkflowRequest(
                    marketplace=payload.marketplace,
                    listing_id=listing_id,
                    cost=payload.cost,
                    competitor_prices=payload.competitor_prices,
                    views_last_7d=payload.views_last_7d,
                    sales_last_30d=payload.sales_last_30d,
                    conversion_rate=payload.conversion_rate,
                    business_goal=payload.business_goal,
                ),
                session=session,
            )
            results.append(result)

        return SellerSyncResponse(
            marketplace=payload.marketplace,
            seller_id=payload.seller_id,
            synced_count=len(results),
            results=results,
        )

    async def scan_seller_gtin(
        self,
        payload: MarketplaceGtinScanRequest,
        job_id: str | None = None,
    ) -> MarketplaceGtinScanResponse:
        resolved_marketplace = self._resolve_gtin_scan_marketplace(payload)
        try:
            adapter = get_marketplace_adapter(resolved_marketplace)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        analyze_gtin = getattr(adapter, "analyze_gtin_requirement", None)
        if not callable(analyze_gtin):
            raise HTTPException(
                status_code=501,
                detail=f"{resolved_marketplace} GTIN scanning is not implemented yet.",
            )
        predict_categories = getattr(adapter, "predict_categories", None)

        listing_ids = [str(listing_id).strip() for listing_id in payload.listing_ids if str(listing_id).strip()]
        captured_source_items = [
            item
            for item in payload.captured_source_items
            if str(item.source_url or "").strip()
        ]
        captured_source_urls = {
            str(item.source_url or "").strip()
            for item in captured_source_items
            if str(item.source_url or "").strip()
        }
        source_urls = [
            str(source_url).strip()
            for source_url in payload.source_urls
            if str(source_url).strip() and str(source_url).strip() not in captured_source_urls
        ]
        results: list[MarketplaceGtinScanItem] = []

        if captured_source_items:
            captured_results, captured_tasks = self._prepare_captured_source_item_tasks(
                payload,
                captured_source_items,
                analyze_gtin,
                predict_categories if callable(predict_categories) else None,
            )
            results.extend(captured_results)
            remaining_captured_limit = max(payload.limit - len(results), 0)
            total_count = len(results) + min(len(captured_tasks), remaining_captured_limit)
            self._publish_gtin_scan_job_progress(
                job_id,
                marketplace=resolved_marketplace,
                seller_id=payload.seller_id,
                results=results,
                total_count=total_count,
            )
            results.extend(
                await self._run_gtin_scan_tasks(
                    captured_tasks,
                    remaining_captured_limit,
                    job_id=job_id,
                    marketplace=resolved_marketplace,
                    seller_id=payload.seller_id,
                    existing_results=results,
                    total_count=total_count,
                )
            )

        if source_urls:
            source_scan_results, source_tasks = await self._prepare_source_url_scan_tasks(
                payload,
                source_urls,
                analyze_gtin,
                predict_categories if callable(predict_categories) else None,
            )
            results.extend(source_scan_results)
            remaining_source_limit = max(payload.limit - len(results), 0)
            total_count = len(results) + min(len(source_tasks), remaining_source_limit)
            self._publish_gtin_scan_job_progress(
                job_id,
                marketplace=resolved_marketplace,
                seller_id=payload.seller_id,
                results=results,
                total_count=total_count,
            )
            results.extend(
                await self._run_gtin_scan_tasks(
                    source_tasks,
                    remaining_source_limit,
                    job_id=job_id,
                    marketplace=resolved_marketplace,
                    seller_id=payload.seller_id,
                    existing_results=results,
                    total_count=total_count,
                )
            )

        remaining_limit = max(payload.limit - len(results), 0)
        if not listing_ids and not source_urls and not captured_source_items:
            try:
                listing_ids = await asyncio.wait_for(
                    adapter.list_seller_listing_ids(
                        seller_id=payload.seller_id,
                        limit=remaining_limit or payload.limit,
                    ),
                    timeout=self._gtin_scan_timeout_seconds(),
                )
            except asyncio.TimeoutError as exc:
                raise HTTPException(
                    status_code=504,
                    detail=(
                        "The seller listing scan took too long while loading listing ids. "
                        "Try a smaller limit or scan explicit listing ids/source URLs."
                    ),
                ) from exc
            except NotImplementedError as exc:
                raise HTTPException(status_code=501, detail=str(exc)) from exc

        listing_tasks = [
            self._scan_listing_id_gtin(adapter, listing_id, payload, analyze_gtin)
            for listing_id in listing_ids[: remaining_limit]
        ]
        total_count = len(results) + len(listing_tasks[: remaining_limit])
        self._publish_gtin_scan_job_progress(
            job_id,
            marketplace=resolved_marketplace,
            seller_id=payload.seller_id,
            results=results,
            total_count=total_count,
        )
        results.extend(
            await self._run_gtin_scan_tasks(
                listing_tasks,
                remaining_limit,
                job_id=job_id,
                marketplace=resolved_marketplace,
                seller_id=payload.seller_id,
                existing_results=results,
                total_count=total_count,
            )
        )

        return MarketplaceGtinScanResponse(
            marketplace=resolved_marketplace,
            seller_id=payload.seller_id,
            scanned_count=len(results),
            results=results,
        )

    def start_gtin_scan_job(
        self,
        payload: MarketplaceGtinScanRequest,
    ) -> MarketplaceGtinScanJobResponse:
        now = self._utc_now()
        job_id = uuid4().hex
        payload_data = payload.model_dump(mode="json")
        with self._gtin_scan_jobs_lock:
            self._gtin_scan_jobs[job_id] = {
                "job_id": job_id,
                "status": "queued",
                "created_at": now,
                "updated_at": now,
                "payload": payload_data,
                "result": None,
                "error": None,
            }
            if len(self._gtin_scan_jobs) > 100:
                stale_job_ids = sorted(
                    self._gtin_scan_jobs,
                    key=lambda key: self._gtin_scan_jobs[key]["updated_at"],
                )[:-100]
                for stale_job_id in stale_job_ids:
                    self._gtin_scan_jobs.pop(stale_job_id, None)

        thread = Thread(
            target=self._run_gtin_scan_job_thread,
            args=(job_id, payload_data),
            daemon=True,
        )
        thread.start()
        return self.get_gtin_scan_job(job_id)

    def get_gtin_scan_job(
        self,
        job_id: str,
        *,
        include_result: bool = False,
    ) -> MarketplaceGtinScanJobResponse:
        with self._gtin_scan_jobs_lock:
            job = self._gtin_scan_jobs.get(job_id)
            if not job:
                raise HTTPException(status_code=404, detail=f"GTIN scan job '{job_id}' was not found.")
            result = job.get("result")
            result_model = MarketplaceGtinScanResponse.model_validate(result) if isinstance(result, dict) else None
            result_preview, preview_results_omitted = self._build_gtin_scan_result_preview(result_model)
            return MarketplaceGtinScanJobResponse(
                job_id=job["job_id"],
                status=job["status"],
                created_at=job["created_at"],
                updated_at=job["updated_at"],
                completed_count=int(job.get("completed_count") or 0),
                total_count=int(job.get("total_count") or 0),
                result=result_model if include_result else None,
                result_preview=result_preview,
                preview_results_omitted=preview_results_omitted,
                error=job.get("error"),
            )

    def _run_gtin_scan_job_thread(
        self,
        job_id: str,
        payload_data: dict[str, Any],
    ) -> None:
        self._update_gtin_scan_job(job_id, status="running", error=None)
        try:
            payload = MarketplaceGtinScanRequest.model_validate(payload_data)
            result = asyncio.run(self.scan_seller_gtin(payload, job_id=job_id))
            self._update_gtin_scan_job(
                job_id,
                status="completed",
                result=result.model_dump(mode="json"),
                error=None,
                completed_count=len(result.results),
                total_count=len(result.results),
            )
        except HTTPException as exc:
            self._update_gtin_scan_job(
                job_id,
                status="failed",
                error=exc.detail,
            )
        except Exception as exc:
            self._update_gtin_scan_job(
                job_id,
                status="failed",
                error=str(exc),
            )

    def _update_gtin_scan_job(
        self,
        job_id: str,
        *,
        status: str | None = None,
        result: dict[str, Any] | None = None,
        error: Any | None = None,
        completed_count: int | None = None,
        total_count: int | None = None,
    ) -> None:
        with self._gtin_scan_jobs_lock:
            job = self._gtin_scan_jobs.get(job_id)
            if not job:
                return
            if status is not None:
                job["status"] = status
            if result is not None:
                job["result"] = result
            if error is not None or status == "failed":
                job["error"] = error
            if completed_count is not None:
                job["completed_count"] = completed_count
            if total_count is not None:
                job["total_count"] = total_count
            job["updated_at"] = self._utc_now()

    def _build_gtin_scan_result_preview(
        self,
        result: MarketplaceGtinScanResponse | None,
        limit: int = 20,
    ) -> tuple[MarketplaceGtinScanResponse | None, int]:
        if result is None:
            return None, 0
        results = list(result.results)
        omitted = max(len(results) - limit, 0)
        preview = result.model_copy(update={"results": results[:limit]})
        return preview, omitted

    def _publish_gtin_scan_job_progress(
        self,
        job_id: str | None,
        *,
        marketplace: str | None,
        seller_id: str | None,
        results: list[MarketplaceGtinScanItem],
        total_count: int,
    ) -> None:
        if not job_id:
            return
        preview_result = MarketplaceGtinScanResponse(
            marketplace=marketplace or "mercadolivre",
            seller_id=seller_id,
            scanned_count=len(results),
            results=results,
        )
        self._update_gtin_scan_job(
            job_id,
            result=preview_result.model_dump(mode="json"),
            completed_count=len(results),
            total_count=max(total_count, len(results)),
        )

    async def _run_gtin_scan_tasks(
        self,
        tasks: list,
        limit: int,
        *,
        job_id: str | None = None,
        marketplace: str | None = None,
        seller_id: str | None = None,
        existing_results: list[MarketplaceGtinScanItem] | None = None,
        total_count: int | None = None,
    ) -> list[MarketplaceGtinScanItem]:
        if not tasks or limit <= 0:
            return []

        concurrency = min(max(limit, 1), 4)
        semaphore = asyncio.Semaphore(concurrency)
        completed_results: list[MarketplaceGtinScanItem] = []

        async def guarded(task_factory):
            async with semaphore:
                return await task_factory

        running_tasks = [asyncio.create_task(guarded(task)) for task in tasks[:limit]]
        for finished_task in asyncio.as_completed(running_tasks):
            completed_results.append(await finished_task)
            self._publish_gtin_scan_job_progress(
                job_id,
                marketplace=marketplace,
                seller_id=seller_id,
                results=[*(existing_results or []), *completed_results],
                total_count=total_count or len(completed_results),
            )
        return completed_results

    async def _prepare_source_url_scan_tasks(
        self,
        payload: MarketplaceGtinScanRequest,
        source_urls: list[str],
        analyze_gtin,
        predict_categories=None,
    ) -> tuple[list[MarketplaceGtinScanItem], list]:
        immediate_results: list[MarketplaceGtinScanItem] = []
        tasks = []

        for raw_source_url in source_urls:
            remaining_limit = max(payload.limit - len(immediate_results) - len(tasks), 0)
            if remaining_limit <= 0:
                break

            try:
                discovered = await asyncio.wait_for(
                    self.source_import_service.discover_source_urls_for_scan(
                        raw_source_url,
                        limit=remaining_limit,
                    ),
                    timeout=self._gtin_scan_timeout_seconds(),
                )
            except asyncio.TimeoutError:
                immediate_results.append(
                    MarketplaceGtinScanItem(
                        source_url=raw_source_url,
                        title=raw_source_url,
                        category_id=payload.category_id,
                        status="review_needed",
                        summary="The source page took too long while extracting product links.",
                        recommended_action="Try the source URL by itself or paste fewer collection pages at once.",
                        hints=[
                            "The scanner stopped waiting for this page before product links could be extracted.",
                        ],
                    )
                )
                continue
            except HTTPException as exc:
                hints = self._exception_detail_hints(exc.detail)
                immediate_results.append(
                    MarketplaceGtinScanItem(
                        source_url=raw_source_url,
                        title=raw_source_url,
                        category_id=payload.category_id,
                        status="review_needed",
                        summary=self._exception_detail_summary(
                            exc.detail,
                            "Could not open this source URL for GTIN scanning.",
                        ),
                        recommended_action=(
                            hints[0]
                            if hints
                            else "Check whether the URL is public and try again."
                        ),
                        hints=hints,
                    )
                )
                continue

            product_links = [
                link
                for link in discovered.get("product_links") or []
                if isinstance(link, dict) and str(link.get("url") or "").strip()
            ]
            product_urls = [
                str(product_url).strip()
                for product_url in discovered.get("product_urls") or []
                if str(product_url).strip()
            ]
            resolved_source_url = str(discovered.get("source_url") or raw_source_url).strip() or raw_source_url
            extracted = discovered.get("extracted") if isinstance(discovered.get("extracted"), dict) else {}
            page_title = str(extracted.get("title") or "").strip() or resolved_source_url
            is_product_page = bool(discovered.get("is_product_page"))

            if not product_urls and not is_product_page:
                immediate_results.append(
                    MarketplaceGtinScanItem(
                        source_url=resolved_source_url,
                        title=page_title,
                        category_id=payload.category_id,
                        status="review_needed",
                        summary="This source URL looks like a page with multiple products, but individual product links could not be extracted automatically.",
                        recommended_action="Paste direct product URLs or use a simpler collection page with visible product links.",
                        hints=[
                            "GTIN decisions must be made item by item, so collection pages need extractable product links first.",
                        ],
                    )
                )
                continue

            scan_links = product_links or [{"url": product_url, "title": ""} for product_url in product_urls] or [
                {"url": resolved_source_url, "title": page_title}
            ]
            for link in scan_links[:remaining_limit]:
                product_url = str(link.get("url") or "").strip()
                product_title = str(link.get("title") or "").strip()
                tasks.append(
                    self._scan_source_url_gtin(
                        payload,
                        product_url,
                        analyze_gtin,
                        predict_categories=predict_categories,
                        source_context_url=resolved_source_url if product_url != resolved_source_url else None,
                        source_page_title=product_title or (page_title if product_url == resolved_source_url else None),
                    )
                )

        return immediate_results, tasks

    def _prepare_captured_source_item_tasks(
        self,
        payload: MarketplaceGtinScanRequest,
        captured_source_items: list[MarketplaceCapturedSourceItem],
        analyze_gtin,
        predict_categories=None,
    ) -> tuple[list[MarketplaceGtinScanItem], list]:
        immediate_results: list[MarketplaceGtinScanItem] = []
        tasks = []

        for captured_item in captured_source_items[: payload.limit]:
            source_url = str(captured_item.source_url or "").strip()
            if not source_url:
                continue
            tasks.append(
                self._scan_source_url_gtin(
                    payload,
                    source_url,
                    analyze_gtin,
                    predict_categories=predict_categories,
                    source_context_url=str(captured_item.source_page_url or "").strip() or None,
                    source_page_title=(
                        str(captured_item.title or "").strip()
                        or str(captured_item.source_page_title or "").strip()
                        or None
                    ),
                )
            )

        return immediate_results, tasks

    def _gtin_scan_timeout_seconds(self) -> float:
        return max(6.0, min(self.settings.request_timeout_seconds, 10.0))

    @staticmethod
    def _exception_detail_hints(detail: Any) -> list[str]:
        if isinstance(detail, dict):
            hints: list[str] = []
            for key in ("summary", "message"):
                value = str(detail.get(key) or "").strip()
                if value:
                    hints.append(value)
            for hint in detail.get("hints") or []:
                text = str(hint or "").strip()
                if text:
                    hints.append(text)
            for issue in detail.get("issues") or []:
                if not isinstance(issue, dict):
                    continue
                message = str(issue.get("message") or "").strip()
                if message:
                    hints.append(message)
            deduped: list[str] = []
            seen = set()
            for hint in hints:
                marker = hint.casefold()
                if marker in seen:
                    continue
                deduped.append(hint)
                seen.add(marker)
            return deduped
        text = str(detail or "").strip()
        return [text] if text else []

    @staticmethod
    def _exception_detail_summary(detail: Any, fallback: str) -> str:
        if isinstance(detail, dict):
            summary = str(detail.get("summary") or "").strip()
            if summary:
                return summary
            message = str(detail.get("message") or "").strip()
            if message:
                return message
        text = str(detail or "").strip()
        return text or fallback

    async def _scan_listing_id_gtin(
        self,
        adapter,
        listing_id: str,
        payload: MarketplaceGtinScanRequest,
        analyze_gtin,
    ) -> MarketplaceGtinScanItem:
        lightweight_getter = getattr(adapter, "get_listing_for_scan", None)
        get_listing = lightweight_getter if callable(lightweight_getter) else adapter.get_listing

        try:
            item = await asyncio.wait_for(
                get_listing(listing_id),
                timeout=self._gtin_scan_timeout_seconds(),
            )
            analysis = await asyncio.wait_for(
                analyze_gtin(item),
                timeout=self._gtin_scan_timeout_seconds(),
            )
            return MarketplaceGtinScanItem(**analysis)
        except asyncio.TimeoutError:
            return MarketplaceGtinScanItem(
                listing_id=listing_id,
                title=f"Listing {listing_id}",
                category_id=payload.category_id,
                status="review_needed",
                summary="The GTIN scan took too long for this listing.",
                recommended_action="Try a smaller scan batch or open this listing manually before publishing changes.",
                hints=[
                    "The server stopped waiting for this item so the scan would not freeze the whole request.",
                ],
            )
        except HTTPException as exc:
            return MarketplaceGtinScanItem(
                listing_id=listing_id,
                title=f"Listing {listing_id}",
                category_id=payload.category_id,
                status="review_needed",
                summary="Could not scan this Mercado Livre listing.",
                recommended_action="Open the listing manually and validate the payload before publishing changes.",
                hints=self._exception_detail_hints(exc.detail),
            )
        except Exception as exc:
            return MarketplaceGtinScanItem(
                listing_id=listing_id,
                title=f"Listing {listing_id}",
                category_id=payload.category_id,
                status="review_needed",
                summary="The GTIN scan hit an unexpected error for this listing.",
                recommended_action="Retry this listing by itself or open it manually before publishing changes.",
                hints=[str(exc)],
            )

    async def _scan_source_url_gtin(
        self,
        payload: MarketplaceGtinScanRequest,
        source_url: str,
        analyze_gtin,
        predict_categories=None,
        source_context_url: str | None = None,
        source_page_title: str | None = None,
    ) -> MarketplaceGtinScanItem:
        predicted_category_hints: list[str] = []
        predicted_category_name: str | None = None
        category_prediction_source = "provided" if str(payload.category_id or "").strip() else None
        category_candidates: list[str] = []
        fast_scan_category_id = str(payload.category_id or "").strip()
        fast_scan_title = str(source_page_title or source_url).strip() or source_url

        if not fast_scan_category_id and callable(predict_categories) and source_page_title:
            try:
                predictions = await asyncio.wait_for(
                    predict_categories(source_page_title, limit=3),
                    timeout=self._gtin_scan_timeout_seconds(),
                )
            except Exception:
                predictions = []

            if predictions:
                top_prediction = predictions[0]
                fast_scan_category_id = str(top_prediction.get("category_id") or "").strip()
                top_prediction_name = str(top_prediction.get("category_name") or fast_scan_category_id).strip()
                predicted_category_name = top_prediction_name or None
                category_prediction_source = "predicted_from_title" if fast_scan_category_id else None
                if fast_scan_category_id:
                    predicted_category_hints.append(
                        f"Predicted Mercado Livre category from title: {top_prediction_name} ({fast_scan_category_id})."
                    )
                alternative_predictions = [
                    self._format_category_candidate_label(candidate)
                    for candidate in predictions[1:3]
                    if isinstance(candidate, dict)
                    and self._format_category_candidate_label(candidate)
                ]
                category_candidates = [
                    self._format_category_candidate_label(candidate)
                    for candidate in predictions
                    if isinstance(candidate, dict)
                    and self._format_category_candidate_label(candidate)
                ]
                if alternative_predictions:
                    predicted_category_hints.append(
                        f"Other category candidates from the predictor: {', '.join(alternative_predictions)}."
                    )

        if fast_scan_category_id:
            try:
                analysis = await asyncio.wait_for(
                    analyze_gtin(
                        {
                            "category_id": fast_scan_category_id,
                            "title": fast_scan_title,
                        }
                    ),
                    timeout=self._gtin_scan_timeout_seconds(),
                )
            except asyncio.TimeoutError:
                item = MarketplaceGtinScanItem(
                    source_url=source_url,
                    title=fast_scan_title,
                    category_id=fast_scan_category_id,
                    status="review_needed",
                    summary="GTIN classification for this external product took too long.",
                    recommended_action="Try again with a smaller batch or validate this product manually before publishing.",
                    hints=[
                        "The scan skipped this item so a slow category-level check would not freeze the whole request.",
                    ],
                )
                item = self._attach_category_scan_metadata(
                    item,
                    category_id=fast_scan_category_id,
                    category_name=predicted_category_name,
                    prediction_source=category_prediction_source,
                    category_candidates=category_candidates,
                )
                return self._attach_source_scan_context(item, source_context_url)
            except HTTPException as exc:
                item = MarketplaceGtinScanItem(
                    source_url=source_url,
                    title=fast_scan_title,
                    category_id=fast_scan_category_id,
                    status="review_needed",
                    summary="Could not classify GTIN risk for this external product.",
                    recommended_action="Open the draft manually and validate it before publishing.",
                    hints=self._exception_detail_hints(exc.detail),
                )
                item = self._attach_category_scan_metadata(
                    item,
                    category_id=fast_scan_category_id,
                    category_name=predicted_category_name,
                    prediction_source=category_prediction_source,
                    category_candidates=category_candidates,
                )
                return self._attach_source_scan_context(item, source_context_url)
            except Exception as exc:
                item = MarketplaceGtinScanItem(
                    source_url=source_url,
                    title=fast_scan_title,
                    category_id=fast_scan_category_id,
                    status="review_needed",
                    summary="The GTIN scan hit an unexpected error for this external product.",
                    recommended_action="Retry this URL by itself or validate it manually before publishing.",
                    hints=[str(exc)],
                )
                item = self._attach_category_scan_metadata(
                    item,
                    category_id=fast_scan_category_id,
                    category_name=predicted_category_name,
                    prediction_source=category_prediction_source,
                    category_candidates=category_candidates,
                )
                return self._attach_source_scan_context(item, source_context_url)

            if isinstance(analysis, dict) and analysis:
                item = MarketplaceGtinScanItem(
                    source_url=source_url,
                    **analysis,
                )
                hints = list(item.hints)
                hints.extend(predicted_category_hints)
                hints.append(
                    "This is a fast category-level estimate for an external product URL. Validate before publishing to confirm the final GTIN requirement."
                )
                item = item.model_copy(update={"hints": hints})
                item = self._attach_category_scan_metadata(
                    item,
                    category_id=fast_scan_category_id,
                    category_name=predicted_category_name,
                    prediction_source=category_prediction_source,
                    category_candidates=category_candidates,
                )
                return self._attach_source_scan_context(item, source_context_url)

        try:
            prepared = await asyncio.wait_for(
                self.source_import_service.prepare_source_item(
                    MarketplaceSourceImportRequest(
                        marketplace="mercadolivre",
                        source_url=source_url,
                        item={"category_id": payload.category_id} if payload.category_id else {},
                    )
                ),
                timeout=self._gtin_scan_timeout_seconds(),
            )
        except asyncio.TimeoutError:
            item = MarketplaceGtinScanItem(
                source_url=source_url,
                title=source_page_title or source_url,
                category_id=payload.category_id,
                status="review_needed",
                summary="The source product import took too long.",
                recommended_action="Try this URL by itself or keep the target category selected before scanning again.",
                hints=[
                    "External marketplace pages sometimes respond slowly or add anti-bot delays.",
                ],
            )
            item = self._attach_category_scan_metadata(
                item,
                category_id=fast_scan_category_id or str(payload.category_id or "").strip() or None,
                category_name=predicted_category_name,
                prediction_source=category_prediction_source,
                category_candidates=category_candidates,
            )
            return self._attach_source_scan_context(item, source_context_url)
        except HTTPException as exc:
            item = MarketplaceGtinScanItem(
                source_url=source_url,
                title=source_page_title or source_url,
                category_id=payload.category_id,
                status="review_needed",
                summary="Could not import this source product URL.",
                recommended_action="Check whether the URL is public and opens without login.",
                hints=self._exception_detail_hints(exc.detail),
            )
            item = self._attach_category_scan_metadata(
                item,
                category_id=fast_scan_category_id or str(payload.category_id or "").strip() or None,
                category_name=predicted_category_name,
                prediction_source=category_prediction_source,
                category_candidates=category_candidates,
            )
            return self._attach_source_scan_context(item, source_context_url)

        merged_item = prepared.get("item")
        extracted = prepared.get("extracted") if isinstance(prepared.get("extracted"), dict) else {}
        resolved_source_url = str(prepared.get("source_url") or source_url).strip()

        if not isinstance(merged_item, dict):
            item = MarketplaceGtinScanItem(
                source_url=resolved_source_url,
                title=source_page_title or resolved_source_url,
                category_id=payload.category_id,
                status="review_needed",
                summary="The source import did not produce a usable draft item.",
                recommended_action="Try the product URL again or fill the target category before scanning.",
                hints=["The source page was fetched, but the imported item payload was empty."],
            )
            item = self._attach_category_scan_metadata(
                item,
                category_id=fast_scan_category_id or str(payload.category_id or "").strip() or None,
                category_name=predicted_category_name,
                prediction_source=category_prediction_source,
                category_candidates=category_candidates,
            )
            return self._attach_source_scan_context(item, source_context_url)

        try:
            analysis = await asyncio.wait_for(
                analyze_gtin(merged_item),
                timeout=self._gtin_scan_timeout_seconds(),
            )
        except asyncio.TimeoutError:
            item = MarketplaceGtinScanItem(
                source_url=resolved_source_url,
                title=str(extracted.get("title") or source_page_title or resolved_source_url).strip() or resolved_source_url,
                category_id=str(merged_item.get("category_id") or payload.category_id or "").strip() or None,
                status="review_needed",
                summary="GTIN classification for this external product took too long.",
                recommended_action="Try again with a smaller batch or draft this product directly before publishing.",
                hints=[
                    "The scan skipped this item so a slow source page would not freeze the whole request.",
                ],
            )
            item = self._attach_category_scan_metadata(
                item,
                category_id=str(merged_item.get("category_id") or payload.category_id or "").strip() or None,
                category_name=predicted_category_name,
                prediction_source=(
                    category_prediction_source
                    if category_prediction_source
                    else ("imported_from_source" if str(merged_item.get("category_id") or "").strip() else None)
                ),
                category_candidates=category_candidates,
            )
            return self._attach_source_scan_context(item, source_context_url)
        except HTTPException as exc:
            item = MarketplaceGtinScanItem(
                source_url=resolved_source_url,
                title=str(extracted.get("title") or source_page_title or resolved_source_url).strip() or resolved_source_url,
                category_id=str(merged_item.get("category_id") or payload.category_id or "").strip() or None,
                status="review_needed",
                summary="Could not classify GTIN risk for this imported product.",
                recommended_action="Open the draft manually and validate it before publishing.",
                hints=self._exception_detail_hints(exc.detail),
            )
            item = self._attach_category_scan_metadata(
                item,
                category_id=str(merged_item.get("category_id") or payload.category_id or "").strip() or None,
                category_name=predicted_category_name,
                prediction_source=(
                    category_prediction_source
                    if category_prediction_source
                    else ("imported_from_source" if str(merged_item.get("category_id") or "").strip() else None)
                ),
                category_candidates=category_candidates,
            )
            return self._attach_source_scan_context(item, source_context_url)
        except Exception as exc:
            item = MarketplaceGtinScanItem(
                source_url=resolved_source_url,
                title=str(extracted.get("title") or source_page_title or resolved_source_url).strip() or resolved_source_url,
                category_id=str(merged_item.get("category_id") or payload.category_id or "").strip() or None,
                status="review_needed",
                summary="The GTIN scan hit an unexpected error for this imported product.",
                recommended_action="Retry this URL by itself or draft it manually before publishing.",
                hints=[str(exc)],
            )
            item = self._attach_category_scan_metadata(
                item,
                category_id=str(merged_item.get("category_id") or payload.category_id or "").strip() or None,
                category_name=predicted_category_name,
                prediction_source=(
                    category_prediction_source
                    if category_prediction_source
                    else ("imported_from_source" if str(merged_item.get("category_id") or "").strip() else None)
                ),
                category_candidates=category_candidates,
            )
            return self._attach_source_scan_context(item, source_context_url)

        if isinstance(analysis, dict) and analysis:
            item = MarketplaceGtinScanItem(
                source_url=resolved_source_url,
                **analysis,
            )
            imported_category_id = str(merged_item.get("category_id") or "").strip() or None
            item = self._attach_category_scan_metadata(
                item,
                category_id=imported_category_id or item.category_id,
                category_name=predicted_category_name,
                prediction_source=(
                    category_prediction_source
                    if category_prediction_source
                    else ("imported_from_source" if imported_category_id else None)
                ),
                category_candidates=category_candidates,
            )
            return self._attach_source_scan_context(item, source_context_url)

        title = str(extracted.get("title") or source_page_title or "").strip() or resolved_source_url
        category_id = str(merged_item.get("category_id") or payload.category_id or "").strip() or None
        if not category_id:
            item = MarketplaceGtinScanItem(
                source_url=resolved_source_url,
                title=title,
                category_id=None,
                status="review_needed",
                summary="The scanner could not determine a reliable Mercado Livre category for this external product.",
                recommended_action="Set the target Mercado Livre category manually or scan this product URL by itself.",
                hints=[
                    "GTIN rules depend on the final Mercado Livre category, not only on the source marketplace page.",
                    "Automatic category prediction needs a product-specific title or enough structured source data.",
                ],
            )
            item = self._attach_category_scan_metadata(
                item,
                category_id=fast_scan_category_id,
                category_name=predicted_category_name,
                prediction_source=category_prediction_source,
                category_candidates=category_candidates,
            )
            return self._attach_source_scan_context(item, source_context_url)

        item = MarketplaceGtinScanItem(
            source_url=resolved_source_url,
            title=title,
            category_id=category_id,
            status="review_needed",
            summary="The source product was imported, but GTIN risk could not be classified automatically.",
            recommended_action="Draft the product with the target category and run Mercado Livre validation before publish.",
            hints=[
                "Some source pages do not expose enough structured data to predict GTIN requirements with confidence.",
            ],
        )
        item = self._attach_category_scan_metadata(
            item,
            category_id=category_id,
            category_name=predicted_category_name,
            prediction_source=(
                category_prediction_source
                if category_prediction_source
                else ("imported_from_source" if category_id else None)
            ),
            category_candidates=category_candidates,
        )
        return self._attach_source_scan_context(item, source_context_url)

    @staticmethod
    def _format_category_candidate_label(candidate: dict[str, Any]) -> str:
        category_id = str(candidate.get("category_id") or "").strip()
        category_name = str(candidate.get("category_name") or "").strip()
        if category_name and category_id:
            return f"{category_name} ({category_id})"
        return category_name or category_id

    def _attach_category_scan_metadata(
        self,
        item: MarketplaceGtinScanItem,
        *,
        category_id: str | None,
        category_name: str | None,
        prediction_source: str | None,
        category_candidates: list[str] | None,
    ) -> MarketplaceGtinScanItem:
        updates: dict[str, Any] = {}
        normalized_category_id = str(category_id or "").strip() or None
        normalized_category_name = str(category_name or "").strip() or None
        normalized_prediction_source = str(prediction_source or "").strip() or None
        normalized_candidates = [
            str(candidate).strip()
            for candidate in (category_candidates or [])
            if str(candidate).strip()
        ]

        if normalized_category_id and item.category_id != normalized_category_id:
            updates["category_id"] = normalized_category_id
        if normalized_category_name and item.category_name != normalized_category_name:
            updates["category_name"] = normalized_category_name
        if normalized_prediction_source and item.category_prediction_source != normalized_prediction_source:
            updates["category_prediction_source"] = normalized_prediction_source
        if normalized_candidates and item.category_candidates != normalized_candidates:
            updates["category_candidates"] = normalized_candidates

        return item.model_copy(update=updates) if updates else item

    def _attach_source_scan_context(
        self,
        item: MarketplaceGtinScanItem,
        source_context_url: str | None,
    ) -> MarketplaceGtinScanItem:
        context_url = str(source_context_url or "").strip()
        if not context_url or context_url == item.source_url:
            return item
        hints = list(item.hints)
        hints.append(f"This product was discovered from the source page: {context_url}")
        return item.model_copy(update={"hints": hints})
