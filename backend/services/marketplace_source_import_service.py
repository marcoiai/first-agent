from __future__ import annotations

import asyncio
from copy import deepcopy
from html import unescape
import json
import logging
import re
from statistics import mean, median
from time import monotonic
from typing import Any
from urllib.parse import parse_qs, quote_plus, unquote, urljoin, urlparse

import httpx
from fastapi import HTTPException

from config import get_settings
from schemas import (
    MarketplaceListingDraftRequest,
    MarketplaceSourceImportRequest,
    MarketplaceSourceImportResponse,
)
from services.marketplace_listing_draft_service import MarketplaceListingDraftService


logger = logging.getLogger(__name__)


class MarketplaceSourceImportService:
    _scan_fetch_max_bytes = 800_000
    _import_fetch_max_bytes = 2_000_000
    _scan_fetch_time_limit_seconds = 4.0
    _import_fetch_time_limit_seconds = 8.0
    _price_research_discovery_timeout_seconds = 8.0
    _price_research_sample_timeout_seconds = 10.0

    def __init__(self) -> None:
        self.settings = get_settings()
        self.draft_service = MarketplaceListingDraftService()

    async def import_source(
        self,
        payload: MarketplaceSourceImportRequest,
    ) -> MarketplaceSourceImportResponse:
        prepared = await self.prepare_source_item(payload)
        extracted = prepared["extracted"]
        merged_item = prepared["item"]
        description_plain_text = prepared["description_plain_text"]
        notes = prepared["notes"]

        draft_request = MarketplaceListingDraftRequest(
            marketplace=payload.marketplace,
            item=merged_item,
            description_plain_text=description_plain_text,
            notes=notes,
        )
        if prepared.get("used_source_fallback"):
            draft = await self.draft_service.draft_listing_heuristic_only(
                draft_request,
                reason=(
                    "The source marketplace blocked server-side fetch, so the admin returned a faster local draft "
                    "instead of waiting for the full agent refinement step."
                ),
            )
        else:
            draft = await self.draft_service.draft_listing(draft_request)

        return MarketplaceSourceImportResponse(
            marketplace=payload.marketplace,
            source_url=prepared["source_url"],
            extracted=extracted,
            draft=draft,
        )

    async def prepare_source_item(
        self,
        payload: MarketplaceSourceImportRequest,
    ) -> dict[str, Any]:
        browser_capture_detail = self._browser_capture_only_detail(payload.source_url)
        if browser_capture_detail:
            raise HTTPException(status_code=422, detail=browser_capture_detail)
        normalized_input_url = self._canonicalize_source_url(payload.source_url)
        canonical_input_url = self._canonical_product_url(normalized_input_url)
        fetch_url = canonical_input_url or normalized_input_url
        guessed_title = (
            self._resolve_direct_product_fallback_title(
                normalized_input_url=normalized_input_url,
                canonical_product_url=canonical_input_url,
                payload=payload,
            )
            if canonical_input_url
            else ""
        )

        try:
            html_text, final_url = await self._fetch_source_page(fetch_url, purpose="import")
            extracted = self._extract_page_data(html_text, final_url)
        except HTTPException as exc:
            if self._can_fallback_to_direct_product_import(
                exc,
                canonical_product_url=canonical_input_url,
                guessed_title=guessed_title,
            ):
                extracted = {
                    "source_url": canonical_input_url,
                    "title": guessed_title,
                    "description": "",
                    "images": [],
                    "brand": "",
                    "model": "",
                    "price": None,
                    "currency_id": "",
                    "has_product_jsonld": False,
                }
                merged_item, description_plain_text, notes = self._build_imported_draft_input(
                    payload,
                    extracted,
                )
                notes = "\n".join(
                    part
                    for part in (
                        notes,
                        (
                            "The source marketplace blocked server-side page fetch, so this draft was seeded "
                            "from the direct product URL pattern only. Review title, price, pictures, and "
                            "attributes manually before validating."
                        ),
                    )
                    if part
                ) or None
                return {
                    "source_url": normalized_input_url,
                    "extracted": extracted,
                    "item": merged_item,
                    "description_plain_text": description_plain_text,
                    "notes": notes,
                    "used_source_fallback": True,
                }
            raise

        if guessed_title and not str(extracted.get("title") or "").strip():
            extracted["title"] = guessed_title
        merged_item, description_plain_text, notes = self._build_imported_draft_input(
            payload,
            extracted,
        )
        return {
            "source_url": normalized_input_url,
            "extracted": extracted,
            "item": merged_item,
            "description_plain_text": description_plain_text,
            "notes": notes,
            "used_source_fallback": False,
        }

    def _can_fallback_to_direct_product_import(
        self,
        exc: HTTPException,
        *,
        canonical_product_url: str | None,
        guessed_title: str,
    ) -> bool:
        if not canonical_product_url:
            return False

        detail = exc.detail if isinstance(exc.detail, dict) else {}
        issues = detail.get("issues") if isinstance(detail, dict) else None
        issue_codes = {
            str(issue.get("code") or "").strip()
            for issue in issues or []
            if isinstance(issue, dict)
        }
        return bool(
            issue_codes.intersection(
                {
                    "source_page_blocked_or_redirected",
                    "source_page_time_limit_exceeded",
                    "source_page_timeout",
                }
            )
        )

    def _resolve_direct_product_fallback_title(
        self,
        *,
        normalized_input_url: str,
        canonical_product_url: str | None,
        payload: MarketplaceSourceImportRequest,
    ) -> str:
        guessed_title = self._guess_product_title_from_url(normalized_input_url)
        if guessed_title:
            return guessed_title

        existing_title = self._clean_source_title(
            str((payload.item or {}).get("title") or "").strip(),
            normalized_input_url,
        )
        if existing_title:
            return existing_title

        product_url = str(canonical_product_url or normalized_input_url or "").strip()
        parsed = urlparse(product_url)
        host = parsed.netloc.lower()
        path = parsed.path or "/"

        if "shopee." in host:
            match = re.search(r"/product/\d+/(\d+)", path, flags=re.IGNORECASE)
            if match:
                return f"Produto Shopee {match.group(1)}"

        if "aliexpress." in host:
            match = re.search(r"/item/(\d+)\.html", path, flags=re.IGNORECASE)
            if match:
                return f"Produto AliExpress {match.group(1)}"

        if any(token in host for token in ("mercadolivre.", "mercadolibre.", "mercadolib.")):
            match = re.search(r"/(ML[A-Z]*\d+)", path, flags=re.IGNORECASE)
            if match:
                return f"Produto {match.group(1).upper()}"

        return ""

    async def discover_source_urls_for_scan(
        self,
        source_url: str,
        limit: int = 20,
    ) -> dict[str, Any]:
        browser_capture_detail = self._browser_capture_only_detail(source_url)
        if browser_capture_detail:
            raise HTTPException(status_code=422, detail=browser_capture_detail)

        normalized_input_url = self._canonicalize_source_url(source_url)
        canonical_input_url = self._canonical_product_url(normalized_input_url)
        if canonical_input_url:
            guessed_title = self._guess_product_title_from_url(normalized_input_url)
            if guessed_title:
                return self._direct_product_scan_result(
                    source_url=normalized_input_url,
                    canonical_product_url=canonical_input_url,
                    title=guessed_title,
                )
            try:
                html_text, final_url = await self._fetch_source_page(canonical_input_url, purpose="scan")
            except HTTPException:
                return self._direct_product_scan_result(
                    source_url=normalized_input_url,
                    canonical_product_url=canonical_input_url,
                    title="",
                )
            extracted = self._extract_page_data(html_text, final_url)
            extracted_title = str(extracted.get("title") or "").strip()
            final_product_url = self._canonical_product_url(final_url) or canonical_input_url
            return self._direct_product_scan_result(
                source_url=final_url,
                canonical_product_url=final_product_url,
                title=extracted_title,
                extracted=extracted,
            )

        html_text, final_url, product_urls = await self._fetch_source_page_for_scan(source_url, limit=limit)
        extracted = self._extract_page_data(html_text, final_url)
        is_product_page = self._looks_like_product_page(final_url, extracted)
        product_links = (
            [{"url": final_url, "title": str(extracted.get("title") or "").strip()}]
            if is_product_page
            else (self._extract_product_links(html_text, final_url, limit) or [])
        )
        product_urls = [link["url"] for link in product_links if str(link.get("url") or "").strip()]
        if not product_urls:
            product_urls = [final_url] if is_product_page else (product_urls or self._extract_product_urls(html_text, final_url, limit))
        return {
            "source_url": final_url,
            "extracted": extracted,
            "is_product_page": is_product_page,
            "product_urls": product_urls[: max(limit, 1)],
            "product_links": product_links[: max(limit, 1)],
        }

    async def estimate_market_price_from_search(
        self,
        *,
        query: str,
        source_marketplace: str = "aliexpress",
        search_url: str | None = None,
        limit: int = 8,
        captured_source_items: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        normalized_query = " ".join(str(query or "").split()).strip()
        normalized_marketplace = self._normalize_price_research_marketplace(source_marketplace)
        if not normalized_query:
            raise HTTPException(status_code=400, detail="A product idea is required for source-marketplace price research.")

        captured_links = self._normalize_captured_product_links(captured_source_items, limit=max(limit, 1))
        logger.warning(
            "source_import.price_research.start marketplace=%s query=%s limit=%s has_search_url=%s captured_links=%s",
            normalized_marketplace,
            normalized_query[:120],
            limit,
            bool(str(search_url or "").strip()),
            len(captured_links),
        )
        resolved_search_url = search_url or self._build_search_url_for_marketplace(
            normalized_query,
            normalized_marketplace,
        )
        search_urls = [resolved_search_url]
        if not search_url:
            for fallback_url in self._build_search_fallback_urls(normalized_query, normalized_marketplace):
                if fallback_url not in search_urls:
                    search_urls.append(fallback_url)
        warnings: list[str] = []

        if captured_links:
            product_links = captured_links
            active_search_url = resolved_search_url
            logger.warning(
                "source_import.price_research.discover.captured marketplace=%s query=%s sampled_links=%s",
                normalized_marketplace,
                normalized_query[:120],
                len(product_links),
            )
            warnings.append(
                "Used browser-captured source product URLs for price research instead of a server-side marketplace search page."
            )
        else:
            product_links = []
            active_search_url = resolved_search_url
            last_discovery_warning = ""
            fallback_used = False
            for index, candidate_search_url in enumerate(search_urls):
                logger.warning(
                    "source_import.price_research.discover.start marketplace=%s query=%s search_url=%s",
                    normalized_marketplace,
                    normalized_query[:120],
                    candidate_search_url,
                )
                try:
                    discovered = await asyncio.wait_for(
                        self.discover_source_urls_for_scan(
                            candidate_search_url,
                            limit=max(limit, 1) * 2,
                        ),
                        timeout=self._price_research_discovery_timeout_seconds,
                    )
                except TimeoutError:
                    logger.warning(
                        "source_import.price_research.discover.timeout marketplace=%s query=%s timeout_seconds=%s search_url=%s",
                        normalized_marketplace,
                        normalized_query[:120],
                        self._price_research_discovery_timeout_seconds,
                        candidate_search_url,
                    )
                    last_discovery_warning = (
                        "The source marketplace search page took too long to respond for price research."
                    )
                    continue
                except HTTPException as exc:
                    detail = exc.detail if isinstance(exc.detail, dict) else {}
                    summary = str(detail.get("summary") or detail.get("message") or "").strip()
                    logger.warning(
                        "source_import.price_research.discover.failed marketplace=%s query=%s search_url=%s summary=%s",
                        normalized_marketplace,
                        normalized_query[:120],
                        candidate_search_url,
                        summary or "unknown",
                    )
                    last_discovery_warning = summary or "The source marketplace search page could not be used for price research."
                    continue

                logger.warning(
                    "source_import.price_research.discover.done marketplace=%s query=%s is_product_page=%s product_links=%s product_urls=%s",
                    normalized_marketplace,
                    normalized_query[:120],
                    bool(discovered.get("is_product_page")),
                    len(discovered.get("product_links") or []),
                    len(discovered.get("product_urls") or []),
                )

                product_links = [
                    link
                    for link in discovered.get("product_links") or []
                    if isinstance(link, dict) and str(link.get("url") or "").strip()
                ]
                if not product_links:
                    product_urls = [
                        str(product_url).strip()
                        for product_url in discovered.get("product_urls") or []
                        if str(product_url).strip()
                    ]
                    product_links = [{"url": product_url, "title": ""} for product_url in product_urls]
                if product_links:
                    active_search_url = candidate_search_url
                    fallback_used = index > 0
                    break

            if not product_links:
                return {
                    "marketplace": normalized_marketplace,
                    "query": normalized_query,
                    "source": "source_marketplace_search",
                    "search_url": active_search_url,
                    "currency_id": None,
                    "category_id": None,
                    "category_name": None,
                    "sample_count": 0,
                    "average_price": None,
                    "median_price": None,
                    "min_price": None,
                    "max_price": None,
                    "suggested_price": None,
                    "example_titles": [],
                    "sample_urls": [],
                    "warnings": [
                        (last_discovery_warning or "The source marketplace search page could not be used for price research.")
                        + " The draft continued without sampled price data.",
                    ],
                }
            if fallback_used:
                warnings.append(
                    "Used Google site search to discover AliExpress product links because the direct marketplace search page was slow or unavailable."
                )

        sampled_links = product_links[: max(limit, 1)]
        sampled_urls = [str(link.get("url") or "").strip() for link in sampled_links if str(link.get("url") or "").strip()]
        logger.warning(
            "source_import.price_research.discovered marketplace=%s query=%s discovered_links=%s sampled_links=%s",
            normalized_marketplace,
            normalized_query[:120],
            len(product_links),
            len(sampled_links),
        )
        if not sampled_urls:
            logger.warning(
                "source_import.price_research.empty marketplace=%s query=%s reason=no_sampled_urls",
                normalized_marketplace,
                normalized_query[:120],
            )
            return {
                "marketplace": normalized_marketplace,
                "query": normalized_query,
                "source": "source_marketplace_search",
                "search_url": active_search_url,
                "currency_id": None,
                "category_id": None,
                "category_name": None,
                "sample_count": 0,
                "average_price": None,
                "median_price": None,
                "min_price": None,
                "max_price": None,
                "suggested_price": None,
                "example_titles": [],
                "sample_urls": [],
                "warnings": [
                    "The source marketplace search did not expose product links that could be sampled for price research.",
                ],
            }

        logger.warning(
            "source_import.price_research.sample_fetch.start marketplace=%s query=%s sampled_links=%s",
            normalized_marketplace,
            normalized_query[:120],
            len(sampled_links),
        )
        try:
            extracted_samples = await asyncio.wait_for(
                asyncio.gather(
                    *(self._estimate_market_price_sample(link) for link in sampled_links),
                    return_exceptions=True,
                ),
                timeout=self._price_research_sample_timeout_seconds,
            )
        except TimeoutError:
            logger.warning(
                "source_import.price_research.sample_fetch.timeout marketplace=%s query=%s timeout_seconds=%s",
                normalized_marketplace,
                normalized_query[:120],
                self._price_research_sample_timeout_seconds,
            )
            extracted_samples = []
            warnings.append(
                "The source marketplace product pages took too long to load for price research, so the draft continued without sampled price data."
            )
        logger.warning(
            "source_import.price_research.sample_fetch.done marketplace=%s query=%s extracted_samples=%s",
            normalized_marketplace,
            normalized_query[:120],
            len(extracted_samples),
        )

        prices: list[float] = []
        titles: list[str] = []
        valid_sample_urls: list[str] = []
        currency_counts: dict[str, int] = {}
        for sample in extracted_samples:
            if isinstance(sample, Exception):
                if isinstance(sample, HTTPException):
                    detail = sample.detail if isinstance(sample.detail, dict) else {}
                    summary = str(detail.get("summary") or detail.get("message") or "").strip()
                    if summary:
                        warnings.append(summary)
                continue
            if not isinstance(sample, dict):
                continue
            price = sample.get("price")
            if not isinstance(price, (int, float)) or float(price) <= 0:
                continue
            prices.append(float(price))
            title = str(sample.get("title") or "").strip()
            if title and title not in titles and len(titles) < 5:
                titles.append(title)
            sample_url = str(sample.get("source_url") or "").strip()
            if sample_url and sample_url not in valid_sample_urls:
                valid_sample_urls.append(sample_url)
            currency_id = str(sample.get("currency_id") or "").strip().upper()
            if currency_id:
                currency_counts[currency_id] = currency_counts.get(currency_id, 0) + 1

        filtered_prices = self._trim_price_outliers(prices)
        if prices and len(filtered_prices) < len(prices):
            warnings.append("Extreme source-marketplace price outliers were ignored before calculating the suggested price.")
        if not filtered_prices:
            warnings.append("No reliable product prices were extracted from the sampled source listings.")

        currency_id = None
        if currency_counts:
            currency_id = max(currency_counts.items(), key=lambda entry: entry[1])[0]
            if len(currency_counts) > 1:
                warnings.append(
                    "The sampled source listings exposed mixed currencies, so review the suggested price before copying it to Mercado Livre."
                )

        average_price = round(mean(filtered_prices), 2) if filtered_prices else None
        median_price = round(float(median(filtered_prices)), 2) if filtered_prices else None
        min_price = round(min(filtered_prices), 2) if filtered_prices else None
        max_price = round(max(filtered_prices), 2) if filtered_prices else None

        logger.warning(
            "source_import.price_research.done marketplace=%s query=%s valid_samples=%s suggested_price=%s currency=%s warnings=%s",
            normalized_marketplace,
            normalized_query[:120],
            len(filtered_prices),
            median_price if median_price is not None else average_price,
            currency_id,
            len(warnings),
        )
        return {
            "marketplace": normalized_marketplace,
            "query": normalized_query,
            "source": "source_marketplace_search",
            "search_url": active_search_url,
            "currency_id": currency_id,
            "category_id": None,
            "category_name": None,
            "sample_count": len(filtered_prices),
            "average_price": average_price,
            "median_price": median_price,
            "min_price": min_price,
            "max_price": max_price,
            "suggested_price": median_price if median_price is not None else average_price,
            "example_titles": titles,
            "sample_urls": valid_sample_urls[: max(limit, 1)],
            "warnings": self._dedupe_strings(warnings),
        }

    def _normalize_captured_product_links(
        self,
        captured_source_items: list[dict[str, Any]] | None,
        *,
        limit: int,
    ) -> list[dict[str, str]]:
        if not isinstance(captured_source_items, list):
            return []

        deduped: list[dict[str, str]] = []
        seen: set[str] = set()
        for item in captured_source_items:
            if not isinstance(item, dict):
                continue
            source_url = self._canonical_product_url(str(item.get("source_url") or "").strip())
            if not source_url or source_url in seen:
                continue
            deduped.append(
                {
                    "url": source_url,
                    "title": str(item.get("title") or "").strip(),
                }
            )
            seen.add(source_url)
            if len(deduped) >= max(limit, 1):
                break
        return deduped

    def _direct_product_scan_result(
        self,
        *,
        source_url: str,
        canonical_product_url: str,
        title: str,
        extracted: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        direct_extracted = dict(extracted) if isinstance(extracted, dict) else {}
        direct_extracted.setdefault("source_url", source_url)
        direct_extracted.setdefault("title", title)
        direct_extracted.setdefault("description", "")
        direct_extracted.setdefault("images", [])
        direct_extracted.setdefault("brand", "")
        direct_extracted.setdefault("model", "")
        direct_extracted.setdefault("price", None)
        direct_extracted.setdefault("currency_id", "")
        direct_extracted.setdefault("has_product_jsonld", False)
        resolved_title = str(direct_extracted.get("title") or title or "").strip()
        direct_extracted["title"] = resolved_title
        return {
            "source_url": source_url,
            "extracted": direct_extracted,
            "is_product_page": True,
            "product_urls": [canonical_product_url],
            "product_links": [{"url": canonical_product_url, "title": resolved_title}],
        }

    async def _estimate_market_price_sample(self, product_link: dict[str, Any]) -> dict[str, Any]:
        source_url = str(product_link.get("url") or "").strip()
        if not source_url:
            return {}
        html_text, final_url = await self._fetch_source_page(source_url, purpose="import")
        extracted = self._extract_page_data(html_text, final_url)
        extracted.setdefault("source_url", final_url)
        if not str(extracted.get("title") or "").strip():
            extracted["title"] = str(product_link.get("title") or "").strip()
        return extracted

    def _normalize_price_research_marketplace(self, marketplace: str) -> str:
        normalized = str(marketplace or "").strip().lower()
        aliases = {
            "ae": "aliexpress",
            "ali": "aliexpress",
            "aliexpress": "aliexpress",
            "meli": "mercadolivre",
            "mercado_livre": "mercadolivre",
            "mercadolivre": "mercadolivre",
            "amazon": "amazon",
            "amazonbr": "amazon",
            "amazon.com.br": "amazon",
            "shopee": "shopee",
        }
        resolved = aliases.get(normalized)
        if resolved:
            return resolved
        raise HTTPException(
            status_code=400,
            detail=(
                "Unsupported price research marketplace. Use one of: "
                "aliexpress, shopee, amazon, mercadolivre."
            ),
        )

    def _build_search_url_for_marketplace(self, query: str, marketplace: str) -> str:
        normalized_query = " ".join(str(query or "").split()).strip()
        slug = "-".join(re.findall(r"[a-z0-9]+", normalized_query.casefold()))
        encoded_query = quote_plus(normalized_query)

        if marketplace == "aliexpress":
            slug = slug or "product"
            return f"https://pt.aliexpress.com/w/wholesale-{slug}.html?SearchText={encoded_query}"
        if marketplace == "shopee":
            return f"https://shopee.com.br/search?keyword={encoded_query}"
        if marketplace == "amazon":
            return f"https://www.amazon.com.br/s?k={encoded_query}"
        if marketplace == "mercadolivre":
            return f"https://lista.mercadolivre.com.br/{slug or encoded_query}"

        raise HTTPException(status_code=400, detail=f"Unsupported price research marketplace '{marketplace}'.")

    def _build_search_fallback_urls(self, query: str, marketplace: str) -> list[str]:
        normalized_query = " ".join(str(query or "").split()).strip()
        if not normalized_query:
            return []

        if marketplace == "aliexpress":
            encoded_query = quote_plus(f"site:pt.aliexpress.com/item {normalized_query}")
            return [f"https://www.google.com/search?hl=pt-BR&num=10&q={encoded_query}"]

        return []

    def _trim_price_outliers(self, prices: list[float]) -> list[float]:
        filtered = sorted(float(price) for price in prices if isinstance(price, (int, float)) and float(price) > 0)
        if len(filtered) < 5:
            return filtered

        trim_count = max(1, int(len(filtered) * 0.15))
        if len(filtered) - (trim_count * 2) < 3:
            return filtered
        return filtered[trim_count:-trim_count]

    def _dedupe_strings(self, values: list[str]) -> list[str]:
        deduped: list[str] = []
        seen: set[str] = set()
        for value in values:
            text = str(value or "").strip()
            if not text or text in seen:
                continue
            deduped.append(text)
            seen.add(text)
        return deduped

    def _guess_product_title_from_url(self, source_url: str) -> str:
        parsed = urlparse(str(source_url or "").strip())
        host = parsed.netloc.lower()
        path = parsed.path or ""

        if "shopee." in host:
            seo_match = re.search(r"/([^/]+)-i\.\d+\.\d+$", path, flags=re.IGNORECASE)
            if seo_match:
                slug = unquote(seo_match.group(1))
                cleaned = self._clean_source_title(slug.replace("-", " "), source_url)
                return cleaned

        if "mercadolivre." in host or "mercadolibre." in host or "mercadolib." in host:
            title_match = re.search(r"/([^/]+)-p-ML", path, flags=re.IGNORECASE)
            if title_match:
                cleaned = self._clean_source_title(unquote(title_match.group(1)).replace("-", " "), source_url)
                return cleaned
            path_parts = [unquote(part).strip() for part in path.split("/") if str(part).strip()]
            if path_parts:
                candidate = path_parts[0]
                if (
                    candidate
                    and candidate.lower() not in {"p", "up"}
                    and not re.fullmatch(r"MLB[A-Z0-9-]+", candidate, flags=re.IGNORECASE)
                ):
                    cleaned = self._clean_source_title(candidate.replace("-", " "), source_url)
                    return cleaned

        return ""

    async def _fetch_source_page_for_scan(
        self,
        source_url: str,
        *,
        limit: int,
    ) -> tuple[str, str, list[str]]:
        parsed = urlparse(source_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise HTTPException(
                status_code=400,
                detail={
                    "summary": "The source URL is invalid.",
                    "message": "Use a full public URL starting with http:// or https://.",
                    "hints": [
                        "Paste the product page URL directly from the other marketplace.",
                        "Make sure the link opens publicly without requiring login.",
                    ],
                    "issues": [],
                },
            )

        async with httpx.AsyncClient(
            timeout=min(self.settings.request_timeout_seconds, 6.0),
            follow_redirects=True,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/136.0.0.0 Safari/537.36"
                ),
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9,pt-BR;q=0.8",
                "Cache-Control": "no-cache",
            },
        ) as client:
            try:
                async with client.stream("GET", source_url) as response:
                    response.raise_for_status()
                    final_url = str(response.url)
                    content_type = response.headers.get("content-type", "").lower()
                    if "html" not in content_type and "json" not in content_type:
                        raise HTTPException(
                            status_code=502,
                            detail={
                                "summary": "The source URL did not return a supported page format for scanning.",
                                "message": f"Received content-type '{content_type or 'unknown'}'.",
                                "hints": [
                                    "Use a marketplace product or collection page URL.",
                                    "Avoid API endpoints, redirect links, or image URLs.",
                                ],
                                "issues": [],
                            },
                        )

                    html_parts: list[str] = []
                    found_urls: list[str] = []
                    total_bytes = 0
                    next_parse_threshold = 32_000
                    early_stop_target = min(max(limit, 1), 12)
                    started_at = monotonic()

                    async for chunk in response.aiter_bytes():
                        if not chunk:
                            continue
                        total_bytes += len(chunk)
                        if total_bytes > self._scan_fetch_max_bytes and found_urls:
                            break
                        if total_bytes > self._scan_fetch_max_bytes:
                            raise HTTPException(
                                status_code=502,
                                detail=self._large_source_page_detail(
                                    final_url,
                                    content_length=total_bytes,
                                    limit=self._scan_fetch_max_bytes,
                                    purpose="scan",
                                ),
                            )
                        html_parts.append(chunk.decode("utf-8", errors="replace"))
                        if monotonic() - started_at > self._scan_fetch_time_limit_seconds:
                            if found_urls:
                                break
                            raise HTTPException(
                                status_code=504,
                                detail=self._source_page_time_limit_detail(
                                    final_url,
                                    purpose="scan",
                                ),
                            )
                        if "json" in content_type:
                            continue
                        if total_bytes < next_parse_threshold:
                            continue
                        partial_html = "".join(html_parts)
                        blocked_detail = self._blocked_source_page_detail(
                            partial_html,
                            final_url,
                            purpose="scan",
                        )
                        if blocked_detail:
                            raise HTTPException(status_code=502, detail=blocked_detail)
                        found_urls = self._extract_product_urls(partial_html, final_url, limit)
                        if len(found_urls) >= early_stop_target:
                            return partial_html, final_url, found_urls
                        next_parse_threshold += 64_000

                    html_text = "".join(html_parts)
                    if not html_text.strip():
                        raise HTTPException(
                            status_code=502,
                            detail={
                                "summary": "The source page did not return usable HTML for scanning.",
                                "message": "The response body was empty after loading the source URL.",
                                "hints": [
                                    "Try a direct product page URL.",
                                    "If this is a collection page, use one with visible product links.",
                                ],
                                "issues": [],
                            },
                        )
                    if "json" not in content_type:
                        blocked_detail = self._blocked_source_page_detail(
                            html_text,
                            final_url,
                            purpose="scan",
                        )
                        if blocked_detail:
                            raise HTTPException(status_code=502, detail=blocked_detail)
                    if not found_urls:
                        found_urls = self._extract_product_urls(html_text, final_url, limit)
                    if "json" in content_type and not found_urls and not self._canonical_product_url(final_url):
                        raise HTTPException(
                            status_code=502,
                            detail={
                                "summary": "The source URL returned JSON, but no product links could be extracted for scanning.",
                                "message": f"Received content-type '{content_type or 'unknown'}' from {final_url}.",
                                "hints": [
                                    "This marketplace may be serving app/API data instead of a normal collection page.",
                                    "If this is a JavaScript-loaded page, open it in your browser, wait a few seconds, then use Browser Capture.",
                                    "If possible, paste a direct product URL instead of a collection feed.",
                                ],
                                "issues": [],
                            },
                        )
                    return html_text, final_url, found_urls
            except httpx.HTTPStatusError as exc:
                raise HTTPException(
                    status_code=502,
                    detail={
                        "summary": "Could not open the source marketplace page.",
                        "message": f"The source URL returned HTTP {exc.response.status_code}.",
                        "hints": [
                            "Check whether the page is public and opens in a normal browser tab.",
                            "Some marketplaces block bots or require login before showing the page.",
                        ],
                        "issues": [],
                    },
                ) from exc
            except HTTPException:
                raise
            except httpx.HTTPError as exc:
                raise HTTPException(
                    status_code=502,
                    detail={
                        "summary": "Could not reach the source marketplace page.",
                        "message": str(exc),
                        "hints": [
                            "Check whether the URL is correct and publicly reachable from this server.",
                            "Try again with a direct product page URL instead of a search results URL.",
                        ],
                        "issues": [],
                    },
                ) from exc

    async def _fetch_source_page(
        self,
        source_url: str,
        *,
        purpose: str = "import",
    ) -> tuple[str, str]:
        parsed = urlparse(source_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise HTTPException(
                status_code=400,
                detail={
                    "summary": "The source URL is invalid.",
                    "message": "Use a full public URL starting with http:// or https://.",
                    "hints": [
                        "Paste the product page URL directly from the other marketplace.",
                        "Make sure the link opens publicly without requiring login.",
                    ],
                    "issues": [],
                },
            )

        max_bytes = self._scan_fetch_max_bytes if purpose == "scan" else self._import_fetch_max_bytes
        async with httpx.AsyncClient(
            timeout=min(self.settings.request_timeout_seconds, 8.0),
            follow_redirects=True,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/136.0.0.0 Safari/537.36"
                ),
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9,pt-BR;q=0.8",
                "Cache-Control": "no-cache",
            },
        ) as client:
            try:
                async with client.stream("GET", source_url) as response:
                    response.raise_for_status()
                    final_url = str(response.url)
                    content_type = response.headers.get("content-type", "").lower()
                    content_length = self._parse_content_length(response.headers.get("content-length"))
                    started_at = monotonic()

                    if content_length is not None and content_length > max_bytes:
                        raise HTTPException(
                            status_code=502,
                            detail=self._large_source_page_detail(
                                final_url,
                                content_length=content_length,
                                limit=max_bytes,
                                purpose=purpose,
                            ),
                        )

                    chunks: list[bytes] = []
                    total_bytes = 0
                    async for chunk in response.aiter_bytes():
                        if not chunk:
                            continue
                        chunks.append(chunk)
                        total_bytes += len(chunk)
                        if monotonic() - started_at > self._import_fetch_time_limit_seconds:
                            raise HTTPException(
                                status_code=504,
                                detail=self._source_page_time_limit_detail(
                                    final_url,
                                    purpose=purpose,
                                ),
                            )
                        if total_bytes > max_bytes:
                            raise HTTPException(
                                status_code=502,
                                detail=self._large_source_page_detail(
                                    final_url,
                                    content_length=total_bytes,
                                    limit=max_bytes,
                                    purpose=purpose,
                                ),
                            )
                    body_bytes = b"".join(chunks)
            except httpx.HTTPStatusError as exc:
                raise HTTPException(
                    status_code=502,
                    detail={
                        "summary": "Could not open the source marketplace page.",
                        "message": f"The source URL returned HTTP {exc.response.status_code}.",
                        "hints": [
                            "Check whether the product page is public and opens in a normal browser tab.",
                            "Some marketplaces block bots or require login before showing the product page.",
                        ],
                        "issues": [],
                    },
                ) from exc
            except HTTPException:
                raise
            except httpx.HTTPError as exc:
                raise HTTPException(
                    status_code=502,
                    detail={
                        "summary": "Could not reach the source marketplace page.",
                        "message": str(exc),
                        "hints": [
                            "Check whether the URL is correct and publicly reachable from this server.",
                            "Try again with a direct product page URL instead of a search results URL.",
                        ],
                        "issues": [],
                    },
                ) from exc

        html_text = body_bytes.decode("utf-8", errors="replace")
        if "json" not in content_type:
            blocked_detail = self._blocked_source_page_detail(
                html_text,
                final_url,
                purpose=purpose,
            )
            if blocked_detail:
                raise HTTPException(status_code=502, detail=blocked_detail)

        if "json" in content_type:
            parsed_json = self._parse_json_document(html_text)
            if parsed_json is None:
                raise HTTPException(
                    status_code=502,
                    detail={
                        "summary": "The source URL returned JSON that could not be parsed.",
                        "message": f"Received content-type '{content_type or 'unknown'}', but the response body was not valid JSON.",
                        "hints": [
                            "Try the direct product page URL instead of an app/API endpoint.",
                            "If this marketplace loads the product through JavaScript, open it in your browser and use Browser Capture after the page finishes loading.",
                        ],
                        "issues": [],
                    },
                )
            extracted_json = self._extract_json_page_data(parsed_json, final_url)
            if not (
                extracted_json.get("title")
                or extracted_json.get("images")
                or extracted_json.get("brand")
                or extracted_json.get("model")
                or self._canonical_product_url(final_url)
            ):
                raise HTTPException(
                    status_code=502,
                    detail={
                        "summary": "The source URL returned JSON, but it did not look like a usable product payload.",
                        "message": f"Received content-type '{content_type or 'unknown'}'.",
                        "hints": [
                            "Use the direct product page URL from the other marketplace when possible.",
                            "If this is a JavaScript/XHR-driven product page, open it in your browser, wait a few seconds, and use Browser Capture.",
                        ],
                        "issues": [],
                    },
                )
            return html_text, final_url

        if "html" not in content_type and not html_text.strip().lower().startswith("<!doctype html"):
            raise HTTPException(
                status_code=502,
                detail={
                    "summary": "The source URL did not return an HTML product page.",
                    "message": f"Received content-type '{content_type or 'unknown'}'.",
                    "hints": [
                        "Use the direct product page URL from the other marketplace.",
                        "Avoid API endpoints, redirect links, or image URLs.",
                    ],
                    "issues": [],
                },
            )

        return html_text, final_url

    @staticmethod
    def _parse_content_length(raw_value: str | None) -> int | None:
        if not raw_value:
            return None
        try:
            value = int(raw_value)
        except (TypeError, ValueError):
            return None
        return value if value >= 0 else None

    def _large_source_page_detail(
        self,
        source_url: str,
        *,
        content_length: int,
        limit: int,
        purpose: str,
    ) -> dict[str, Any]:
        size_kb = max(1, content_length // 1024)
        limit_kb = max(1, limit // 1024)
        if purpose == "scan":
            summary = "The source page is too large for a quick GTIN scan."
            hints = [
                "Use a direct product URL when possible instead of a category, search, or seller page.",
                "If this is a collection page, paste fewer URLs or use pages with fewer products visible.",
            ]
        else:
            summary = "The source page is too large to import safely."
            hints = [
                "Use a direct product page URL instead of a category or search URL.",
                "Try a cleaner canonical product URL without marketplace tracking parameters.",
            ]
        return {
            "summary": summary,
            "message": (
                f"The source page downloaded more than {limit_kb} KB while loading {source_url}."
            ),
            "hints": hints,
            "issues": [
                {
                    "field": "source_url",
                    "message": f"Downloaded {size_kb} KB, which exceeds the {limit_kb} KB safety limit.",
                    "code": "source_page_too_large",
                }
            ],
        }

    def _browser_capture_only_detail(self, source_url: str) -> dict[str, Any] | None:
        parsed = urlparse(source_url)
        host = parsed.netloc.lower()
        path = parsed.path.lower()
        query = parsed.query.lower()

        if "shopee." in host and path.startswith("/top_products"):
            return {
                "summary": "This Shopee category page should be captured from the browser.",
                "message": (
                    "Shopee top-products pages are category-scoped, but they are usually rendered client-side and are a better fit for Browser Capture than direct server fetch."
                ),
                "hints": [
                    "Open this page in your browser and use Browser Capture in /admin to collect the visible product URLs.",
                    "After Browser Capture loads the products into GTIN Scanner, run the scan normally.",
                    "This keeps the category context while avoiding Shopee list-page fetch issues on the server.",
                ],
                "issues": [
                    {
                        "field": "source_url",
                        "message": "Shopee top_products pages are marked as browser-assisted sources.",
                        "code": "browser_capture_recommended",
                    }
                ],
            }

        if (
            host == "acs.aliexpress.com"
            and "/h5/mtop.aliexpress.pdp.pc.query/" in path
        ) or (
            "acs.aliexpress.com" in host
            and "api=mtop.aliexpress.pdp.pc.query" in query
        ):
            return {
                "summary": "This AliExpress API URL depends on browser session tokens and should not be used as the source URL.",
                "message": (
                    "AliExpress mtop PDP JSONP endpoints require browser cookies and tokens. "
                    "Direct server fetches usually return FAIL_SYS_TOKEN_EMPTY instead of product data."
                ),
                "hints": [
                    "Paste the normal AliExpress product page URL like https://pt.aliexpress.com/item/...html instead of the acs.aliexpress.com API URL.",
                    "If you copied this from DevTools, use the product page URL in /admin, not the JSONP request URL.",
                    "If the product page still hides data, open it in your browser, let it finish loading, then use Browser Capture.",
                ],
                "issues": [
                    {
                        "field": "source_url",
                        "message": "AliExpress JSONP API endpoints need browser session tokens and are not stable server-side import sources.",
                        "code": "browser_token_api_url_not_supported",
                    }
                ],
            }

        return None

    def _source_page_time_limit_detail(
        self,
        source_url: str,
        *,
        purpose: str,
    ) -> dict[str, Any]:
        host = urlparse(source_url).netloc.lower()
        limit_seconds = (
            self._scan_fetch_time_limit_seconds
            if purpose == "scan"
            else self._import_fetch_time_limit_seconds
        )
        hints = [
            "Try a direct product URL instead of an affiliate, search, or landing page.",
            "If this is a collection page, prefer one with fewer products visible.",
            "Some marketplaces delay or challenge automated requests, so this scanner now cuts off early instead of hanging.",
        ]
        if "aliexpress." in host:
            hints.insert(
                0,
                "AliExpress pages sometimes redirect through promotional or anti-bot flows before exposing product links.",
            )
        return {
            "summary": "The source page took too long to respond for this scan.",
            "message": (
                f"The scanner stopped waiting after about {int(limit_seconds)} seconds while loading {source_url}."
            ),
            "hints": hints,
            "issues": [
                {
                    "field": "source_url",
                    "message": "The page exceeded the scan time budget.",
                    "code": "source_page_timeout",
                }
            ],
        }

    def _blocked_source_page_detail(
        self,
        html_text: str,
        source_url: str,
        *,
        purpose: str,
    ) -> dict[str, Any] | None:
        normalized_html = self._clean_html_value(html_text).casefold()
        if not normalized_html:
            return None

        host = urlparse(source_url).netloc.lower()
        blocked_tokens = (
            "captcha",
            "verify you are human",
            "verify you are a human",
            "security check",
            "access denied",
            "unusual traffic",
            "robot or human",
            "just a moment",
        )
        aliexpress_promotional_page = (
            "aliexpress." in host
            and "best.aliexpress.com" in host
            and "/item/" not in urlparse(source_url).path.lower()
        )
        generic_aliexpress_page = (
            "aliexpress." in host
            and "smarter shopping, better living! aliexpress.com" in normalized_html
            and "/item/" not in urlparse(source_url).path.lower()
        )

        if not any(token in normalized_html for token in blocked_tokens) and not aliexpress_promotional_page and not generic_aliexpress_page:
            return None

        hints = [
            "Try a direct product URL when possible.",
            "If you want to scan a list page, prefer a cleaner category/search page that exposes stable product links without login or challenge steps.",
        ]
        if "aliexpress." in host:
            hints.append(
                "AliExpress may be serving a promotional, redirect, or anti-bot page instead of the actual product grid."
            )
        if "shopee." in host or "aliexpress." in host:
            hints.append(
                "If this marketplace page loads products through JavaScript/XHR, open it in your browser, wait a few seconds for it to finish rendering, then use Browser Capture from the admin."
            )
        if purpose == "scan":
            hints.append("The scanner stopped here instead of continuing and making the admin look frozen.")
        return {
            "summary": "The source page appears to be blocked, redirected, or promotional instead of a normal product page.",
            "message": (
                f"The scanner received HTML from {source_url}, but it looked like a challenge, landing page, or promotional interstitial."
            ),
            "hints": hints,
            "issues": [
                {
                    "field": "source_url",
                    "message": "The page content did not look like a normal product or product-listing page.",
                    "code": "source_page_blocked_or_redirected",
                }
            ],
        }

    def _extract_page_data(self, html_text: str, source_url: str) -> dict[str, Any]:
        parsed_json = self._parse_json_document(html_text)
        if parsed_json is not None:
            return self._extract_json_page_data(parsed_json, source_url)

        source_url = self._canonicalize_source_url(source_url)
        product_jsonld = self._extract_product_jsonld(html_text)
        embedded_page_data = self._extract_embedded_json_assignment(
            html_text,
            "window._d_c_.DCData =",
        )
        aliexpress_data = self._extract_aliexpress_payload_data(embedded_page_data, source_url)
        title = (
            aliexpress_data.get("title")
            or self._meta_content(html_text, "property", "og:title")
            or self._meta_content(html_text, "name", "twitter:title")
            or self._jsonld_value(product_jsonld, "name")
            or self._html_title(html_text)
        )
        title = self._clean_source_title(title, source_url)
        description = (
            aliexpress_data.get("description")
            or self._meta_content(html_text, "property", "og:description")
            or self._meta_content(html_text, "name", "description")
            or self._jsonld_value(product_jsonld, "description")
        )
        description = self._clean_source_description(description, source_url)
        images = aliexpress_data.get("images") or self._collect_images(
            html_text,
            source_url,
            product_jsonld,
            embedded_page_data=embedded_page_data,
        )
        brand = aliexpress_data.get("brand") or self._extract_brand(product_jsonld) or self._find_first_json_string(
            embedded_page_data,
            {"brand", "brandname", "manufacturer"},
        )
        model = aliexpress_data.get("model") or self._extract_model(product_jsonld) or self._find_first_json_string(
            embedded_page_data,
            {"model", "modelname", "mpn", "sku"},
        )
        price = aliexpress_data.get("price")
        if price is None:
            price = self._extract_price(product_jsonld)
        if price is None:
            price = self._find_first_json_float(
                embedded_page_data,
                {"price", "saleprice", "discountprice", "pricevalue"},
            )
        currency_id = (
            aliexpress_data.get("currency_id")
            or self._extract_currency(product_jsonld)
            or self._find_first_json_string(
            embedded_page_data,
            {"currency", "currencyid", "pricecurrency"},
            )
        )

        return {
            "source_url": source_url,
            "title": title,
            "description": description,
            "images": images,
            "brand": brand,
            "model": model,
            "price": price,
            "currency_id": currency_id,
            "has_product_jsonld": bool(product_jsonld),
        }

    def _build_imported_draft_input(
        self,
        payload: MarketplaceSourceImportRequest,
        extracted: dict[str, Any],
    ) -> tuple[dict[str, Any], str | None, str | None]:
        item = deepcopy(payload.item or {})
        payload_description_plain_text = payload.description_plain_text
        payload_notes = payload.notes
        if self._looks_like_seeded_demo_import_payload(
            item=item,
            description_plain_text=payload_description_plain_text,
            notes=payload_notes,
        ):
            item = {}
            payload_description_plain_text = None
            payload_notes = None
        source_title = str(extracted.get("title") or "").strip()
        source_description = str(extracted.get("description") or "").strip()
        source_images = [
            str(image).strip()
            for image in extracted.get("images", [])
            if str(image).strip()
        ]
        source_brand = str(extracted.get("brand") or "").strip()
        source_model = str(extracted.get("model") or "").strip()
        source_price = extracted.get("price")
        source_currency_id = str(extracted.get("currency_id") or "").strip()
        existing_title = str(item.get("title") or "").strip()
        product_changed = self._looks_like_different_product(existing_title, source_title)

        if source_title:
            item["title"] = source_title

        existing_pictures = item.get("pictures")
        existing_picture_sources = [
            str(picture.get("source") or "").strip()
            for picture in existing_pictures or []
            if isinstance(picture, dict)
        ]
        existing_are_placeholders = (
            not existing_picture_sources
            or all(
                "httpbin.org" in source or "example.com" in source
                for source in existing_picture_sources
            )
        )
        if source_images and (existing_are_placeholders or product_changed):
            item["pictures"] = [{"source": image} for image in source_images]

        if source_brand:
            self._upsert_attribute(item, "BRAND", source_brand)
        elif source_title:
            self._remove_conflicting_attribute(item, "BRAND", source_title)

        if source_model:
            self._upsert_attribute(item, "MODEL", source_model)
        elif source_title:
            self._remove_conflicting_attribute(item, "MODEL", source_title)

        if product_changed:
            for attribute_id in ("GTIN", "EAN", "UPC", "EMPTY_GTIN_REASON"):
                self._remove_attribute(item, attribute_id)

        if (item.get("price") in (None, "", 0)) and isinstance(source_price, (int, float)):
            item["price"] = float(source_price)

        if not item.get("currency_id") and source_currency_id:
            item["currency_id"] = source_currency_id

        if payload.marketplace == "mercadolivre":
            item["available_quantity"] = 1

        if product_changed:
            description_plain_text = source_description or None
        else:
            description_plain_text = payload_description_plain_text or source_description or None
        notes_parts = []
        if payload_notes:
            notes_parts.append(payload_notes.strip())
        notes_parts.append(f"Imported from source URL: {extracted.get('source_url')}")
        if extracted.get("model"):
            notes_parts.append(f"Detected model on source page: {extracted.get('model')}")
        if isinstance(source_price, (int, float)) and item.get("price") != source_price:
            notes_parts.append(
                f"Source page showed price {source_price}, but the current draft keeps price {item.get('price')}."
            )
        notes = "\n".join(part for part in notes_parts if part)
        return item, description_plain_text, notes or None

    def _looks_like_seeded_demo_import_payload(
        self,
        *,
        item: dict[str, Any],
        description_plain_text: str | None,
        notes: str | None,
    ) -> bool:
        if not isinstance(item, dict) or not item:
            return False

        title = str(item.get("title") or "").strip().casefold()
        if title != "mouse gamer rgb 7200 dpi usb":
            return False

        picture_sources = [
            str(picture.get("source") or "").strip().casefold()
            for picture in item.get("pictures", [])
            if isinstance(picture, dict)
        ]
        if not picture_sources or not all(
            "httpbin.org" in source or "example.com" in source for source in picture_sources
        ):
            return False

        description_text = str(description_plain_text or "").strip().casefold()
        notes_text = str(notes or "").strip().casefold()
        brand = self._attribute_value(item, "BRAND").casefold()

        return (
            brand == "logitech"
            and "mouse gamer usb com iluminacao rgb" in description_text
            and "keep only verified claims and prefer a short title" in notes_text
        )

    def _extract_product_jsonld(self, html_text: str) -> dict[str, Any]:
        matches = re.findall(
            r"<script[^>]*type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>",
            html_text,
            flags=re.IGNORECASE | re.DOTALL,
        )
        for raw_block in matches:
            candidate = unescape(raw_block).strip()
            if not candidate:
                continue
            try:
                parsed = json.loads(candidate)
            except json.JSONDecodeError:
                continue
            product = self._find_product_node(parsed)
            if product:
                return product
        return {}

    def _find_product_node(self, value: Any) -> dict[str, Any] | None:
        if isinstance(value, dict):
            node_type = value.get("@type")
            if isinstance(node_type, str) and node_type.lower() == "product":
                return value
            if isinstance(node_type, list) and any(str(item).lower() == "product" for item in node_type):
                return value
            for nested_value in value.values():
                found = self._find_product_node(nested_value)
                if found:
                    return found
        elif isinstance(value, list):
            for item in value:
                found = self._find_product_node(item)
                if found:
                    return found
        return None

    def _meta_content(self, html_text: str, attr_name: str, attr_value: str) -> str:
        patterns = [
            rf"<meta[^>]*{attr_name}=[\"']{re.escape(attr_value)}[\"'][^>]*content=[\"'](.*?)[\"'][^>]*>",
            rf"<meta[^>]*content=[\"'](.*?)[\"'][^>]*{attr_name}=[\"']{re.escape(attr_value)}[\"'][^>]*>",
        ]
        for pattern in patterns:
            match = re.search(pattern, html_text, flags=re.IGNORECASE | re.DOTALL)
            if match:
                return self._clean_html_value(match.group(1))
        return ""

    def _html_title(self, html_text: str) -> str:
        match = re.search(r"<title[^>]*>(.*?)</title>", html_text, flags=re.IGNORECASE | re.DOTALL)
        return self._clean_html_value(match.group(1)) if match else ""

    def _collect_images(
        self,
        html_text: str,
        source_url: str,
        product_jsonld: dict[str, Any],
        *,
        embedded_page_data: Any | None = None,
    ) -> list[str]:
        images: list[str] = []
        jsonld_images = product_jsonld.get("image")
        if isinstance(jsonld_images, str):
            images.append(jsonld_images.strip())
        elif isinstance(jsonld_images, list):
            images.extend(str(item).strip() for item in jsonld_images if str(item).strip())

        for meta_key in ("og:image", "twitter:image"):
            content = self._meta_content(html_text, "property", meta_key) or self._meta_content(
                html_text,
                "name",
                meta_key,
            )
            if content:
                images.append(content)

        images.extend(self._extract_embedded_images(embedded_page_data, source_url))
        return self._dedupe_image_urls(images)

    def _extract_embedded_images(self, payload: Any | None, source_url: str) -> list[str]:
        if not isinstance(payload, dict):
            return []

        images: list[str] = []
        preferred_images = payload.get("imagePathList")
        if isinstance(preferred_images, str):
            images.append(preferred_images.strip())
        elif isinstance(preferred_images, list):
            images.extend(str(item).strip() for item in preferred_images if str(item).strip())

        if not images:
            images.extend(self._extract_json_images(payload, source_url))

        return self._dedupe_image_urls(images)

    def _dedupe_image_urls(self, images: list[str]) -> list[str]:
        deduped: list[str] = []
        seen = set()
        for image in images:
            if not image or not image.startswith(("http://", "https://")):
                continue
            if image in seen:
                continue
            deduped.append(image)
            seen.add(image)
        return deduped

    def _extract_embedded_json_assignment(self, html_text: str, marker: str) -> dict[str, Any]:
        marker_index = html_text.find(marker)
        if marker_index < 0:
            return {}

        object_start = html_text.find("{", marker_index)
        if object_start < 0:
            return {}

        object_end = self._find_balanced_json_object_end(html_text, object_start)
        if object_end < 0:
            return {}

        try:
            return json.loads(html_text[object_start:object_end])
        except json.JSONDecodeError:
            return {}

    def _find_balanced_json_object_end(self, text: str, object_start: int) -> int:
        depth = 0
        in_string = False
        string_delimiter = ""
        escaped = False

        for index in range(object_start, len(text)):
            character = text[index]
            if in_string:
                if escaped:
                    escaped = False
                    continue
                if character == "\\":
                    escaped = True
                    continue
                if character == string_delimiter:
                    in_string = False
                continue

            if character in {'"', "'"}:
                in_string = True
                string_delimiter = character
                continue
            if character == "{":
                depth += 1
                continue
            if character == "}":
                depth -= 1
                if depth == 0:
                    return index + 1

        return -1

    def _extract_brand(self, product_jsonld: dict[str, Any]) -> str:
        brand = product_jsonld.get("brand")
        if isinstance(brand, dict):
            return str(brand.get("name") or "").strip()
        if isinstance(brand, str):
            return brand.strip()
        return ""

    def _extract_model(self, product_jsonld: dict[str, Any]) -> str:
        for key in ("model", "mpn", "sku"):
            value = product_jsonld.get(key)
            if value not in (None, ""):
                return str(value).strip()
        return ""

    def _extract_price(self, product_jsonld: dict[str, Any]) -> float | None:
        offers = product_jsonld.get("offers")
        candidate = None
        if isinstance(offers, dict):
            candidate = offers.get("price")
        elif isinstance(offers, list) and offers:
            first_offer = offers[0]
            if isinstance(first_offer, dict):
                candidate = first_offer.get("price")
        if candidate in (None, ""):
            return None
        try:
            return float(candidate)
        except (TypeError, ValueError):
            return None

    def _extract_currency(self, product_jsonld: dict[str, Any]) -> str:
        offers = product_jsonld.get("offers")
        candidate = None
        if isinstance(offers, dict):
            candidate = offers.get("priceCurrency")
        elif isinstance(offers, list) and offers:
            first_offer = offers[0]
            if isinstance(first_offer, dict):
                candidate = first_offer.get("priceCurrency")
        return str(candidate).strip() if candidate else ""

    def _jsonld_value(self, product_jsonld: dict[str, Any], key: str) -> str:
        value = product_jsonld.get(key)
        return str(value).strip() if value not in (None, "") else ""

    def _clean_html_value(self, value: str) -> str:
        value = re.sub(r"<[^>]+>", " ", value)
        value = unescape(value)
        return " ".join(value.split()).strip()

    def _canonicalize_source_url(self, source_url: str) -> str:
        parsed = urlparse(source_url)
        if not parsed.scheme or not parsed.netloc:
            return source_url.strip()

        host = parsed.netloc.lower()
        path = parsed.path or "/"
        if "aliexpress." in host and "/item/" in path:
            return f"{parsed.scheme}://{parsed.netloc}{path}"
        return source_url.strip()

    def _looks_like_product_page(self, source_url: str, extracted: dict[str, Any]) -> bool:
        if bool(extracted.get("has_product_jsonld")):
            return True
        return bool(self._canonical_product_url(source_url))

    def _extract_product_urls(self, html_text: str, source_url: str, limit: int) -> list[str]:
        return [link["url"] for link in self._extract_product_links(html_text, source_url, limit)]

    def _extract_product_links(self, html_text: str, source_url: str, limit: int) -> list[dict[str, str]]:
        parsed_json = self._parse_json_document(html_text)
        if parsed_json is not None:
            json_links = self._extract_product_links_from_json(parsed_json, source_url, limit)
            if json_links:
                return json_links

        anchor_matches = re.findall(
            r"<a\b([^>]*)href\s*=\s*[\"']([^\"'#]+)[\"']([^>]*)>(.*?)</a>",
            html_text,
            flags=re.IGNORECASE | re.DOTALL,
        )
        matches = re.findall(
            r"""href\s*=\s*["']([^"'#]+)["']""",
            html_text,
            flags=re.IGNORECASE,
        )
        deduped: list[dict[str, str]] = []
        seen = set()
        for before_attrs, raw_href, after_attrs, inner_html in anchor_matches:
            absolute_url = urljoin(source_url, unescape(raw_href).strip())
            canonical_url = self._canonical_product_url(absolute_url)
            if not canonical_url or canonical_url in seen:
                continue
            anchor_attributes = f"{before_attrs} {after_attrs}"
            title = (
                self._extract_anchor_attribute(anchor_attributes, "title")
                or self._extract_anchor_attribute(anchor_attributes, "aria-label")
                or self._clean_html_value(inner_html)
            )
            deduped.append({"url": canonical_url, "title": title})
            seen.add(canonical_url)
            if len(deduped) >= max(limit, 1):
                break

        if deduped:
            return deduped

        for raw_href in matches:
            absolute_url = urljoin(source_url, unescape(raw_href).strip())
            canonical_url = self._canonical_product_url(absolute_url)
            if not canonical_url or canonical_url in seen:
                continue
            deduped.append({"url": canonical_url, "title": ""})
            seen.add(canonical_url)
            if len(deduped) >= max(limit, 1):
                break
        return deduped

    def _extract_anchor_attribute(self, raw_attributes: str, attribute_name: str) -> str:
        match = re.search(
            rf"""\b{re.escape(attribute_name)}\s*=\s*["'](.*?)["']""",
            raw_attributes,
            flags=re.IGNORECASE | re.DOTALL,
        )
        if not match:
            return ""
        return self._clean_html_value(match.group(1))

    def _canonical_product_url(self, source_url: str) -> str | None:
        parsed = urlparse(source_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return None

        redirected_url = self._unwrap_search_engine_redirect_url(source_url)
        if redirected_url and redirected_url != source_url:
            return self._canonical_product_url(redirected_url)

        scheme = parsed.scheme
        host = parsed.netloc
        normalized_host = host.lower()
        path = parsed.path or "/"
        lower_path = path.lower()

        if "aliexpress." in normalized_host:
            match = re.search(r"(/item/\d+\.html)", path, flags=re.IGNORECASE)
            if match:
                return f"{scheme}://{host}{match.group(1)}"
            return None

        if "shopee." in normalized_host:
            match = re.search(r"(/product/\d+/\d+)", lower_path, flags=re.IGNORECASE)
            if match:
                return f"{scheme}://{host}{match.group(1)}"
            seo_match = re.search(r"-i\.(\d+)\.(\d+)", path, flags=re.IGNORECASE)
            if seo_match:
                shop_id, item_id = seo_match.groups()
                return f"{scheme}://{host}/product/{shop_id}/{item_id}"
            return None

        if "amazon." in normalized_host:
            match = re.search(r"(/dp/[A-Z0-9]{10})", path, flags=re.IGNORECASE)
            if match:
                return f"{scheme}://{host}{match.group(1)}"
            match = re.search(r"(/gp/product/[A-Z0-9]{10})", path, flags=re.IGNORECASE)
            if match:
                return f"{scheme}://{host}{match.group(1)}"
            return None

        if "mercadolivre." in normalized_host or "mercadolibre." in normalized_host or "mercadolib." in normalized_host:
            mlb_match = re.search(r"(\/MLB-\d+)", path, flags=re.IGNORECASE)
            if mlb_match:
                return f"{scheme}://{host}{mlb_match.group(1)}"
            item_id_match = re.search(r"(?:^|[?&])item_id=(ML[A-Z]*\d+)", parsed.query or "", flags=re.IGNORECASE)
            if item_id_match:
                return f"{scheme}://{host}/{item_id_match.group(1).upper()}"
            if lower_path.startswith("/p/"):
                return f"{scheme}://{host}{path}"
            if "/up/" in lower_path:
                return f"{scheme}://{host}{path}"
            return None

        if "shein." in normalized_host and "/item/" in lower_path:
            return f"{scheme}://{host}{path}"

        if "temu." in normalized_host and ("goods.html" in lower_path or "-g-" in lower_path):
            return f"{scheme}://{host}{path}"

        return None

    def _unwrap_search_engine_redirect_url(self, source_url: str) -> str:
        parsed = urlparse(source_url)
        host = parsed.netloc.lower()
        path = parsed.path or "/"
        params = parse_qs(parsed.query or "")

        if "google." in host and path == "/url":
            for key in ("q", "url"):
                candidate_values = params.get(key) or []
                for candidate in candidate_values:
                    candidate_url = str(candidate or "").strip()
                    if candidate_url.startswith(("http://", "https://")):
                        return candidate_url

        return source_url

    def _parse_json_document(self, raw_text: str) -> Any | None:
        text = str(raw_text or "").strip()
        if not text:
            return None

        candidates = [text]
        jsonp_payload = self._unwrap_jsonp_payload(text)
        if jsonp_payload:
            candidates.insert(0, jsonp_payload)

        for candidate in candidates:
            candidate = str(candidate or "").strip()
            if not candidate or candidate[0] not in {"{", "["}:
                continue
            try:
                return json.loads(candidate)
            except json.JSONDecodeError:
                continue
        return None

    def _unwrap_jsonp_payload(self, raw_text: str) -> str:
        text = str(raw_text or "").strip()
        if not text:
            return ""
        match = re.match(
            r"^(?:/\*\*/\s*)?(?:[A-Za-z_$][\w$.]*)\((.*)\)\s*;?\s*$",
            text,
            flags=re.DOTALL,
        )
        if not match:
            return ""
        return str(match.group(1) or "").strip()

    def _extract_json_page_data(self, payload: Any, source_url: str) -> dict[str, Any]:
        source_url = self._canonicalize_source_url(source_url)
        aliexpress_data = self._extract_aliexpress_payload_data(payload, source_url)
        title = self._first_non_empty(
            str(aliexpress_data.get("title") or "").strip(),
            self._find_first_json_string(
            payload,
            {"title", "name", "productname", "itemname", "subject"},
            ),
        )
        description = self._first_non_empty(
            str(aliexpress_data.get("description") or "").strip(),
            self._find_first_json_string(
            payload,
            {"description", "desc", "shortdescription", "subtitle", "sub_title"},
            ),
        )
        brand = self._first_non_empty(
            str(aliexpress_data.get("brand") or "").strip(),
            self._find_first_json_string(
            payload,
            {"brand", "brandname", "manufacturer"},
            ),
        )
        model = self._first_non_empty(
            str(aliexpress_data.get("model") or "").strip(),
            self._find_first_json_string(
            payload,
            {"model", "modelname", "mpn", "sku"},
            ),
        )
        currency_id = self._first_non_empty(
            str(aliexpress_data.get("currency_id") or "").strip(),
            self._find_first_json_string(
            payload,
            {"currency", "currencyid", "pricecurrency"},
        )
        )
        price = aliexpress_data.get("price")
        if price is None:
            price = self._find_first_json_float(
                payload,
                {"price", "saleprice", "discountprice", "pricevalue"},
            )
        images = aliexpress_data.get("images") or self._extract_json_images(payload, source_url)
        title = self._clean_source_title(title, source_url)
        description = self._clean_source_description(description, source_url)

        return {
            "source_url": source_url,
            "title": title,
            "description": description,
            "images": images,
            "brand": brand,
            "model": model,
            "price": price,
            "currency_id": currency_id,
            "has_product_jsonld": False,
        }

    def _extract_aliexpress_payload_data(
        self,
        payload: Any,
        source_url: str,
    ) -> dict[str, Any]:
        result_payload = self._find_aliexpress_result_payload(payload)
        if not isinstance(result_payload, dict):
            return {}

        title = self._first_non_empty(
            self._deep_get_string(result_payload, "PRODUCT_TITLE", "text"),
            self._deep_get_string(result_payload, "GLOBAL_DATA", "globalData", "subject"),
        )
        description = self._first_non_empty(
            self._deep_get_string(result_payload, "DESC", "sellingPointInfo", "title"),
            self._deep_get_string(result_payload, "DESC", "instructionInfo", "title"),
        )
        images = self._extract_aliexpress_image_urls(result_payload, source_url)
        brand = self._extract_aliexpress_prop_value(
            result_payload,
            {"brand", "brandname", "marca", "manufacturer"},
        )
        model = self._extract_aliexpress_prop_value(
            result_payload,
            {"model", "modelnumber", "modelname", "mpn", "sku"},
        )
        price = self._extract_aliexpress_price(result_payload)
        currency_id = self._extract_aliexpress_currency(result_payload)

        return {
            "title": self._clean_source_title(title, source_url),
            "description": self._clean_source_description(description, source_url),
            "images": images,
            "brand": brand,
            "model": model,
            "price": price,
            "currency_id": currency_id,
        }

    def _find_aliexpress_result_payload(self, payload: Any) -> dict[str, Any] | None:
        candidates: list[Any] = [payload]
        if isinstance(payload, dict):
            direct_result = payload.get("result")
            if isinstance(direct_result, dict):
                candidates.append(direct_result)
            direct_data = payload.get("data")
            if isinstance(direct_data, dict):
                candidates.append(direct_data)
                nested_result = direct_data.get("result")
                if isinstance(nested_result, dict):
                    candidates.append(nested_result)

        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            if any(
                key in candidate
                for key in (
                    "PRODUCT_TITLE",
                    "HEADER_IMAGE_PC",
                    "PRODUCT_PROP_PC",
                    "PRICE",
                    "GLOBAL_DATA",
                )
            ):
                return candidate
        return None

    def _extract_aliexpress_image_urls(
        self,
        payload: dict[str, Any],
        source_url: str,
    ) -> list[str]:
        header_images = payload.get("HEADER_IMAGE_PC")
        if not isinstance(header_images, dict):
            return []

        images: list[str] = []
        for key in ("imagePathList", "currentSkuImages", "imgList"):
            raw_value = header_images.get(key)
            if isinstance(raw_value, str):
                images.append(raw_value.strip())
            elif isinstance(raw_value, list):
                images.extend(str(item).strip() for item in raw_value if str(item).strip())

        main_images = header_images.get("mainImages")
        if isinstance(main_images, list):
            for entry in main_images:
                if not isinstance(entry, dict):
                    continue
                image_url = str(entry.get("imageUrl") or "").strip()
                if image_url:
                    images.append(image_url)

        return self._dedupe_image_urls([urljoin(source_url, image) for image in images])

    def _extract_aliexpress_prop_value(
        self,
        payload: dict[str, Any],
        candidate_names: set[str],
    ) -> str:
        prop_section = payload.get("PRODUCT_PROP_PC")
        if not isinstance(prop_section, dict):
            return ""

        normalized_candidates = {self._normalize_json_key(name) for name in candidate_names}
        prop_entries: list[dict[str, Any]] = []
        for key in ("showedProps", "outerProps"):
            raw_entries = prop_section.get(key)
            if isinstance(raw_entries, list):
                prop_entries.extend(entry for entry in raw_entries if isinstance(entry, dict))

        showed_props_map = prop_section.get("showedPropsMap")
        if isinstance(showed_props_map, dict):
            prop_entries.extend(entry for entry in showed_props_map.values() if isinstance(entry, dict))

        for entry in prop_entries:
            attr_name = self._normalize_json_key(str(entry.get("attrName") or ""))
            if attr_name not in normalized_candidates:
                continue
            value = str(entry.get("attrValue") or "").strip()
            if value:
                return value
        return ""

    def _extract_aliexpress_price(self, payload: dict[str, Any]) -> float | None:
        price_section = payload.get("PRICE")
        if not isinstance(price_section, dict):
            return None

        target_price = price_section.get("targetSkuPriceInfo")
        if isinstance(target_price, dict):
            parsed = self._extract_aliexpress_price_view(target_price)
            if parsed is not None:
                return parsed

        selected_sku_id = str(
            price_section.get("selectedSkuId")
            or self._deep_get_string(payload, "SKU", "selectedSkuIdStr")
            or ""
        ).strip()
        for key in ("skuPriceInfoMap", "skuIdStrPriceInfoMap"):
            sku_map = price_section.get(key)
            if not isinstance(sku_map, dict):
                continue
            if selected_sku_id and selected_sku_id in sku_map and isinstance(sku_map[selected_sku_id], dict):
                parsed = self._extract_aliexpress_price_view(sku_map[selected_sku_id])
                if parsed is not None:
                    return parsed
            for value in sku_map.values():
                if not isinstance(value, dict):
                    continue
                parsed = self._extract_aliexpress_price_view(value)
                if parsed is not None:
                    return parsed

        clc_event = self._deep_get(payload, "GLOBAL_DATA", "eventInfo", "clcEvent")
        if isinstance(clc_event, dict):
            cent_value = clc_event.get("discountPriceCent")
            if isinstance(cent_value, (int, float)):
                return float(cent_value) / 100.0
            cent_value = clc_event.get("originalPriceCent")
            if isinstance(cent_value, (int, float)):
                return float(cent_value) / 100.0

        return None

    def _extract_aliexpress_price_view(self, payload: dict[str, Any]) -> float | None:
        for key in ("salePriceString", "salePriceLocal", "formatedAmount", "formattedAmount"):
            if key in payload:
                parsed = self._parse_localized_price(payload.get(key))
                if parsed is not None:
                    return parsed

        original_price = payload.get("originalPrice")
        if isinstance(original_price, dict):
            value = original_price.get("value")
            if isinstance(value, (int, float)):
                return float(value)
            for key in ("formatedAmount", "formattedAmount"):
                if key in original_price:
                    parsed = self._parse_localized_price(original_price.get(key))
                    if parsed is not None:
                        return parsed

        return None

    def _extract_aliexpress_currency(self, payload: dict[str, Any]) -> str:
        price_section = payload.get("PRICE")
        if isinstance(price_section, dict):
            target_price = price_section.get("targetSkuPriceInfo")
            if isinstance(target_price, dict):
                original_price = target_price.get("originalPrice")
                if isinstance(original_price, dict):
                    currency = str(original_price.get("currency") or "").strip()
                    if currency:
                        return currency
            currency = str(price_section.get("currency") or "").strip()
            if currency:
                return currency

        return self._first_non_empty(
            self._deep_get_string(payload, "GLOBAL_DATA", "globalData", "currencyCode"),
            self._deep_get_string(payload, "GLOBAL_DATA", "globalData", "currency"),
        )

    def _deep_get(self, payload: Any, *path: str) -> Any | None:
        current = payload
        for key in path:
            if not isinstance(current, dict):
                return None
            current = current.get(key)
        return current

    def _deep_get_string(self, payload: Any, *path: str) -> str:
        value = self._deep_get(payload, *path)
        return str(value).strip() if value not in (None, "") else ""

    def _parse_localized_price(self, value: Any) -> float | None:
        if isinstance(value, (int, float)):
            return float(value)
        text = self._clean_html_value(str(value or ""))
        if not text:
            return None
        match = re.search(r"\d[\d.,]*", text)
        if not match:
            return None
        numeric = match.group(0)
        if "," in numeric and "." in numeric:
            if numeric.rfind(",") > numeric.rfind("."):
                numeric = numeric.replace(".", "").replace(",", ".")
            else:
                numeric = numeric.replace(",", "")
        elif "," in numeric:
            numeric = numeric.replace(".", "").replace(",", ".")
        try:
            return float(numeric)
        except ValueError:
            return None

    def _extract_json_images(self, payload: Any, source_url: str) -> list[str]:
        collected: list[str] = []
        self._walk_json_strings(payload, collected.append)
        deduped: list[str] = []
        seen = set()
        for value in collected:
            text = str(value or "").strip()
            lowered = text.lower()
            if not text.startswith(("http://", "https://")):
                continue
            if not any(token in lowered for token in ("image", "img", "alicdn", "cdn", "jpg", "jpeg", "png", "webp")):
                continue
            absolute = urljoin(source_url, text)
            if absolute in seen:
                continue
            deduped.append(absolute)
            seen.add(absolute)
        return deduped[:12]

    def _extract_product_links_from_json(
        self,
        payload: Any,
        source_url: str,
        limit: int,
    ) -> list[dict[str, str]]:
        deduped: list[dict[str, str]] = []
        seen = set()

        def walk(value: Any, inherited_title: str = "") -> None:
            if len(deduped) >= max(limit, 1):
                return
            if isinstance(value, dict):
                title_hint = self._first_non_empty(
                    inherited_title,
                    self._find_json_value_in_dict(
                        value,
                        {"title", "name", "productname", "itemname", "subject"},
                    ),
                )
                for nested_value in value.values():
                    if isinstance(nested_value, str):
                        absolute_url = urljoin(source_url, nested_value.strip())
                        canonical_url = self._canonical_product_url(absolute_url)
                        if canonical_url and canonical_url not in seen:
                            deduped.append({"url": canonical_url, "title": title_hint})
                            seen.add(canonical_url)
                            if len(deduped) >= max(limit, 1):
                                return
                    else:
                        walk(nested_value, title_hint)
                return
            if isinstance(value, list):
                for item in value:
                    walk(item, inherited_title)

        walk(payload)
        return deduped

    def _find_first_json_string(self, payload: Any, candidate_keys: set[str]) -> str:
        if isinstance(payload, dict):
            direct = self._find_json_value_in_dict(payload, candidate_keys)
            if direct:
                return direct
            for value in payload.values():
                nested = self._find_first_json_string(value, candidate_keys)
                if nested:
                    return nested
            return ""
        if isinstance(payload, list):
            for item in payload:
                nested = self._find_first_json_string(item, candidate_keys)
                if nested:
                    return nested
        return ""

    def _find_first_json_float(self, payload: Any, candidate_keys: set[str]) -> float | None:
        if isinstance(payload, dict):
            direct = self._find_json_value_in_dict(payload, candidate_keys)
            if direct:
                try:
                    return float(str(direct).replace(",", "."))
                except ValueError:
                    pass
            for value in payload.values():
                nested = self._find_first_json_float(value, candidate_keys)
                if nested is not None:
                    return nested
            return None
        if isinstance(payload, list):
            for item in payload:
                nested = self._find_first_json_float(item, candidate_keys)
                if nested is not None:
                    return nested
        return None

    def _find_json_value_in_dict(self, payload: dict[str, Any], candidate_keys: set[str]) -> str:
        normalized_keys = {self._normalize_json_key(key) for key in candidate_keys}
        for key, value in payload.items():
            if self._normalize_json_key(key) not in normalized_keys:
                continue
            if isinstance(value, dict):
                nested = self._first_non_empty(
                    self._find_json_value_in_dict(value, {"name", "value", "label", "text"}),
                    self._find_first_json_string(value, {"name", "value", "label", "text"}),
                )
                if nested:
                    return nested
                continue
            if isinstance(value, (str, int, float)):
                text = str(value).strip()
                if text:
                    return text
        return ""

    def _walk_json_strings(self, payload: Any, consumer) -> None:
        if isinstance(payload, dict):
            for value in payload.values():
                self._walk_json_strings(value, consumer)
            return
        if isinstance(payload, list):
            for item in payload:
                self._walk_json_strings(item, consumer)
            return
        if isinstance(payload, str):
            consumer(payload)

    def _normalize_json_key(self, value: str) -> str:
        return re.sub(r"[^a-z0-9]+", "", str(value or "").lower())

    def _first_non_empty(self, *values: str) -> str:
        for value in values:
            text = str(value or "").strip()
            if text:
                return text
        return ""

    def _clean_source_title(self, title: str, source_url: str) -> str:
        cleaned = self._clean_html_value(title)
        if not cleaned:
            return ""

        host = urlparse(source_url).netloc.lower()
        suffix_patterns: list[str] = []
        if "aliexpress." in host:
            suffix_patterns.extend(
                [
                    r"\s*[-|]\s*AliExpress(?:\s+\d+)?\s*$",
                    r"\s+AliExpress(?:\s+\d+)?\s*$",
                ]
            )
        if "shopee." in host:
            suffix_patterns.append(r"\s*[-|]\s*Shopee\s+\w+\s*$")
        if any(token in host for token in ("amazon.", "mercadolivre.", "mercadolibre.", "mercadolib")):
            suffix_patterns.append(r"\s*[-|]\s*[A-Za-zÀ-ÿ ]+\s*$")

        for pattern in suffix_patterns:
            cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE).strip()
        return cleaned.strip(" -|")

    def _clean_source_description(self, description: str, source_url: str) -> str:
        cleaned = self._clean_html_value(description)
        if not cleaned:
            return ""

        normalized = cleaned.casefold()
        host = urlparse(source_url).netloc.lower()
        generic_descriptions = {
            "smarter shopping, better living! aliexpress.com",
            "smarter shopping better living aliexpress.com",
        }
        if "aliexpress." in host and normalized in generic_descriptions:
            return ""
        return cleaned

    def _looks_like_different_product(self, existing_title: str, source_title: str) -> bool:
        existing_tokens = self._meaningful_tokens(existing_title)
        source_tokens = self._meaningful_tokens(source_title)
        if not existing_tokens or not source_tokens:
            return False
        overlap = existing_tokens & source_tokens
        return len(overlap) < max(1, min(len(existing_tokens), len(source_tokens)) // 3)

    def _meaningful_tokens(self, value: str) -> set[str]:
        tokens = {
            token
            for token in re.findall(r"[a-z0-9]+", unescape(value).casefold())
            if len(token) >= 3
        }
        return tokens

    def _remove_conflicting_attribute(self, item: dict[str, Any], attribute_id: str, source_title: str) -> None:
        attribute_value = self._attribute_value(item, attribute_id)
        if attribute_value and not self._title_mentions_value(source_title, attribute_value):
            self._remove_attribute(item, attribute_id)

    def _attribute_value(self, item: dict[str, Any], attribute_id: str) -> str:
        for attribute in item.get("attributes", []):
            if not isinstance(attribute, dict):
                continue
            current_id = str(attribute.get("id") or attribute.get("name") or "").strip().upper()
            if current_id == attribute_id.upper():
                return str(attribute.get("value_name") or attribute.get("value") or "").strip()
        return ""

    def _title_mentions_value(self, title: str, value: str) -> bool:
        normalized_title = " ".join(re.findall(r"[a-z0-9]+", title.casefold()))
        normalized_value = " ".join(re.findall(r"[a-z0-9]+", value.casefold())).strip()
        if not normalized_title or not normalized_value:
            return False
        return normalized_value in normalized_title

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

    def _remove_attribute(self, item: dict[str, Any], attribute_id: str) -> None:
        target = attribute_id.strip().upper()
        attributes = item.get("attributes")
        if not isinstance(attributes, list):
            return
        item["attributes"] = [
            attribute
            for attribute in attributes
            if not (
                isinstance(attribute, dict)
                and str(attribute.get("id") or attribute.get("name") or "").strip().upper() == target
            )
        ]
