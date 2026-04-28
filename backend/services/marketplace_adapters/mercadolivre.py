from copy import deepcopy
import re
from statistics import mean, median
import unicodedata
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException

from config import get_settings
from schemas import ListingContext, ListingWorkflowRequest
from services.marketplace_adapter import MarketplaceAdapter
from services.mercadolivre_auth_service import MercadoLivreAuthService
from services.marketplace_listing_learning_service import MarketplaceListingLearningService


class MercadoLivreAdapter(MarketplaceAdapter):
    marketplace_name = "mercadolivre"
    _category_attribute_cache: dict[str, list[dict[str, Any]]] = {}
    _category_detail_cache: dict[str, dict[str, Any]] = {}
    # Mercado Livre accepts either a real GTIN-like identifier or EMPTY_GTIN_REASON,
    # but never both in the same payload. These helper mappings let the app accept a
    # stable internal reason key and translate it into the Mercado Livre value_id.
    _empty_gtin_reason_value_ids = {
        "artesanal": "17055158",
        "kit_ou_pack": "17055159",
        "personalizado": "17055160",
        "usado": "17055161",
        "sem_codigo_de_barras": "17055162",
    }
    _empty_gtin_reason_alias_to_key = {
        "artesanal": "artesanal",
        "kit ou pack": "kit_ou_pack",
        "kit pack": "kit_ou_pack",
        "nao cadastrado": "sem_codigo_de_barras",
        "nao registrado": "sem_codigo_de_barras",
        "personalizado": "personalizado",
        "usado": "usado",
        "sem codigo": "sem_codigo_de_barras",
        "sem codigo de barras": "sem_codigo_de_barras",
        "sem gtin": "sem_codigo_de_barras",
        "sem ean": "sem_codigo_de_barras",
        "sem upc": "sem_codigo_de_barras",
    }
    _empty_gtin_reason_semantic_keywords = {
        "artesanal": ("artesan", "handmade"),
        "kit_ou_pack": ("kit", "pack"),
        "personalizado": ("personaliz", "custom"),
        "usado": ("usado", "used"),
        "sem_codigo_de_barras": (
            "nao tem codigo",
            "codigo cadastrado",
            "codigo de barras",
            "sem codigo",
            "sem gtin",
            "sem ean",
            "sem upc",
        ),
    }
    _empty_gtin_reason_display_labels = {
        "artesanal": "handmade product",
        "kit_ou_pack": "kit or pack",
        "personalizado": "customized product",
        "usado": "used product",
        "sem_codigo_de_barras": "no barcode available",
    }
    _top_level_gtin_helper_keys = ("gtin", "ean", "upc", "isbn", "jan")
    _empty_gtin_reason_helper_keys = (
        "empty_gtin_reason",
        "empty_gtin_reason_key",
        "empty_gtin_reason_id",
    )
    _brand_helper_keys = ("brand", "marca")
    _generic_brand_aliases = {
        "sem marca",
        "sem-marca",
        "no brand",
        "generic",
        "generica",
        "genérica",
    }
    _generic_title_tokens = {
        "acessorio",
        "adaptador",
        "base",
        "bluetooth",
        "caixa",
        "cabo",
        "camera",
        "capa",
        "carregador",
        "case",
        "earbud",
        "earbuds",
        "fone",
        "headphone",
        "headset",
        "in-ear",
        "kit",
        "mouse",
        "pelicula",
        "produto",
        "relogio",
        "smartwatch",
        "suporte",
        "sem",
        "fio",
        "tws",
    }

    def __init__(self) -> None:
        self.settings = get_settings()
        self.auth_service = MercadoLivreAuthService()
        self.learning_service = MarketplaceListingLearningService()

    def _headers(self) -> dict[str, str]:
        headers: dict[str, str] = {
            "Accept": "application/json",
            "User-Agent": "ml-agent/0.1",
        }
        if self.settings.mercadolivre_access_token:
            headers["Authorization"] = f"Bearer {self.settings.mercadolivre_access_token}"
        return headers

    def _operation_summary(self, method: str, path: str, status_code: int) -> str:
        if status_code in {401, 403}:
            return "Mercado Livre authentication failed for this request."
        if path == "/items/validate":
            return "Mercado Livre rejected the listing payload during validation."
        if path == "/items":
            return "Mercado Livre rejected the listing publish request."
        if path.endswith("/description"):
            return "Mercado Livre rejected the listing description."
        return f"Mercado Livre rejected the request for {method} {path}."

    @staticmethod
    def _response_json(response: httpx.Response) -> Any:
        if response.status_code == 204 or not response.content:
            return {}
        return response.json()

    @staticmethod
    def _extract_issue_field(references: Any) -> str | None:
        if not isinstance(references, list):
            return None
        values = [str(reference).strip() for reference in references if str(reference).strip()]
        return " > ".join(values) if values else None

    def _extract_provider_error(self, response: httpx.Response) -> tuple[dict[str, Any] | None, str | None]:
        try:
            payload = response.json()
        except ValueError:
            payload = None
        text = response.text.strip() or None
        return payload if isinstance(payload, dict) else None, text

    @staticmethod
    def _normalize_string_key(value: str) -> str:
        normalized = unicodedata.normalize("NFKD", str(value or "").strip().lower())
        without_accents = "".join(char for char in normalized if not unicodedata.combining(char))
        return " ".join(without_accents.split())

    def _match_attribute_option(
        self,
        raw_value: Any,
        options: list[dict[str, Any]],
    ) -> dict[str, Any] | None:
        normalized_raw = self._normalize_string_key(str(raw_value or ""))
        if not normalized_raw:
            return None

        for option in options:
            option_id = self._normalize_string_key(str(option.get("id") or ""))
            if option_id and option_id == normalized_raw:
                return option

        exact_name_matches = [
            option
            for option in options
            if self._normalize_string_key(str(option.get("name") or "")) == normalized_raw
        ]
        if len(exact_name_matches) == 1:
            return exact_name_matches[0]

        partial_matches = []
        for option in options:
            option_name = self._normalize_string_key(str(option.get("name") or ""))
            if not option_name:
                continue
            if option_name.startswith(normalized_raw) or normalized_raw in option_name:
                partial_matches.append(option)

        if len(partial_matches) == 1:
            return partial_matches[0]
        return None

    async def _get_category_attributes(
        self,
        client: httpx.AsyncClient,
        category_id: str,
    ) -> list[dict[str, Any]]:
        normalized_category_id = str(category_id or "").strip()
        if not normalized_category_id:
            return []

        cached = self.__class__._category_attribute_cache.get(normalized_category_id)
        if cached is not None:
            return cached

        try:
            payload = await self._request_json(
                client,
                "GET",
                f"/categories/{normalized_category_id}/attributes",
            )
        except HTTPException:
            return []
        if not isinstance(payload, list):
            self.__class__._category_attribute_cache[normalized_category_id] = []
            return []

        attributes = [item for item in payload if isinstance(item, dict)]
        self.__class__._category_attribute_cache[normalized_category_id] = attributes
        return attributes

    async def _get_category_detail(
        self,
        client: httpx.AsyncClient,
        category_id: str,
    ) -> dict[str, Any]:
        normalized_category_id = str(category_id or "").strip()
        if not normalized_category_id:
            return {}

        cached = self.__class__._category_detail_cache.get(normalized_category_id)
        if cached is not None:
            return cached

        try:
            payload = await self._request_json(
                client,
                "GET",
                f"/categories/{normalized_category_id}",
            )
        except HTTPException:
            return {}
        if not isinstance(payload, dict):
            self.__class__._category_detail_cache[normalized_category_id] = {}
            return {}

        self.__class__._category_detail_cache[normalized_category_id] = payload
        return payload

    @staticmethod
    def _site_id_from_category_id(category_id: str) -> str:
        normalized = str(category_id or "").strip().upper()
        if normalized.startswith("ML") and len(normalized) >= 3:
            return normalized[:3]
        return "MLB"

    def _site_id_for_item(self, item_payload: dict[str, Any]) -> str:
        return self._site_id_from_category_id(str(item_payload.get("category_id") or "").strip())

    def _attribute_value_for_item(self, item_payload: dict[str, Any], attribute_id: str) -> str:
        attribute = self._top_level_attribute_entry(item_payload, attribute_id)
        return self._attribute_entry_text(attribute or {})

    def _extract_item_brand(self, item_payload: dict[str, Any]) -> str:
        brand = self._attribute_value_for_item(item_payload, "BRAND")
        if brand:
            return brand
        helper_brand = str(item_payload.get("brand") or item_payload.get("marca") or "").strip()
        if helper_brand:
            return helper_brand
        return ""

    def _extract_item_model(self, item_payload: dict[str, Any]) -> str:
        model = self._attribute_value_for_item(item_payload, "MODEL")
        if model:
            return model
        title = str(item_payload.get("title") or "").strip()
        brand = self._extract_item_brand(item_payload)
        normalized_title = title.strip()
        if brand and normalized_title.lower().startswith(brand.lower()):
            normalized_title = normalized_title[len(brand) :].strip(" -")
        tokens = [token.strip(" -_,.") for token in normalized_title.split()]
        model_tokens = []
        for token in tokens:
            if not token:
                continue
            has_digit = any(char.isdigit() for char in token)
            has_alpha = any(char.isalpha() for char in token)
            if has_digit and has_alpha:
                model_tokens.append(token)
                break
        return " ".join(model_tokens).strip()

    def _parse_attribute_definition_payload(self, payload: Any) -> list[dict[str, Any]]:
        if isinstance(payload, list):
            return [item for item in payload if isinstance(item, dict)]
        if isinstance(payload, dict):
            for key in (
                "attributes",
                "results",
                "required_attributes",
                "missing_required_attributes",
                "conditional_required_attributes",
            ):
                if isinstance(payload.get(key), list):
                    return [item for item in payload[key] if isinstance(item, dict)]
            if str(payload.get("id") or "").strip():
                return [payload]
        return []

    def _build_conditional_preflight(
        self,
        item_payload: dict[str, Any],
        payload: Any,
    ) -> dict[str, Any]:
        definitions = self._parse_attribute_definition_payload(payload)
        present_attribute_ids = self._item_attribute_ids(item_payload)
        required_attributes = [self._summarize_attribute_definition(definition) for definition in definitions]
        missing_required_attributes = [
            attribute
            for attribute in required_attributes
            if str(attribute.get("id") or "").strip().upper() not in present_attribute_ids
        ]
        required_attribute_ids = {
            str(attribute.get("id") or "").strip().upper()
            for attribute in required_attributes
            if str(attribute.get("id") or "").strip()
        }
        gtin_required = any(
            attribute_id in required_attribute_ids
            for attribute_id in {"GTIN", "EAN", "UPC", "JAN", "ISBN"}
        )
        empty_gtin_reason_required = "EMPTY_GTIN_REASON" in required_attribute_ids
        has_empty_gtin_reason = self._item_has_attribute_value(item_payload, "EMPTY_GTIN_REASON")
        has_gtin = any(
            self._item_has_attribute_value(item_payload, attribute_id)
            for attribute_id in ("GTIN", "EAN", "UPC", "JAN", "ISBN")
        )
        accepted_missing_gtin = bool(
            definitions
            and not has_gtin
            and has_empty_gtin_reason
            and not gtin_required
        )
        decision = "unknown"
        if accepted_missing_gtin:
            decision = "reason_accepted"
        elif gtin_required:
            decision = "gtin_required"
        elif has_gtin:
            decision = "real_gtin_present"

        return {
            "available": bool(definitions),
            "category_id": str(item_payload.get("category_id") or "").strip() or None,
            "required_attributes": required_attributes,
            "missing_required_attributes": missing_required_attributes,
            "gtin_required": gtin_required,
            "empty_gtin_reason_required": empty_gtin_reason_required,
            "accepted_missing_gtin": accepted_missing_gtin,
            "decision": decision,
        }

    async def _get_conditional_preflight(
        self,
        client: httpx.AsyncClient,
        item_payload: dict[str, Any],
    ) -> dict[str, Any]:
        category_id = str(item_payload.get("category_id") or "").strip()
        if not category_id:
            return {
                "available": False,
                "category_id": None,
                "required_attributes": [],
                "missing_required_attributes": [],
                "gtin_required": False,
                "empty_gtin_reason_required": False,
                "accepted_missing_gtin": False,
                "decision": "unknown",
            }

        try:
            payload = await self._request_json(
                client,
                "POST",
                f"/categories/{category_id}/attributes/conditional",
                payload=item_payload,
            )
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, dict) else {}
            return {
                "available": False,
                "category_id": category_id,
                "required_attributes": [],
                "missing_required_attributes": [],
                "gtin_required": False,
                "empty_gtin_reason_required": False,
                "accepted_missing_gtin": False,
                "decision": "unknown",
                "error_summary": str(detail.get("summary") or "").strip() or None,
            }

        preflight = self._build_conditional_preflight(item_payload, payload)
        preflight["raw_response"] = payload if isinstance(payload, (dict, list)) else None
        return preflight

    @staticmethod
    def _conditional_requires_gtin(conditional_preflight: dict[str, Any] | None) -> bool:
        if not isinstance(conditional_preflight, dict):
            return False
        return bool(conditional_preflight.get("gtin_required"))

    def _build_catalog_search_queries(self, item_payload: dict[str, Any]) -> list[dict[str, str]]:
        title = str(item_payload.get("title") or "").strip()
        brand = self._extract_item_brand(item_payload)
        model = self._extract_item_model(item_payload)
        queries: list[dict[str, str]] = []

        if brand and model and not self._is_generic_brand_value(brand):
            queries.append(
                {
                    "strategy": "brand_model",
                    "query": f"{brand} {model}".strip(),
                }
            )
        if title:
            queries.append(
                {
                    "strategy": "title",
                    "query": title,
                }
            )

        deduped: list[dict[str, str]] = []
        seen_queries: set[str] = set()
        for entry in queries:
            query = str(entry.get("query") or "").strip()
            if not query:
                continue
            normalized_query = self._normalize_string_key(query)
            if normalized_query in seen_queries:
                continue
            seen_queries.add(normalized_query)
            deduped.append({"strategy": str(entry.get("strategy") or "query"), "query": query})
        return deduped

    @staticmethod
    def _catalog_product_attributes(product: dict[str, Any]) -> list[dict[str, Any]]:
        attributes = product.get("attributes")
        if not isinstance(attributes, list):
            return []
        return [attribute for attribute in attributes if isinstance(attribute, dict)]

    def _catalog_product_attribute_text(self, product: dict[str, Any], attribute_id: str) -> str:
        target = str(attribute_id or "").strip().upper()
        for attribute in self._catalog_product_attributes(product):
            current_id = str(attribute.get("id") or attribute.get("name") or "").strip().upper()
            if current_id != target:
                continue
            return str(
                attribute.get("value_name")
                or attribute.get("value")
                or attribute.get("value_id")
                or ""
            ).strip()
        return ""

    def _catalog_product_summary(self, product: dict[str, Any]) -> dict[str, Any]:
        children_ids = product.get("children_ids")
        if not isinstance(children_ids, list):
            children_ids = []
        return {
            "catalog_product_id": str(product.get("id") or "").strip() or None,
            "name": str(product.get("name") or "").strip() or None,
            "status": str(product.get("status") or "").strip() or None,
            "domain_id": str(product.get("domain_id") or "").strip() or None,
            "category_id": str(product.get("category_id") or "").strip() or None,
            "children_ids": [str(child_id).strip() for child_id in children_ids if str(child_id).strip()],
        }

    def _catalog_product_matches_item(
        self,
        product: dict[str, Any],
        item_payload: dict[str, Any],
        *,
        category_id: str,
        domain_id: str,
    ) -> bool:
        if str(product.get("status") or "").strip().lower() != "active":
            return False

        product_category_id = str(product.get("category_id") or "").strip()
        if category_id and product_category_id and product_category_id != category_id:
            return False

        product_domain_id = str(product.get("domain_id") or "").strip()
        if domain_id and product_domain_id and product_domain_id != domain_id:
            return False

        item_brand = self._extract_item_brand(item_payload)
        item_model = self._extract_item_model(item_payload)
        product_brand = self._catalog_product_attribute_text(product, "BRAND")
        product_model = self._catalog_product_attribute_text(product, "MODEL")
        normalized_product_name = self._normalize_string_key(str(product.get("name") or ""))
        normalized_title = self._normalize_string_key(str(item_payload.get("title") or ""))

        if item_brand and not self._is_generic_brand_value(item_brand):
            normalized_item_brand = self._normalize_string_key(item_brand)
            normalized_product_brand = self._normalize_string_key(product_brand)
            if normalized_product_brand:
                if normalized_product_brand != normalized_item_brand:
                    return False
            elif normalized_item_brand not in normalized_product_name:
                return False

        if item_model:
            normalized_item_model = self._normalize_string_key(item_model)
            normalized_product_model = self._normalize_string_key(product_model)
            if normalized_product_model:
                if normalized_product_model != normalized_item_model:
                    return False
            elif normalized_item_model not in normalized_product_name:
                return False

        if not item_brand and not item_model:
            if not normalized_title:
                return False
            if normalized_product_name not in normalized_title and normalized_title not in normalized_product_name:
                return False

        return True

    async def _get_catalog_product_detail(
        self,
        client: httpx.AsyncClient,
        product_id: str,
    ) -> dict[str, Any] | None:
        normalized_product_id = str(product_id or "").strip()
        if not normalized_product_id:
            return None
        payload = await self._get_json(client, f"/products/{normalized_product_id}")
        return payload if isinstance(payload, dict) else None

    async def _resolve_catalog_product_match(
        self,
        client: httpx.AsyncClient,
        candidate: dict[str, Any],
        item_payload: dict[str, Any],
        *,
        category_id: str,
        domain_id: str,
    ) -> dict[str, Any] | None:
        candidate_id = str(candidate.get("id") or "").strip()
        if not candidate_id:
            return None

        detail = await self._get_catalog_product_detail(client, candidate_id)
        if not isinstance(detail, dict):
            detail = dict(candidate)

        if self._catalog_product_matches_item(
            detail,
            item_payload,
            category_id=category_id,
            domain_id=domain_id,
        ):
            children_ids = detail.get("children_ids")
            if not isinstance(children_ids, list) or not children_ids:
                return detail
            candidate_children = [str(child_id).strip() for child_id in children_ids if str(child_id).strip()]
            if not candidate_children or len(candidate_children) > 10:
                return None
            matched_children: list[dict[str, Any]] = []
            for child_id in candidate_children:
                child_detail = await self._get_catalog_product_detail(client, child_id)
                if not isinstance(child_detail, dict):
                    continue
                if self._catalog_product_matches_item(
                    child_detail,
                    item_payload,
                    category_id=category_id,
                    domain_id=domain_id,
                ):
                    matched_children.append(child_detail)
            if len(matched_children) == 1:
                return matched_children[0]
            return None

        return None

    async def _lookup_catalog_candidate(
        self,
        client: httpx.AsyncClient,
        item_payload: dict[str, Any],
    ) -> dict[str, Any]:
        category_id = str(item_payload.get("category_id") or "").strip()
        category_detail = await self._get_category_detail(client, category_id)
        domain_id = str(category_detail.get("domain_id") or item_payload.get("domain_id") or "").strip()
        site_id = self._site_id_for_item(item_payload)
        queries = self._build_catalog_search_queries(item_payload)

        if not queries:
            return {
                "attempted": False,
                "matched": False,
                "site_id": site_id,
                "queries_tried": [],
                "reason": "No reliable brand/model/title query was available for conservative catalog matching.",
            }

        lookup: dict[str, Any] = {
            "attempted": True,
            "matched": False,
            "site_id": site_id,
            "queries_tried": [],
            "reason": "No safe active catalog product matched the category, domain, and product identity.",
        }
        for query_entry in queries:
            query = str(query_entry.get("query") or "").strip()
            strategy = str(query_entry.get("strategy") or "query").strip() or "query"
            lookup["queries_tried"].append({"strategy": strategy, "query": query})
            params = urlencode(
                {
                    "status": "active",
                    "site_id": site_id,
                    "q": query,
                    "limit": 5,
                }
            )
            payload = await self._get_json(client, f"/products/search?{params}")
            results = payload.get("results") if isinstance(payload, dict) else None
            if not isinstance(results, list):
                continue
            for candidate in results:
                if not isinstance(candidate, dict):
                    continue
                resolved = await self._resolve_catalog_product_match(
                    client,
                    candidate,
                    item_payload,
                    category_id=category_id,
                    domain_id=domain_id,
                )
                if not isinstance(resolved, dict):
                    continue
                summary = self._catalog_product_summary(resolved)
                summary.update(
                    {
                        "attempted": True,
                        "matched": True,
                        "site_id": site_id,
                        "query": query,
                        "query_strategy": strategy,
                    }
                )
                return summary
        return lookup

    def _normalize_attribute_entry(
        self,
        attribute: dict[str, Any],
        definition_by_id: dict[str, dict[str, Any]],
    ) -> tuple[dict[str, Any], bool]:
        attribute_id = str(attribute.get("id") or "").strip().upper()
        definition = definition_by_id.get(attribute_id)
        if not definition:
            return attribute, False

        options = definition.get("values")
        if not isinstance(options, list) or not options:
            return attribute, False

        matched_option = self._match_attribute_option(
            attribute.get("value_id")
            or attribute.get("value_name")
            or attribute.get("value"),
            [option for option in options if isinstance(option, dict)],
        )
        if not matched_option:
            return attribute, False

        normalized_attribute = dict(attribute)
        option_id = str(matched_option.get("id") or "").strip()
        option_name = str(matched_option.get("name") or "").strip()
        changed = False

        if option_id and normalized_attribute.get("value_id") != option_id:
            normalized_attribute["value_id"] = option_id
            changed = True
        if option_name and normalized_attribute.get("value_name") != option_name:
            normalized_attribute["value_name"] = option_name
            changed = True
        if normalized_attribute.get("value") not in (None, "", option_name):
            normalized_attribute["value"] = option_name
            changed = True

        return normalized_attribute, changed

    def _normalize_attribute_list(
        self,
        attributes: Any,
        definition_by_id: dict[str, dict[str, Any]],
    ) -> tuple[list[Any], bool]:
        if not isinstance(attributes, list):
            return [], False

        normalized_attributes: list[Any] = []
        changed = False
        for attribute in attributes:
            if not isinstance(attribute, dict):
                normalized_attributes.append(attribute)
                continue
            normalized_attribute, attribute_changed = self._normalize_attribute_entry(
                attribute,
                definition_by_id,
            )
            normalized_attributes.append(normalized_attribute)
            changed = changed or attribute_changed

        return normalized_attributes, changed

    def _is_gtin_attribute_definition(self, definition: dict[str, Any]) -> bool:
        attribute_id = self._normalize_string_key(str(definition.get("id") or ""))
        attribute_name = self._normalize_string_key(str(definition.get("name") or ""))
        if attribute_id == "empty_gtin_reason":
            return False
        gtin_tokens = ("gtin", "ean", "upc", "isbn", "jan")
        return any(token in attribute_id or token in attribute_name for token in gtin_tokens)

    def _item_has_attribute_value(self, item_payload: dict[str, Any], attribute_id: str) -> bool:
        target = str(attribute_id or "").strip().upper()
        if not target:
            return False

        def has_value(attributes: Any) -> bool:
            if not isinstance(attributes, list):
                return False
            for attribute in attributes:
                if not isinstance(attribute, dict):
                    continue
                current_id = str(attribute.get("id") or attribute.get("name") or "").strip().upper()
                if current_id != target:
                    continue
                if self._attribute_has_value(attribute):
                    return True
            return False

        if has_value(item_payload.get("attributes")):
            return True

        variations = item_payload.get("variations")
        if isinstance(variations, list):
            for variation in variations:
                if not isinstance(variation, dict):
                    continue
                if has_value(variation.get("attributes")) or has_value(variation.get("attribute_combinations")):
                    return True
        return False

    def _remove_attribute_from_item(self, item_payload: dict[str, Any], attribute_id: str) -> bool:
        target = str(attribute_id or "").strip().upper()
        if not target:
            return False

        changed = False

        def filter_attributes(attributes: Any) -> tuple[list[Any] | Any, bool]:
            if not isinstance(attributes, list):
                return attributes, False
            filtered = []
            removed = False
            for attribute in attributes:
                if not isinstance(attribute, dict):
                    filtered.append(attribute)
                    continue
                current_id = str(attribute.get("id") or attribute.get("name") or "").strip().upper()
                if current_id == target:
                    removed = True
                    continue
                filtered.append(attribute)
            return filtered, removed

        filtered_attributes, removed = filter_attributes(item_payload.get("attributes"))
        if removed:
            item_payload["attributes"] = filtered_attributes
            changed = True

        variations = item_payload.get("variations")
        if isinstance(variations, list):
            normalized_variations: list[Any] = []
            for variation in variations:
                if not isinstance(variation, dict):
                    normalized_variations.append(variation)
                    continue
                normalized_variation = dict(variation)
                for key in ("attributes", "attribute_combinations"):
                    filtered, key_removed = filter_attributes(normalized_variation.get(key))
                    if key_removed:
                        normalized_variation[key] = filtered
                        changed = True
                normalized_variations.append(normalized_variation)
            if changed:
                item_payload["variations"] = normalized_variations

        return changed

    @staticmethod
    def _attribute_option_label(option: dict[str, Any]) -> str:
        return str(option.get("name") or option.get("id") or "").strip()

    def _upsert_attribute_entry(self, item_payload: dict[str, Any], attribute_entry: dict[str, Any]) -> bool:
        attributes = item_payload.get("attributes")
        if not isinstance(attributes, list):
            attributes = []
            item_payload["attributes"] = attributes

        attribute_id = str(attribute_entry.get("id") or "").strip().upper()
        if not attribute_id:
            return False

        for attribute in attributes:
            if not isinstance(attribute, dict):
                continue
            current_id = str(attribute.get("id") or attribute.get("name") or "").strip().upper()
            if current_id != attribute_id:
                continue
            changed = False
            for key, value in attribute_entry.items():
                if attribute.get(key) != value:
                    attribute[key] = value
                    changed = True
            return changed

        attributes.append(dict(attribute_entry))
        return True

    @staticmethod
    def _attribute_entry_text(attribute: dict[str, Any]) -> str:
        return str(
            attribute.get("value_name")
            or attribute.get("value")
            or attribute.get("value_id")
            or ""
        ).strip()

    def _top_level_attribute_entry(
        self,
        item_payload: dict[str, Any],
        attribute_id: str,
    ) -> dict[str, Any] | None:
        target = str(attribute_id or "").strip().upper()
        attributes = item_payload.get("attributes")
        if not target or not isinstance(attributes, list):
            return None
        for attribute in attributes:
            if not isinstance(attribute, dict):
                continue
            current_id = str(attribute.get("id") or attribute.get("name") or "").strip().upper()
            if current_id == target:
                return attribute
        return None

    def _remove_empty_attribute_entries(
        self,
        item_payload: dict[str, Any],
        attribute_ids: set[str],
    ) -> bool:
        targets = {
            str(attribute_id).strip().upper()
            for attribute_id in attribute_ids
            if str(attribute_id).strip()
        }
        if not targets:
            return False

        changed = False

        def filter_attributes(attributes: Any) -> tuple[list[Any] | Any, bool]:
            if not isinstance(attributes, list):
                return attributes, False
            filtered: list[Any] = []
            removed = False
            for attribute in attributes:
                if not isinstance(attribute, dict):
                    filtered.append(attribute)
                    continue
                current_id = str(attribute.get("id") or attribute.get("name") or "").strip().upper()
                if current_id in targets and not self._attribute_has_value(attribute):
                    removed = True
                    continue
                filtered.append(attribute)
            return filtered, removed

        filtered_attributes, removed = filter_attributes(item_payload.get("attributes"))
        if removed:
            item_payload["attributes"] = filtered_attributes
            changed = True

        variations = item_payload.get("variations")
        if isinstance(variations, list):
            normalized_variations: list[Any] = []
            variations_changed = False
            for variation in variations:
                if not isinstance(variation, dict):
                    normalized_variations.append(variation)
                    continue
                normalized_variation = dict(variation)
                variation_changed = False
                for key in ("attributes", "attribute_combinations"):
                    filtered, key_removed = filter_attributes(normalized_variation.get(key))
                    if key_removed:
                        normalized_variation[key] = filtered
                        variation_changed = True
                normalized_variations.append(normalized_variation)
                variations_changed = variations_changed or variation_changed
            if variations_changed:
                item_payload["variations"] = normalized_variations
                changed = True

        return changed

    def _pop_helper_text_value(
        self,
        item_payload: dict[str, Any],
        helper_keys: tuple[str, ...],
    ) -> str:
        candidate = ""
        for helper_key in helper_keys:
            if helper_key not in item_payload:
                continue
            raw_value = item_payload.pop(helper_key)
            if raw_value is None:
                continue
            text_value = str(raw_value).strip()
            if text_value and not candidate:
                candidate = text_value
        return candidate

    def _resolve_gtin_attribute_id(
        self,
        definition_by_id: dict[str, dict[str, Any]],
    ) -> str:
        for preferred_id in ("GTIN", "EAN", "UPC", "JAN", "ISBN"):
            definition = definition_by_id.get(preferred_id)
            if isinstance(definition, dict) and self._is_gtin_attribute_definition(definition):
                return preferred_id

        for attribute_id, definition in definition_by_id.items():
            if self._is_gtin_attribute_definition(definition):
                return attribute_id

        return "GTIN"

    def _normalize_empty_gtin_reason_value_id(
        self,
        raw_value: Any,
        definition: dict[str, Any] | None,
    ) -> str | None:
        text_value = str(raw_value or "").strip()
        if not text_value:
            return None

        normalized_alias = self._normalize_string_key(
            text_value.replace("_", " ").replace("-", " ")
        )
        reason_key = self._empty_gtin_reason_alias_to_key.get(normalized_alias)
        if reason_key:
            matched_option = self._match_empty_gtin_reason_option_by_reason_key(reason_key, definition)
            if isinstance(matched_option, dict):
                option_id = str(matched_option.get("id") or "").strip()
                if option_id:
                    return option_id
            return self._empty_gtin_reason_value_ids[reason_key]

        option = self._match_attribute_option(
            text_value,
            [
                candidate
                for candidate in (definition or {}).get("values") or []
                if isinstance(candidate, dict)
            ],
        )
        if isinstance(option, dict):
            option_id = str(option.get("id") or "").strip()
            if option_id:
                return option_id

        digits_only = "".join(char for char in text_value if char.isdigit())
        if digits_only:
            return digits_only

        return None

    def _match_empty_gtin_reason_option_by_reason_key(
        self,
        reason_key: str,
        definition: dict[str, Any] | None,
    ) -> dict[str, Any] | None:
        options = [
            candidate
            for candidate in (definition or {}).get("values") or []
            if isinstance(candidate, dict)
        ]
        if not options:
            return None

        preferred_id = str(self._empty_gtin_reason_value_ids.get(reason_key) or "").strip()
        if preferred_id:
            preferred = next(
                (
                    option
                    for option in options
                    if str(option.get("id") or "").strip() == preferred_id
                ),
                None,
            )
            if isinstance(preferred, dict):
                return preferred

        keywords = self._empty_gtin_reason_semantic_keywords.get(reason_key) or ()
        if not keywords:
            return None

        ranked_matches: list[tuple[int, dict[str, Any]]] = []
        for option in options:
            option_name = self._normalize_string_key(str(option.get("name") or ""))
            if not option_name:
                continue
            score = 0
            for keyword in keywords:
                normalized_keyword = self._normalize_string_key(keyword)
                if normalized_keyword and normalized_keyword in option_name:
                    score += max(1, len(normalized_keyword.split()))
            if score > 0:
                ranked_matches.append((score, option))

        if not ranked_matches:
            return None

        ranked_matches.sort(
            key=lambda value: (
                value[0],
                len(str(value[1].get("name") or "")),
            ),
            reverse=True,
        )
        best_score = ranked_matches[0][0]
        best_matches = [option for score, option in ranked_matches if score == best_score]
        if len(best_matches) == 1:
            return best_matches[0]
        return None

    def _resolve_empty_gtin_reason_entry(
        self,
        item_payload: dict[str, Any],
        definition_by_id: dict[str, dict[str, Any]],
        explicit_reason: str = "",
    ) -> dict[str, Any]:
        definition = definition_by_id.get("EMPTY_GTIN_REASON")
        existing_reason = self._top_level_attribute_entry(item_payload, "EMPTY_GTIN_REASON")
        requested_value = explicit_reason or self._attribute_entry_text(existing_reason or {})
        value_id = self._normalize_empty_gtin_reason_value_id(requested_value, definition)
        if not value_id:
            fallback_option = self._match_empty_gtin_reason_option_by_reason_key(
                "sem_codigo_de_barras",
                definition,
            )
            if isinstance(fallback_option, dict):
                value_id = str(fallback_option.get("id") or "").strip()
            if not value_id:
                value_id = self._empty_gtin_reason_value_ids["sem_codigo_de_barras"]

        attribute_entry: dict[str, Any] = {
            "id": "EMPTY_GTIN_REASON",
            "value_id": value_id,
        }
        if isinstance(definition, dict):
            option = next(
                (
                    candidate
                    for candidate in definition.get("values") or []
                    if isinstance(candidate, dict) and str(candidate.get("id") or "").strip() == value_id
                ),
                None,
            )
            option_name = self._attribute_option_label(option) if isinstance(option, dict) else ""
            if option_name:
                attribute_entry["value_name"] = option_name
        return attribute_entry

    def _is_generic_brand_value(self, brand_value: Any) -> bool:
        normalized_brand = self._normalize_string_key(
            str(brand_value or "").replace("_", " ").replace("-", " ")
        )
        return bool(normalized_brand and normalized_brand in self._generic_brand_aliases)

    def _apply_brand_defaults(
        self,
        item_payload: dict[str, Any],
        definition_by_id: dict[str, dict[str, Any]],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        normalized_item = deepcopy(item_payload)
        brand_definition = definition_by_id.get("BRAND")
        explicit_brand = self._pop_helper_text_value(
            normalized_item,
            self._brand_helper_keys,
        )
        brand_entry = self._top_level_attribute_entry(normalized_item, "BRAND")
        current_brand = explicit_brand or self._attribute_entry_text(brand_entry or {})
        metadata = {
            "brand_placeholder_applied": False,
            "brand_value_name": None,
        }

        if current_brand and not self._is_generic_brand_value(current_brand):
            if explicit_brand and not brand_entry:
                self._upsert_attribute_entry(
                    normalized_item,
                    {"id": "BRAND", "value_name": current_brand},
                )
            metadata["brand_value_name"] = current_brand
            return normalized_item, metadata

        tags = brand_definition.get("tags") if isinstance(brand_definition, dict) else {}
        title_candidate = self._title_brand_candidate(str(normalized_item.get("title") or ""))
        should_apply_placeholder = bool(current_brand) or (
            isinstance(tags, dict)
            and bool(tags.get("required") or tags.get("conditional_required"))
            and not title_candidate
        )
        if not should_apply_placeholder:
            return normalized_item, metadata

        # For generic or unbranded products, Mercado Livre accepts a placeholder
        # BRAND more safely than an empty required brand attribute.
        metadata["brand_placeholder_applied"] = self._upsert_attribute_entry(
            normalized_item,
            {"id": "BRAND", "value_name": "Sem marca"},
        )
        metadata["brand_value_name"] = "Sem marca"
        return normalized_item, metadata

    def _apply_gtin_defaults(
        self,
        item_payload: dict[str, Any],
        definition_by_id: dict[str, dict[str, Any]],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        normalized_item = deepcopy(item_payload)
        gtin_attribute_ids = [
            attribute_id
            for attribute_id, definition in definition_by_id.items()
            if self._is_gtin_attribute_definition(definition)
        ]
        gtin_attribute_id_set = set(gtin_attribute_ids)
        gtin_attribute_id_set.add("EMPTY_GTIN_REASON")
        removed_empty_identifier_fields = self._remove_empty_attribute_entries(
            normalized_item,
            gtin_attribute_id_set,
        )
        explicit_empty_gtin_reason = self._pop_helper_text_value(
            normalized_item,
            self._empty_gtin_reason_helper_keys,
        )
        had_empty_gtin_reason = self._item_has_attribute_value(normalized_item, "EMPTY_GTIN_REASON")
        top_level_gtin_value = self._pop_helper_text_value(
            normalized_item,
            self._top_level_gtin_helper_keys,
        )
        if top_level_gtin_value and not any(
            self._item_has_attribute_value(normalized_item, attribute_id)
            for attribute_id in gtin_attribute_ids
        ):
            # Mercado Livre expects GTIN-like values inside attributes. Raw helper
            # fields such as "gtin"/"ean"/"upc" are stripped before POST /items.
            self._upsert_attribute_entry(
                normalized_item,
                {
                    "id": self._resolve_gtin_attribute_id(definition_by_id),
                    "value_name": top_level_gtin_value,
                },
            )
        has_gtin = any(
            self._item_has_attribute_value(normalized_item, attribute_id)
            for attribute_id in gtin_attribute_ids
        )
        metadata = {
            "has_gtin": has_gtin,
            "empty_gtin_reason_applied": False,
            "empty_gtin_reason_removed": False,
            "empty_gtin_reason_value_name": None,
            "empty_gtin_reason_value_id": None,
            "gtin_reason_conflict_resolved": False,
            "removed_empty_identifier_fields": removed_empty_identifier_fields,
        }

        if has_gtin:
            # Mercado Livre rejects payloads that send both a real GTIN and
            # EMPTY_GTIN_REASON. Keep the GTIN and drop the reason.
            metadata["empty_gtin_reason_removed"] = self._remove_attribute_from_item(
                normalized_item,
                "EMPTY_GTIN_REASON",
            )
            metadata["gtin_reason_conflict_resolved"] = bool(
                explicit_empty_gtin_reason
                or had_empty_gtin_reason
                or metadata["empty_gtin_reason_removed"]
            )
            return normalized_item, metadata

        attribute_entry = self._resolve_empty_gtin_reason_entry(
            normalized_item,
            definition_by_id,
            explicit_reason=explicit_empty_gtin_reason,
        )
        metadata["empty_gtin_reason_applied"] = self._upsert_attribute_entry(
            normalized_item,
            attribute_entry,
        )
        metadata["empty_gtin_reason_value_name"] = str(
            attribute_entry.get("value_name") or ""
        ).strip() or None
        metadata["empty_gtin_reason_value_id"] = str(
            attribute_entry.get("value_id") or ""
        ).strip() or None
        return normalized_item, metadata

    @staticmethod
    def _attribute_has_value(attribute: dict[str, Any]) -> bool:
        if attribute.get("value_id") or attribute.get("value_name") or attribute.get("value"):
            return True

        values = attribute.get("values")
        if isinstance(values, list):
            for value in values:
                if not isinstance(value, dict):
                    continue
                if value.get("id") or value.get("name") or value.get("value"):
                    return True

        value_struct = attribute.get("value_struct")
        if isinstance(value_struct, dict) and any(value_struct.values()):
            return True

        return False

    def _item_attribute_ids(self, item_payload: dict[str, Any]) -> set[str]:
        attribute_ids: set[str] = set()

        def collect(attributes: Any) -> None:
            if not isinstance(attributes, list):
                return
            for attribute in attributes:
                if not isinstance(attribute, dict):
                    continue
                attribute_id = str(attribute.get("id") or attribute.get("name") or "").strip().upper()
                if not attribute_id or not self._attribute_has_value(attribute):
                    continue
                attribute_ids.add(attribute_id)

        collect(item_payload.get("attributes"))
        variations = item_payload.get("variations")
        if isinstance(variations, list):
            for variation in variations:
                if not isinstance(variation, dict):
                    continue
                collect(variation.get("attributes"))
                collect(variation.get("attribute_combinations"))

        return attribute_ids

    @staticmethod
    def _summarize_attribute_definition(definition: dict[str, Any]) -> dict[str, Any]:
        sample_values = []
        values = definition.get("values")
        if isinstance(values, list):
            for value in values:
                if not isinstance(value, dict):
                    continue
                label = str(value.get("name") or value.get("id") or "").strip()
                if label:
                    sample_values.append(label)
                if len(sample_values) >= 5:
                    break

        tags = definition.get("tags") if isinstance(definition.get("tags"), dict) else {}
        return {
            "id": str(definition.get("id") or "").strip(),
            "name": str(definition.get("name") or "").strip(),
            "value_type": str(definition.get("value_type") or "").strip() or None,
            "attribute_group_name": str(definition.get("attribute_group_name") or "").strip() or None,
            "required": bool(tags.get("required")),
            "conditional_required": bool(tags.get("conditional_required")),
            "sample_values": sample_values,
        }

    def _audit_attribute_requirements(
        self,
        item_payload: dict[str, Any],
        attribute_definitions: list[dict[str, Any]],
    ) -> dict[str, Any]:
        present_attribute_ids = self._item_attribute_ids(item_payload)
        required_attributes: list[dict[str, Any]] = []
        conditional_required_attributes: list[dict[str, Any]] = []
        missing_required_attributes: list[dict[str, Any]] = []
        missing_conditional_required_attributes: list[dict[str, Any]] = []

        for definition in attribute_definitions:
            if not isinstance(definition, dict):
                continue
            tags = definition.get("tags")
            if not isinstance(tags, dict):
                continue

            attribute_id = str(definition.get("id") or "").strip().upper()
            if not attribute_id:
                continue

            summary = self._summarize_attribute_definition(definition)
            if tags.get("required"):
                required_attributes.append(summary)
                if attribute_id not in present_attribute_ids:
                    missing_required_attributes.append(summary)
                continue

            if tags.get("conditional_required"):
                conditional_required_attributes.append(summary)
                if attribute_id not in present_attribute_ids:
                    missing_conditional_required_attributes.append(summary)

        return {
            "category_id": str(item_payload.get("category_id") or "").strip() or None,
            "required_attributes": required_attributes,
            "conditional_required_attributes": conditional_required_attributes,
            "missing_required_attributes": missing_required_attributes,
            "missing_conditional_required_attributes": missing_conditional_required_attributes,
        }

    async def _normalize_item_payload(
        self,
        client: httpx.AsyncClient,
        item_payload: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        normalized_item = deepcopy(item_payload)
        category_id = str(normalized_item.get("category_id") or "").strip()
        if not category_id:
            normalized_item, gtin_metadata = self._apply_gtin_defaults(normalized_item, {})
            normalized_item, brand_metadata = self._apply_brand_defaults(normalized_item, {})
            return normalized_item, {**gtin_metadata, **brand_metadata}

        attribute_definitions = await self._get_category_attributes(client, category_id)
        if not attribute_definitions:
            normalized_item, gtin_metadata = self._apply_gtin_defaults(normalized_item, {})
            normalized_item, brand_metadata = self._apply_brand_defaults(normalized_item, {})
            return normalized_item, {**gtin_metadata, **brand_metadata}

        definition_by_id = {
            str(definition.get("id") or "").strip().upper(): definition
            for definition in attribute_definitions
            if isinstance(definition, dict) and str(definition.get("id") or "").strip()
        }

        normalized_attributes, attributes_changed = self._normalize_attribute_list(
            normalized_item.get("attributes"),
            definition_by_id,
        )
        if attributes_changed:
            normalized_item["attributes"] = normalized_attributes

        variations = normalized_item.get("variations")
        if isinstance(variations, list):
            normalized_variations: list[Any] = []
            variations_changed = False
            for variation in variations:
                if not isinstance(variation, dict):
                    normalized_variations.append(variation)
                    continue

                normalized_variation = dict(variation)
                variation_changed = False
                for key in ("attributes", "attribute_combinations"):
                    normalized_list, list_changed = self._normalize_attribute_list(
                        normalized_variation.get(key),
                        definition_by_id,
                    )
                    if list_changed:
                        normalized_variation[key] = normalized_list
                        variation_changed = True

                normalized_variations.append(normalized_variation)
                variations_changed = variations_changed or variation_changed

            if variations_changed:
                normalized_item["variations"] = normalized_variations

        normalized_item, gtin_metadata = self._apply_gtin_defaults(
            normalized_item,
            definition_by_id,
        )
        normalized_item, brand_metadata = self._apply_brand_defaults(
            normalized_item,
            definition_by_id,
        )
        return normalized_item, {**gtin_metadata, **brand_metadata}

    def _build_gtin_decision_chain(
        self,
        *,
        gtin_metadata: dict[str, Any],
        conditional_preflight: dict[str, Any],
        catalog_lookup: dict[str, Any],
    ) -> list[dict[str, str]]:
        chain: list[dict[str, str]] = []
        if gtin_metadata.get("has_gtin"):
            chain.append(
                {
                    "label": "Real GTIN already present",
                    "status": "ok",
                    "detail": "The payload already includes a real GTIN/EAN, so EMPTY_GTIN_REASON is not needed.",
                }
            )
            return chain

        if gtin_metadata.get("empty_gtin_reason_value_name") or gtin_metadata.get("empty_gtin_reason_value_id"):
            reason_label = self._format_empty_gtin_reason_for_display(
                value_name=gtin_metadata.get("empty_gtin_reason_value_name"),
                value_id=gtin_metadata.get("empty_gtin_reason_value_id"),
            )
            chain.append(
                {
                    "label": "Reason applied",
                    "status": "ok",
                    "detail": (
                        "The payload is currently using the Mercado Livre missing-GTIN reason "
                        f"{reason_label} because no GTIN/EAN was provided."
                    ),
                }
            )

        if conditional_preflight.get("available"):
            if conditional_preflight.get("accepted_missing_gtin"):
                chain.append(
                    {
                        "label": "Reason accepted",
                        "status": "ok",
                        "detail": "Mercado Livre conditional validation did not request a real GTIN for this exact payload context.",
                    }
                )
            elif conditional_preflight.get("gtin_required"):
                chain.append(
                    {
                        "label": "Conditional validation requires GTIN",
                        "status": "warn",
                        "detail": "Mercado Livre conditional validation still requested a real GTIN/EAN for this payload.",
                    }
                )
        elif conditional_preflight.get("error_summary"):
            chain.append(
                {
                    "label": "Conditional validation unavailable",
                    "status": "warn",
                    "detail": str(conditional_preflight.get("error_summary") or "").strip()
                    or "Mercado Livre conditional validation could not be read for this payload.",
                }
            )

        if catalog_lookup.get("attempted"):
            if catalog_lookup.get("matched") and catalog_lookup.get("catalog_product_id"):
                chain.append(
                    {
                        "label": "Catalog candidate found",
                        "status": "ok",
                        "detail": (
                            f"Attached catalog_product_id {catalog_lookup.get('catalog_product_id')} "
                            "because the catalog candidate matched the item conservatively."
                        ),
                    }
                )
            else:
                chain.append(
                    {
                        "label": "Catalog lookup found no safe match",
                        "status": "warn",
                        "detail": str(catalog_lookup.get("reason") or "").strip()
                        or "No active, category-compatible, sufficiently specific catalog product was found.",
                    }
                )
        return chain

    async def _prepare_gtin_decision_context(
        self,
        client: httpx.AsyncClient,
        item_payload: dict[str, Any],
        *,
        allow_catalog_lookup: bool = True,
    ) -> dict[str, Any]:
        normalized_item, gtin_metadata = await self._normalize_item_payload(client, item_payload)
        category_id = str(normalized_item.get("category_id") or "").strip()
        attribute_definitions = await self._get_category_attributes(client, category_id)
        preflight = self._audit_attribute_requirements(normalized_item, attribute_definitions)
        learning_signals = self.learning_service.get_learning_signals(
            marketplace=self.marketplace_name,
            item=normalized_item,
        )
        conditional_preflight = await self._get_conditional_preflight(client, normalized_item)
        catalog_lookup: dict[str, Any] = {
            "attempted": False,
            "matched": False,
            "queries_tried": [],
        }

        if (
            allow_catalog_lookup
            and not gtin_metadata.get("has_gtin")
            and self._conditional_requires_gtin(conditional_preflight)
        ):
            catalog_lookup = await self._lookup_catalog_candidate(client, normalized_item)
            if catalog_lookup.get("matched") and catalog_lookup.get("catalog_product_id"):
                normalized_item["catalog_product_id"] = catalog_lookup.get("catalog_product_id")
                catalog_lookup["attached_to_payload"] = True
            else:
                catalog_lookup["attached_to_payload"] = False

        gtin_related_attributes = self._summarize_gtin_related_attributes(attribute_definitions)
        gtin_analysis = self._classify_gtin_scan_result(
            item_payload=normalized_item,
            preflight=preflight,
            conditional_preflight=conditional_preflight,
            catalog_lookup=catalog_lookup,
            gtin_metadata=gtin_metadata,
            gtin_related_attributes=gtin_related_attributes,
            learning_signals=learning_signals,
        )
        return {
            "normalized_item": normalized_item,
            "gtin": gtin_metadata,
            "preflight": preflight,
            "conditional_preflight": conditional_preflight,
            "catalog_lookup": catalog_lookup,
            "learning_signals": learning_signals,
            "gtin_analysis": gtin_analysis,
            "attribute_definitions": attribute_definitions,
        }

    async def inspect_item_requirements(
        self,
        item_payload: dict[str, Any],
    ) -> dict[str, Any]:
        async with httpx.AsyncClient(
            base_url=self.settings.mercadolivre_api_base,
            timeout=self.settings.request_timeout_seconds,
            headers=self._headers(),
        ) as client:
            context = await self._prepare_gtin_decision_context(client, item_payload)
        return {
            "normalized_item": context["normalized_item"],
            "preflight": context["preflight"],
            "conditional_preflight": context["conditional_preflight"],
            "catalog_lookup": context["catalog_lookup"],
            "gtin_decision_source": context["gtin_analysis"].get("gtin_decision_source"),
            "gtin": context["gtin"],
            "gtin_analysis": context["gtin_analysis"],
        }

    def _summarize_gtin_related_attributes(
        self,
        attribute_definitions: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        related: list[dict[str, Any]] = []
        for definition in attribute_definitions:
            if not isinstance(definition, dict):
                continue
            attribute_id = str(definition.get("id") or "").strip().upper()
            if attribute_id == "EMPTY_GTIN_REASON" or self._is_gtin_attribute_definition(definition):
                related.append(self._summarize_attribute_definition(definition))
        return related

    @staticmethod
    def _attribute_labels(attributes: list[dict[str, Any]]) -> list[str]:
        labels: list[str] = []
        for attribute in attributes:
            if not isinstance(attribute, dict):
                continue
            label = str(attribute.get("name") or attribute.get("id") or "").strip()
            if label:
                labels.append(label)
        return labels

    def _classify_gtin_scan_result(
        self,
        *,
        item_payload: dict[str, Any],
        preflight: dict[str, Any],
        conditional_preflight: dict[str, Any],
        catalog_lookup: dict[str, Any],
        gtin_metadata: dict[str, Any],
        gtin_related_attributes: list[dict[str, Any]],
        learning_signals: dict[str, Any],
    ) -> dict[str, Any]:
        title = str(item_payload.get("title") or "Untitled listing").strip() or "Untitled listing"
        listing_id = str(item_payload.get("id") or "").strip() or None
        category_id = str(item_payload.get("category_id") or "").strip() or None
        has_gtin = bool(gtin_metadata.get("has_gtin"))
        has_empty_gtin_reason = self._item_has_attribute_value(item_payload, "EMPTY_GTIN_REASON")
        requires_real_gtin = bool(learning_signals.get("requires_real_gtin"))
        conditional_available = bool(conditional_preflight.get("available"))
        conditional_accepts_reason = bool(conditional_preflight.get("accepted_missing_gtin"))
        conditional_requires_gtin = bool(conditional_preflight.get("gtin_required"))
        catalog_matched = bool(catalog_lookup.get("matched") and catalog_lookup.get("catalog_product_id"))

        required_attributes = [
            attribute
            for attribute in preflight.get("required_attributes") or []
            if isinstance(attribute, dict)
        ]
        conditional_attributes = [
            attribute
            for attribute in preflight.get("conditional_required_attributes") or []
            if isinstance(attribute, dict)
        ]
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

        gtin_related_ids = {
            str(attribute.get("id") or "").strip().upper()
            for attribute in gtin_related_attributes
            if str(attribute.get("id") or "").strip()
        }
        gtin_missing_required = any(
            str(attribute.get("id") or "").strip().upper() in gtin_related_ids
            for attribute in missing_required
        )
        gtin_missing_conditional = any(
            str(attribute.get("id") or "").strip().upper() in gtin_related_ids
            for attribute in missing_conditional
        )

        hints: list[str] = []
        gtin_decision_source = "review_needed"
        if has_gtin:
            status = "gtin_present"
            summary = "This listing already has a real GTIN/EAN in the payload."
            recommended_action = "Keep the real GTIN and do not send EMPTY_GTIN_REASON."
            gtin_decision_source = "real_gtin"
        elif catalog_matched:
            status = "catalog_candidate_found"
            summary = "Mercado Livre still asked for GTIN, but a compatible active catalog product was found for this item."
            recommended_action = "Validate or publish with the attached catalog_product_id and preserve the exact matched product identity."
            gtin_decision_source = "catalog_lookup"
        elif conditional_available and conditional_accepts_reason:
            status = "try_without_gtin"
            summary = "Mercado Livre conditional validation accepted the current payload without a real GTIN/EAN."
            recommended_action = "Validate first, then publish with EMPTY_GTIN_REASON only if the final validator still accepts this context."
            gtin_decision_source = "conditional_validation"
        elif conditional_available and conditional_requires_gtin:
            status = "real_gtin_required"
            summary = "Mercado Livre conditional validation already indicates that this payload still needs a real GTIN/EAN or a safe catalog match."
            recommended_action = "Find the real GTIN/EAN or attach an exact catalog product match before trying to publish again."
            gtin_decision_source = "conditional_validation"
        elif requires_real_gtin or gtin_missing_required:
            status = "real_gtin_required"
            summary = "Previous Mercado Livre validation for a matching category, brand, and model already indicated that this item needs a real GTIN/EAN."
            recommended_action = "Find the real GTIN/EAN before trying to publish again."
            gtin_decision_source = "learned_history"
        elif not gtin_related_attributes:
            status = "try_without_gtin"
            summary = "The category metadata does not expose GTIN-related attributes for this item."
            recommended_action = "You can try publishing without GTIN, but validate first because marketplace rules can change."
            gtin_decision_source = "category_metadata"
        elif has_empty_gtin_reason and not gtin_missing_required:
            status = "try_without_gtin"
            summary = "The item currently uses EMPTY_GTIN_REASON instead of a real GTIN/EAN."
            recommended_action = "Validate before publish. This category may accept EMPTY_GTIN_REASON, but it is not guaranteed."
            gtin_decision_source = "category_metadata"
        else:
            status = "review_needed"
            summary = "This listing still needs a GTIN review before publish."
            recommended_action = "Run validation on the publish payload and be ready to add a real GTIN/EAN."
            gtin_decision_source = "review_needed"

        if gtin_missing_conditional and status != "real_gtin_required":
            if has_empty_gtin_reason:
                hints.append(
                    "This category keeps GTIN conditional-required. EMPTY_GTIN_REASON only works when Mercado Livre accepts missing GTIN for this exact product context, so validation may still require a real GTIN/EAN."
                )
            else:
                hints.append(
                    "This category keeps GTIN conditional-required, so Mercado Livre may still require a real GTIN/EAN during validation."
                )
        elif has_empty_gtin_reason and status != "gtin_present":
            hints.append(
                "EMPTY_GTIN_REASON only works when Mercado Livre accepts missing GTIN for the exact product context."
            )
        if requires_real_gtin and gtin_decision_source != "learned_history":
            hints.append(
                "Past Mercado Livre validation for a matching category, brand, and model is being kept only as an advisory guardrail because fresher conditional or catalog signals are stronger."
            )
        if catalog_lookup.get("attempted") and not catalog_matched:
            reason = str(catalog_lookup.get("reason") or "").strip()
            if reason:
                hints.append(reason)

        return {
            "listing_id": listing_id,
            "title": title,
            "category_id": category_id,
            "status": status,
            "summary": summary,
            "recommended_action": recommended_action,
            "has_gtin": has_gtin,
            "has_empty_gtin_reason": has_empty_gtin_reason,
            "gtin_related_attributes": self._attribute_labels(gtin_related_attributes),
            "required_attributes": self._attribute_labels(required_attributes),
            "conditional_attributes": self._attribute_labels(conditional_attributes),
            "missing_required_attributes": self._attribute_labels(missing_required),
            "missing_conditional_attributes": self._attribute_labels(missing_conditional),
            "hints": hints,
            "conditional_preflight": conditional_preflight,
            "catalog_lookup": catalog_lookup,
            "gtin_decision_source": gtin_decision_source,
            "decision_chain": self._build_gtin_decision_chain(
                gtin_metadata=gtin_metadata,
                conditional_preflight=conditional_preflight,
                catalog_lookup=catalog_lookup,
            ),
        }

    def _infer_empty_gtin_reason_key(
        self,
        *,
        value_name: Any = None,
        value_id: Any = None,
    ) -> str | None:
        normalized_name = self._normalize_string_key(str(value_name or ""))
        if normalized_name:
            alias_key = self._empty_gtin_reason_alias_to_key.get(normalized_name)
            if alias_key:
                return alias_key

            ranked_matches: list[tuple[int, str]] = []
            for reason_key, keywords in self._empty_gtin_reason_semantic_keywords.items():
                score = 0
                for keyword in keywords:
                    normalized_keyword = self._normalize_string_key(keyword)
                    if normalized_keyword and normalized_keyword in normalized_name:
                        score += max(1, len(normalized_keyword.split()))
                if score > 0:
                    ranked_matches.append((score, reason_key))
            if ranked_matches:
                ranked_matches.sort(key=lambda value: value[0], reverse=True)
                best_score = ranked_matches[0][0]
                best_keys = [reason_key for score, reason_key in ranked_matches if score == best_score]
                if len(best_keys) == 1:
                    return best_keys[0]

        normalized_id = str(value_id or "").strip()
        if normalized_id:
            for reason_key, known_id in self._empty_gtin_reason_value_ids.items():
                if known_id == normalized_id:
                    return reason_key
        return None

    def _format_empty_gtin_reason_for_display(
        self,
        *,
        value_name: Any = None,
        value_id: Any = None,
    ) -> str:
        raw_label = str(value_name or "").strip()
        reason_key = self._infer_empty_gtin_reason_key(value_name=value_name, value_id=value_id)
        display_label = self._empty_gtin_reason_display_labels.get(reason_key or "")
        if raw_label and display_label:
            return f"'{raw_label}' ({display_label})"
        if raw_label:
            return f"'{raw_label}'"
        if display_label:
            return display_label
        return "EMPTY_GTIN_REASON"

    async def analyze_gtin_requirement(
        self,
        item_payload: dict[str, Any],
    ) -> dict[str, Any]:
        async with httpx.AsyncClient(
            base_url=self.settings.mercadolivre_api_base,
            timeout=self.settings.request_timeout_seconds,
            headers=self._headers(),
        ) as client:
            context = await self._prepare_gtin_decision_context(client, item_payload)

        return context["gtin_analysis"]

    async def predict_categories(
        self,
        title: str,
        *,
        site_id: str = "MLB",
        limit: int = 3,
    ) -> list[dict[str, Any]]:
        normalized_title = str(title or "").strip()
        if not normalized_title:
            return []

        params = urlencode(
            {
                "limit": max(1, min(limit, 8)),
                "q": normalized_title,
            }
        )
        async with httpx.AsyncClient(
            base_url=self.settings.mercadolivre_api_base,
            timeout=self.settings.request_timeout_seconds,
            headers=self._headers(),
        ) as client:
            payload = await self._request_json(
                client,
                "GET",
                f"/sites/{site_id}/domain_discovery/search?{params}",
            )
        if not isinstance(payload, list):
            return []
        return [item for item in payload if isinstance(item, dict)]

    async def estimate_market_price(
        self,
        query: str,
        *,
        site_id: str = "MLB",
        category_id: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        normalized_query = str(query or "").strip()
        if not normalized_query:
            return {
                "query": "",
                "site_id": site_id,
                "source": "mercadolivre_search",
                "category_id": category_id or None,
                "category_name": None,
                "sample_count": 0,
                "average_price": None,
                "median_price": None,
                "min_price": None,
                "max_price": None,
                "suggested_price": None,
                "example_titles": [],
                "warnings": ["No product idea was provided for market price estimation."],
            }

        params_dict: dict[str, Any] = {
            "q": normalized_query,
            "limit": max(5, min(limit, 50)),
            "status": "active",
            "condition": "new",
        }
        if str(category_id or "").strip():
            params_dict["category"] = str(category_id).strip()
        params = urlencode(params_dict)

        async with httpx.AsyncClient(
            base_url=self.settings.mercadolivre_api_base,
            timeout=self.settings.request_timeout_seconds,
            headers=self._headers(),
        ) as client:
            payload = await self._get_json(client, f"/sites/{site_id}/search?{params}", allow_refresh=False)

        return self._summarize_market_price_search(
            payload,
            query=normalized_query,
            site_id=site_id,
            category_id=str(category_id or "").strip() or None,
        )

    def _summarize_market_price_search(
        self,
        payload: Any,
        *,
        query: str,
        site_id: str,
        category_id: str | None,
    ) -> dict[str, Any]:
        results = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(results, list):
            results = []

        prices: list[float] = []
        example_titles: list[str] = []
        derived_category_id = str(category_id or "").strip() or None
        derived_category_name: str | None = None

        for result in results:
            if not isinstance(result, dict):
                continue
            result_price = result.get("price")
            result_condition = str(result.get("condition") or "").strip().lower()
            if isinstance(result_price, (int, float)) and float(result_price) > 0:
                if result_condition in {"", "new"}:
                    prices.append(float(result_price))
            title = str(result.get("title") or "").strip()
            if title and title not in example_titles and len(example_titles) < 5:
                example_titles.append(title)
            if derived_category_id is None:
                current_category_id = str(result.get("category_id") or "").strip()
                if current_category_id:
                    derived_category_id = current_category_id
            if derived_category_name is None:
                current_category_name = str(result.get("category_name") or "").strip()
                if current_category_name:
                    derived_category_name = current_category_name

        filtered_prices = self._trim_price_outliers(prices)
        warnings: list[str] = []
        if not prices:
            warnings.append("Mercado Livre search did not return comparable active prices for this query.")
        elif len(filtered_prices) < len(prices):
            warnings.append("Extreme price outliers were ignored before calculating the suggested price.")

        average_price = round(mean(filtered_prices), 2) if filtered_prices else None
        median_price = round(float(median(filtered_prices)), 2) if filtered_prices else None
        min_price = round(min(filtered_prices), 2) if filtered_prices else None
        max_price = round(max(filtered_prices), 2) if filtered_prices else None
        suggested_price = median_price if median_price is not None else average_price

        return {
            "query": query,
            "site_id": site_id,
            "source": "mercadolivre_search",
            "category_id": derived_category_id,
            "category_name": derived_category_name,
            "sample_count": len(filtered_prices),
            "average_price": average_price,
            "median_price": median_price,
            "min_price": min_price,
            "max_price": max_price,
            "suggested_price": suggested_price,
            "example_titles": example_titles,
            "warnings": warnings,
        }

    def _trim_price_outliers(self, prices: list[float]) -> list[float]:
        filtered = sorted(float(price) for price in prices if isinstance(price, (int, float)) and float(price) > 0)
        if len(filtered) < 5:
            return filtered

        trim_count = max(1, int(len(filtered) * 0.15))
        if len(filtered) - (trim_count * 2) < 3:
            return filtered
        return filtered[trim_count:-trim_count]

    def _refresh_gtin_analysis_from_context(self, context: dict[str, Any]) -> dict[str, Any]:
        gtin_analysis = self._classify_gtin_scan_result(
            item_payload=context["normalized_item"],
            preflight=context["preflight"],
            conditional_preflight=context["conditional_preflight"],
            catalog_lookup=context["catalog_lookup"],
            gtin_metadata=context["gtin"],
            gtin_related_attributes=self._summarize_gtin_related_attributes(
                context.get("attribute_definitions") or []
            ),
            learning_signals=context["learning_signals"],
        )
        context["gtin_analysis"] = gtin_analysis
        return gtin_analysis

    def _detail_indicates_gtin_requirement(self, detail: Any) -> bool:
        if not isinstance(detail, dict):
            return False
        issues = detail.get("issues")
        if isinstance(issues, list):
            for issue in issues:
                if not isinstance(issue, dict):
                    continue
                field = str(issue.get("field") or "").strip().upper()
                code = str(issue.get("code") or "").strip().lower()
                message = str(issue.get("message") or "").strip().lower()
                if field in {"GTIN", "EAN", "UPC", "JAN", "ISBN"}:
                    return True
                if "missing_conditional_required" in code and "gtin" in message:
                    return True

        message = str(detail.get("message") or "").strip().lower()
        summary = str(detail.get("summary") or "").strip().lower()
        provider_response = detail.get("provider_response")
        provider_response_text = str(provider_response).lower() if provider_response is not None else ""
        combined = " ".join([message, summary, provider_response_text])
        return any(token in combined for token in ("gtin", "ean", "barcode", "código de barras", "codigo de barras"))

    async def _maybe_attach_catalog_candidate_after_gtin_error(
        self,
        client: httpx.AsyncClient,
        context: dict[str, Any],
    ) -> bool:
        gtin_metadata = context.get("gtin") if isinstance(context.get("gtin"), dict) else {}
        if gtin_metadata.get("has_gtin"):
            return False

        normalized_item = context.get("normalized_item")
        if not isinstance(normalized_item, dict):
            return False
        if str(normalized_item.get("catalog_product_id") or "").strip():
            return False

        existing_lookup = context.get("catalog_lookup") if isinstance(context.get("catalog_lookup"), dict) else {}
        if existing_lookup.get("matched") and existing_lookup.get("catalog_product_id"):
            normalized_item["catalog_product_id"] = existing_lookup.get("catalog_product_id")
            existing_lookup["attached_to_payload"] = True
            self._refresh_gtin_analysis_from_context(context)
            return True

        catalog_lookup = await self._lookup_catalog_candidate(client, normalized_item)
        context["catalog_lookup"] = catalog_lookup
        if not (catalog_lookup.get("matched") and catalog_lookup.get("catalog_product_id")):
            self._refresh_gtin_analysis_from_context(context)
            return False

        normalized_item["catalog_product_id"] = catalog_lookup.get("catalog_product_id")
        catalog_lookup["attached_to_payload"] = True
        self._refresh_gtin_analysis_from_context(context)
        return True

    def _augment_listing_error_detail(
        self,
        detail: Any,
        *,
        context: dict[str, Any],
        force_publish_attempted: bool = False,
        validation_error: dict[str, Any] | None = None,
        final_rejection_source: str | None = None,
    ) -> dict[str, Any]:
        enriched = dict(detail) if isinstance(detail, dict) else {"message": str(detail)}
        gtin_analysis = context.get("gtin_analysis") if isinstance(context.get("gtin_analysis"), dict) else {}
        enriched["normalized_item"] = context.get("normalized_item")
        enriched["preflight"] = context.get("preflight")
        enriched["conditional_preflight"] = context.get("conditional_preflight")
        enriched["catalog_lookup"] = context.get("catalog_lookup")
        enriched["gtin_analysis"] = gtin_analysis
        enriched["gtin_decision_source"] = gtin_analysis.get("gtin_decision_source")
        enriched["force_publish_attempted"] = force_publish_attempted
        if validation_error:
            enriched["validation_error"] = validation_error
        if final_rejection_source:
            enriched["final_rejection_source"] = final_rejection_source
        if gtin_analysis.get("decision_chain"):
            enriched["decision_chain"] = gtin_analysis.get("decision_chain")
        self._clarify_marketplace_issues(
            enriched,
            normalized_item=context.get("normalized_item") if isinstance(context.get("normalized_item"), dict) else {},
            preflight=context.get("preflight") if isinstance(context.get("preflight"), dict) else {},
        )
        return enriched

    def _clarify_marketplace_issues(
        self,
        detail: dict[str, Any],
        *,
        normalized_item: dict[str, Any],
        preflight: dict[str, Any],
    ) -> None:
        issues = detail.get("issues")
        if not isinstance(issues, list):
            return

        attribute_lookup = self._preflight_attribute_lookup(preflight)
        clarified_issues: list[dict[str, Any]] = []
        for issue in issues:
            if not isinstance(issue, dict):
                clarified_issues.append(issue)
                continue
            clarified = dict(issue)
            raw_field = str(issue.get("field") or "").strip()
            raw_message = str(issue.get("message") or "").strip()
            code = str(issue.get("code") or "").strip().lower()
            resolved = self._resolve_marketplace_issue_reference(
                raw_field,
                normalized_item=normalized_item,
                preflight=preflight,
                attribute_lookup=attribute_lookup,
            )
            if resolved:
                clarified["raw_field"] = raw_field
                clarified["field"] = resolved.get("field") or raw_field
                if resolved.get("detail"):
                    clarified["detail"] = resolved["detail"]
                if code == "required_attribute_missing" and resolved.get("message"):
                    clarified["message"] = resolved["message"]
                elif raw_message and raw_message.upper() == raw_field.upper() and resolved.get("message"):
                    clarified["message"] = resolved["message"]
            clarified_issues.append(clarified)

        detail["issues"] = clarified_issues

    def _resolve_marketplace_issue_reference(
        self,
        raw_field: str,
        *,
        normalized_item: dict[str, Any],
        preflight: dict[str, Any],
        attribute_lookup: dict[str, dict[str, Any]],
    ) -> dict[str, str] | None:
        normalized_field = str(raw_field or "").strip().upper()
        if not normalized_field:
            return None

        if normalized_field == "ITEM.NAME":
            return {
                "field": "Item Payload JSON -> title",
                "message": "Mercado Livre is asking for the main listing title/name. Fill `item.title`.",
                "detail": "The provider uses `ITEM.NAME`, but in this app the equivalent field is `title` inside Item Payload JSON.",
            }

        if normalized_field == "ITEM.ATTRIBUTES":
            missing_required = self._attribute_display_labels(
                list(preflight.get("missing_required_attributes") or []),
                attribute_lookup,
            )
            detail = (
                f"Category-required attributes are still missing from `item.attributes`: {', '.join(missing_required)}."
                if missing_required
                else "Mercado Livre expects the category-required attributes inside `item.attributes`."
            )
            return {
                "field": "Item Payload JSON -> attributes",
                "message": detail,
                "detail": "Open the Missing Required Attributes section below to see the exact Mercado Livre attribute names.",
            }

        if "ITEM.VARIATIONS.ATTRIBUTE_COMBINATIONS" in normalized_field:
            missing_conditional = self._attribute_display_labels(
                list(preflight.get("missing_conditional_required_attributes") or []),
                attribute_lookup,
            )
            detail = (
                f"If you use variations, each variation needs `attribute_combinations` filled with the variation-defining attributes: {', '.join(missing_conditional)}."
                if missing_conditional
                else "If this listing uses variations, fill `variations[].attribute_combinations` with the variation-defining attributes and values."
            )
            return {
                "field": "Item Payload JSON -> variations[].attribute_combinations",
                "message": "Mercado Livre is pointing to variation combination attributes.",
                "detail": detail,
            }

        top_level_attribute_match = re.match(r"^ITEM\.ATTRIBUTES\[(\d+)\](?:\.(.+))?$", normalized_field)
        if top_level_attribute_match:
            index = int(top_level_attribute_match.group(1))
            suffix = str(top_level_attribute_match.group(2) or "").strip().upper()
            attributes = normalized_item.get("attributes")
            entry = attributes[index] if isinstance(attributes, list) and 0 <= index < len(attributes) and isinstance(attributes[index], dict) else {}
            label = self._attribute_entry_display_label(entry, attribute_lookup) or f"attributes[{index}]"
            field = f"Item Payload JSON -> attributes[{index}]"
            if suffix == "VALUES":
                return {
                    "field": f"{field} -> values ({label})",
                    "message": f"The attribute at index {index} is missing its value list: {label}.",
                    "detail": "Fill `value_name`, `value_id`, `value_struct`, or `values` for this attribute entry instead of leaving it empty.",
                }
            return {
                "field": f"{field} ({label})",
                "message": f"Mercado Livre is pointing to the attribute entry at index {index}: {label}.",
                "detail": "Review this attribute entry in Item Payload JSON and make sure its id and value fields are filled.",
            }

        return None

    def _preflight_attribute_lookup(self, preflight: dict[str, Any]) -> dict[str, dict[str, Any]]:
        lookup: dict[str, dict[str, Any]] = {}
        for key in (
            "required_attributes",
            "conditional_required_attributes",
            "missing_required_attributes",
            "missing_conditional_required_attributes",
        ):
            for attribute in preflight.get(key) or []:
                if not isinstance(attribute, dict):
                    continue
                attribute_id = str(attribute.get("id") or "").strip().upper()
                if not attribute_id:
                    continue
                lookup[attribute_id] = attribute
        return lookup

    def _attribute_display_labels(
        self,
        attributes: list[dict[str, Any]],
        attribute_lookup: dict[str, dict[str, Any]],
    ) -> list[str]:
        labels: list[str] = []
        for attribute in attributes:
            if not isinstance(attribute, dict):
                continue
            labels.append(self._attribute_definition_display_label(attribute, attribute_lookup))
        return [label for label in labels if label]

    def _attribute_definition_display_label(
        self,
        attribute: dict[str, Any],
        attribute_lookup: dict[str, dict[str, Any]],
    ) -> str:
        attribute_id = str(attribute.get("id") or "").strip().upper()
        attribute_name = str(attribute.get("name") or "").strip()
        summary = attribute_lookup.get(attribute_id) if attribute_id else None
        if isinstance(summary, dict):
            attribute_name = str(summary.get("name") or attribute_name).strip()
        if attribute_name and attribute_id and self._normalize_string_key(attribute_name) != self._normalize_string_key(attribute_id):
            return f"{attribute_name} ({attribute_id})"
        return attribute_name or attribute_id

    def _attribute_entry_display_label(
        self,
        attribute: dict[str, Any],
        attribute_lookup: dict[str, dict[str, Any]],
    ) -> str:
        attribute_id = str(attribute.get("id") or attribute.get("name") or "").strip().upper()
        if attribute_id and attribute_id in attribute_lookup:
            return self._attribute_definition_display_label(attribute_lookup[attribute_id], attribute_lookup)
        attribute_name = str(attribute.get("name") or "").strip()
        if attribute_name and attribute_id and self._normalize_string_key(attribute_name) != self._normalize_string_key(attribute_id):
            return f"{attribute_name} ({attribute_id})"
        return attribute_name or attribute_id

    def _raise_if_missing_required_attributes(
        self,
        *,
        preflight: dict[str, Any],
        payload: dict[str, Any],
        learning_signals: dict[str, Any] | None = None,
        conditional_preflight: dict[str, Any] | None = None,
        gtin_analysis: dict[str, Any] | None = None,
    ) -> None:
        gtin_like_ids = {"GTIN", "EAN", "UPC", "JAN", "ISBN"}
        missing_required = [
            attribute
            for attribute in list(preflight.get("missing_required_attributes") or [])
            if str(attribute.get("id") or "").strip().upper() not in gtin_like_ids
        ]
        learned_required_attribute_ids = {
            str(attribute_id).strip().upper()
            for attribute_id in (learning_signals or {}).get("required_attribute_ids") or []
            if str(attribute_id).strip()
        }
        present_attribute_ids = self._item_attribute_ids(payload)
        category_id = str(preflight.get("category_id") or payload.get("category_id") or "").strip()
        learned_missing_required = sorted(
            attribute_id
            for attribute_id in learned_required_attribute_ids
            if attribute_id not in present_attribute_ids and attribute_id not in gtin_like_ids
        )

        for attribute_id in learned_missing_required:
            if any(str(attribute.get("id") or "").strip().upper() == attribute_id for attribute in missing_required):
                continue
            missing_required.append(
                {
                    "id": attribute_id,
                    "name": attribute_id,
                    "value_type": None,
                    "attribute_group_name": None,
                    "required": True,
                    "conditional_required": True,
                    "sample_values": [],
                    "source": "validator_learning",
                }
            )

        if not missing_required:
            return

        issues = []
        for attribute in missing_required:
            issues.append(
                {
                    "field": attribute.get("id"),
                    "message": (
                        f"{attribute.get('name') or attribute.get('id')} is required for category {category_id}."
                    ).strip(),
                    "code": "required_attribute_missing",
                }
            )

        conditional_missing = list(preflight.get("missing_conditional_required_attributes") or [])
        conditional_labels = [
            str(attribute.get("name") or attribute.get("id") or "").strip()
            for attribute in conditional_missing
            if str(attribute.get("name") or attribute.get("id") or "").strip()
        ]
        required_labels = [
            str(attribute.get("name") or attribute.get("id") or "").strip()
            for attribute in missing_required
            if str(attribute.get("name") or attribute.get("id") or "").strip()
        ]

        hints = [
            "Run Draft With Agent again so the draft can use the category attribute rules before publish.",
            f"Add values for the missing required attributes: {', '.join(required_labels)}.",
        ]
        if "GTIN" in learned_missing_required:
            hints.append(
                "Mercado Livre validation has already indicated that this item needs a real GTIN/EAN. EMPTY_GTIN_REASON will not satisfy this requirement."
            )
        if conditional_labels:
            hints.append(
                f"Also review these conditional-required attributes for this category: {', '.join(conditional_labels)}."
            )

        detail = {
            "provider": "mercadolivre",
            "operation": "LOCAL preflight /items",
            "provider_status_code": 422,
            "summary": "The listing is missing category-required attributes before validation or publish.",
            "message": (
                f"Category {category_id or 'unknown'} has required Mercado Livre attributes with no value in the current item payload."
            ),
            "hints": hints,
            "issues": issues,
            "provider_response": {
                "preflight": preflight,
                "conditional_preflight": conditional_preflight or {},
                "gtin_analysis": gtin_analysis or {},
            },
            "conditional_preflight": conditional_preflight or {},
            "gtin_analysis": gtin_analysis or {},
        }
        try:
            self.learning_service.record_feedback(
                marketplace=self.marketplace_name,
                operation="LOCAL preflight /items",
                item=payload,
                detail=detail,
            )
            detail["learning_recorded"] = True
            detail["hints"] = detail["hints"] + [
                "This local preflight failure was saved as feedback. Run Draft With Agent again to use it in the next draft."
            ]
        except Exception:
            detail["learning_recorded"] = False

        raise HTTPException(
            status_code=422,
            detail=detail,
        )

    def _title_brand_candidate(self, title: str) -> str:
        tokens = [token.strip(" -_,.") for token in title.split()]
        for token in tokens:
            normalized = token.strip().upper()
            if not normalized or normalized.isdigit():
                continue
            if normalized.lower() in self._generic_title_tokens:
                continue
            if not any(char.isalpha() for char in normalized):
                continue
            return normalized
        return ""

    def _build_marketplace_hints(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None,
        provider_payload: dict[str, Any] | None,
        status_code: int,
    ) -> list[str]:
        hints: list[str] = []
        provider_message = str((provider_payload or {}).get("message") or "").lower()
        provider_error = str((provider_payload or {}).get("error") or "").lower()
        combined_text = " ".join([provider_message, provider_error])

        causes = (provider_payload or {}).get("cause")
        if isinstance(causes, list):
            for cause in causes:
                if isinstance(cause, dict):
                    combined_text += " " + str(cause.get("message") or "").lower()
                    combined_text += " " + str(cause.get("code") or "").lower()
                    field = self._extract_issue_field(cause.get("references"))
                    if field:
                        combined_text += " " + field.lower()

        if status_code in {401, 403}:
            hints.append("Reconnect Mercado Livre in the admin or refresh the saved OAuth tokens.")
            hints.append("Confirm the connected seller account is the main account, not a collaborator/operator.")

        if path in {"/items/validate", "/items"}:
            title = str((payload or {}).get("title") or "").strip()
            if title and len(title) > 60:
                hints.append(
                    f"Shorten the title. The current draft has {len(title)} characters and may exceed the category limit."
                )

            brand_value = ""
            for attribute in (payload or {}).get("attributes", []):
                if not isinstance(attribute, dict):
                    continue
                attribute_id = str(attribute.get("id") or "").strip().upper()
                if attribute_id == "BRAND":
                    brand_value = str(attribute.get("value_name") or attribute.get("value") or "").strip()
                    break
            title_first_token = self._title_brand_candidate(title)
            if (
                brand_value
                and not self._is_generic_brand_value(brand_value)
                and title_first_token
                and len(title_first_token) <= 24
                and brand_value.lower() != title_first_token.lower()
            ):
                hints.append(
                    f"Make the BRAND attribute match the product title. Current mismatch: '{brand_value}' vs '{title_first_token}'."
                )

            picture_sources = [
                str(picture.get("source") or "").strip()
                for picture in (payload or {}).get("pictures", [])
                if isinstance(picture, dict)
            ]
            if any("httpbin.org" in source or "example.com" in source for source in picture_sources):
                hints.append("Replace test image URLs with real public product image URLs before publishing.")

        if any(token in combined_text for token in ("title", "titulo")):
            hints.append("Keep the title short, factual, and focused on product type, brand, model, and main differentiators.")
        if any(token in combined_text for token in ("attribute", "attributes", "atribut")):
            hints.append("Review the required attributes for this category and add the missing ones.")
        if any(token in combined_text for token in ("category", "category_id", "categoria")):
            hints.append("Confirm that the category_id is the best category for this exact product.")
        if any(token in combined_text for token in ("listing_type", "listing type", "type_id")):
            hints.append("Check whether this seller and category can use the selected listing_type_id.")
        if any(token in combined_text for token in ("picture", "pictures", "image", "thumbnail", "foto", "imagem")):
            hints.append("Use real product photos with direct public URLs that Mercado Livre can download.")
        if any(token in combined_text for token in ("brand", "marca")):
            hints.append("Make sure the brand in attributes matches the real product brand shown in the title.")
        if any(token in combined_text for token in ("gtin", "ean", "barcode", "codigo de barras", "código de barras")):
            hints.append("This item needs a real GTIN/EAN in the current Mercado Livre context. EMPTY_GTIN_REASON will not replace it when GTIN is required.")
            hints.append("If this exact product already exists in Mercado Livre catalog, try attaching a compatible catalog_product_id instead of guessing around the GTIN rule.")
        if any(token in combined_text for token in ("price", "currency")):
            hints.append("Confirm price and currency_id are valid for the target site and category.")
        if path.endswith("/description"):
            hints.append("Keep description text plain and factual, without unsupported markup or unverifiable claims.")

        deduped_hints: list[str] = []
        seen = set()
        for hint in hints:
            if hint not in seen:
                deduped_hints.append(hint)
                seen.add(hint)
        return deduped_hints

    def _build_friendly_http_exception(
        self,
        *,
        method: str,
        path: str,
        payload: dict[str, Any] | None,
        response: httpx.Response,
    ) -> HTTPException:
        provider_payload, provider_text = self._extract_provider_error(response)
        issues: list[dict[str, Any]] = []
        if isinstance((provider_payload or {}).get("cause"), list):
            for cause in provider_payload["cause"]:
                if not isinstance(cause, dict):
                    continue
                issue_message = str(cause.get("message") or cause.get("code") or "").strip()
                if not issue_message:
                    continue
                issues.append(
                    {
                        "field": self._extract_issue_field(cause.get("references")),
                        "message": issue_message,
                        "code": str(cause.get("code") or cause.get("cause_id") or "").strip() or None,
                    }
                )

        detail = {
            "provider": "mercadolivre",
            "provider_status_code": response.status_code,
            "operation": f"{method} {path}",
            "summary": self._operation_summary(method, path, response.status_code),
            "message": (
                str((provider_payload or {}).get("message") or "").strip()
                or str((provider_payload or {}).get("error") or "").strip()
                or provider_text
                or "Mercado Livre returned an unknown error."
            ),
            "hints": self._build_marketplace_hints(
                method=method,
                path=path,
                payload=payload,
                provider_payload=provider_payload,
                status_code=response.status_code,
            ),
            "issues": issues,
            "provider_response": provider_payload or provider_text,
        }
        if path in {"/items/validate", "/items"} or path.endswith("/description"):
            try:
                self.learning_service.record_feedback(
                    marketplace=self.marketplace_name,
                    operation=f"{method} {path}",
                    item=payload,
                    detail=detail,
                )
                detail["learning_recorded"] = True
                detail["hints"] = detail["hints"] + [
                    "This add-listing failure was saved as feedback. Run Draft With Agent again to use it in the next draft."
                ]
            except Exception:
                detail["learning_recorded"] = False
        return HTTPException(status_code=502, detail=detail)

    async def _request_json(
        self,
        client: httpx.AsyncClient,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        allow_refresh: bool = True,
        not_found_none: bool = False,
    ) -> Any:
        try:
            response = await client.request(method, path, json=payload)
            response.raise_for_status()
            return self._response_json(response)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404 and not_found_none:
                return None
            if exc.response.status_code in {401, 403} and allow_refresh and self.settings.mercadolivre_refresh_token:
                token_data = await self.auth_service.refresh_access_token(persist=True)
                refreshed_access_token = token_data.get("access_token")
                if refreshed_access_token:
                    client.headers["Authorization"] = f"Bearer {refreshed_access_token}"
                    return await self._request_json(
                        client,
                        method,
                        path,
                        payload,
                        allow_refresh=False,
                        not_found_none=not_found_none,
                    )
            raise self._build_friendly_http_exception(
                method=method,
                path=path,
                payload=payload,
                response=exc.response,
            ) from exc
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=502,
                detail={
                    "provider": "mercadolivre",
                    "operation": f"{method} {path}",
                    "summary": "Could not reach Mercado Livre API.",
                    "message": str(exc),
                    "hints": [
                        "Check whether this machine can reach api.mercadolibre.com.",
                        "If OAuth was just connected, try the request again after refreshing the admin.",
                    ],
                    "issues": [],
                    "provider_response": None,
                },
            ) from exc

    async def _get_json(
        self,
        client: httpx.AsyncClient,
        path: str,
        allow_refresh: bool = True,
    ) -> Any:
        return await self._request_json(
            client,
            "GET",
            path,
            allow_refresh=allow_refresh,
            not_found_none=True,
        )

    async def get_listing(self, listing_id: str) -> dict[str, Any]:
        async with httpx.AsyncClient(
            base_url=self.settings.mercadolivre_api_base,
            timeout=self.settings.request_timeout_seconds,
            headers=self._headers(),
        ) as client:
            item = await self._get_json(client, f"/items/{listing_id}")
            if item is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"Mercado Livre listing '{listing_id}' was not found.",
                )

            description = await self._get_json(client, f"/items/{listing_id}/description")
            if description and description.get("plain_text"):
                item["description_plain_text"] = description["plain_text"]
            return item

    async def get_listing_for_scan(self, listing_id: str) -> dict[str, Any]:
        async with httpx.AsyncClient(
            base_url=self.settings.mercadolivre_api_base,
            timeout=self.settings.request_timeout_seconds,
            headers=self._headers(),
        ) as client:
            item = await self._get_json(client, f"/items/{listing_id}")
            if item is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"Mercado Livre listing '{listing_id}' was not found.",
                )
            return item

    async def list_seller_listing_ids(
        self,
        seller_id: str | None = None,
        limit: int = 20,
    ) -> list[str]:
        async with httpx.AsyncClient(
            base_url=self.settings.mercadolivre_api_base,
            timeout=self.settings.request_timeout_seconds,
            headers=self._headers(),
        ) as client:
            resolved_seller_id = seller_id
            if resolved_seller_id is None:
                me = await self._get_json(client, "/users/me")
                if me is None or not me.get("id"):
                    raise HTTPException(
                        status_code=502,
                        detail="Mercado Livre API did not return the authenticated seller id.",
                    )
                resolved_seller_id = str(me["id"])

            search = await self._get_json(
                client,
                f"/users/{resolved_seller_id}/items/search?limit={max(limit, 1)}",
            )
            if search is None:
                return []
            results = search.get("results", [])
            return [str(item_id) for item_id in results[:limit]]

    async def validate_listing(self, item_payload: dict[str, Any]) -> dict[str, Any]:
        async with httpx.AsyncClient(
            base_url=self.settings.mercadolivre_api_base,
            timeout=self.settings.request_timeout_seconds,
            headers=self._headers(),
        ) as client:
            context = await self._prepare_gtin_decision_context(client, item_payload)
            self._raise_if_missing_required_attributes(
                preflight=context["preflight"],
                payload=context["normalized_item"],
                learning_signals=context["learning_signals"],
                conditional_preflight=context["conditional_preflight"],
                gtin_analysis=context["gtin_analysis"],
            )
            try:
                validation = await self._request_json(
                    client,
                    "POST",
                    "/items/validate",
                    payload=context["normalized_item"],
                )
            except HTTPException as exc:
                retried_with_catalog = False
                if self._detail_indicates_gtin_requirement(exc.detail):
                    retried_with_catalog = await self._maybe_attach_catalog_candidate_after_gtin_error(
                        client,
                        context,
                    )
                if retried_with_catalog:
                    try:
                        validation = await self._request_json(
                            client,
                            "POST",
                            "/items/validate",
                            payload=context["normalized_item"],
                        )
                    except HTTPException as retry_exc:
                        raise HTTPException(
                            status_code=retry_exc.status_code,
                            detail=self._augment_listing_error_detail(
                                retry_exc.detail,
                                context=context,
                                force_publish_attempted=False,
                                final_rejection_source="validator",
                            ),
                        ) from retry_exc
                else:
                    raise HTTPException(
                        status_code=exc.status_code,
                        detail=self._augment_listing_error_detail(
                            exc.detail,
                            context=context,
                            force_publish_attempted=False,
                            final_rejection_source="validator",
                        ),
                    ) from exc
        return {
            "validation": validation or {},
            "normalized_item": context["normalized_item"],
            "preflight": context["preflight"],
            "conditional_preflight": context["conditional_preflight"],
            "catalog_lookup": context["catalog_lookup"],
            "gtin_decision_source": context["gtin_analysis"].get("gtin_decision_source"),
            "gtin": context["gtin"],
            "gtin_analysis": context["gtin_analysis"],
        }

    async def create_listing(
        self,
        item_payload: dict[str, Any],
        description_plain_text: str | None = None,
        validate_before_publish: bool = True,
    ) -> dict[str, Any]:
        async with httpx.AsyncClient(
            base_url=self.settings.mercadolivre_api_base,
            timeout=self.settings.request_timeout_seconds,
            headers=self._headers(),
        ) as client:
            context = await self._prepare_gtin_decision_context(client, item_payload)
            self._raise_if_missing_required_attributes(
                preflight=context["preflight"],
                payload=context["normalized_item"],
                learning_signals=context["learning_signals"],
                conditional_preflight=context["conditional_preflight"],
                gtin_analysis=context["gtin_analysis"],
            )
            validation: dict[str, Any] | None = None
            validation_error: dict[str, Any] | None = None
            force_publish_attempted = False
            if validate_before_publish:
                try:
                    validation = await self._request_json(
                        client,
                        "POST",
                        "/items/validate",
                        payload=context["normalized_item"],
                    )
                except HTTPException as exc:
                    retried_with_catalog = False
                    if self._detail_indicates_gtin_requirement(exc.detail):
                        retried_with_catalog = await self._maybe_attach_catalog_candidate_after_gtin_error(
                            client,
                            context,
                        )
                    if retried_with_catalog:
                        try:
                            validation = await self._request_json(
                                client,
                                "POST",
                                "/items/validate",
                                payload=context["normalized_item"],
                            )
                        except HTTPException as retry_exc:
                            validation_error = self._augment_listing_error_detail(
                                retry_exc.detail,
                                context=context,
                                force_publish_attempted=False,
                                final_rejection_source="validator",
                            )
                            force_publish_attempted = True
                    else:
                        validation_error = self._augment_listing_error_detail(
                            exc.detail,
                            context=context,
                            force_publish_attempted=False,
                            final_rejection_source="validator",
                        )
                        force_publish_attempted = True

            try:
                listing = await self._request_json(
                    client,
                    "POST",
                    "/items",
                    payload=context["normalized_item"],
                )
            except HTTPException as exc:
                retried_publish = False
                if self._detail_indicates_gtin_requirement(exc.detail):
                    retried_publish = await self._maybe_attach_catalog_candidate_after_gtin_error(
                        client,
                        context,
                    )
                if retried_publish:
                    try:
                        listing = await self._request_json(
                            client,
                            "POST",
                            "/items",
                            payload=context["normalized_item"],
                        )
                    except HTTPException as retry_exc:
                        raise HTTPException(
                            status_code=retry_exc.status_code,
                            detail=self._augment_listing_error_detail(
                                retry_exc.detail,
                                context=context,
                                force_publish_attempted=force_publish_attempted or validate_before_publish,
                                validation_error=validation_error,
                                final_rejection_source="publish",
                            ),
                        ) from retry_exc
                else:
                    raise HTTPException(
                        status_code=exc.status_code,
                        detail=self._augment_listing_error_detail(
                            exc.detail,
                            context=context,
                            force_publish_attempted=force_publish_attempted or validate_before_publish,
                            validation_error=validation_error,
                            final_rejection_source="publish",
                        ),
                    ) from exc
            if listing is None:
                raise HTTPException(
                    status_code=502,
                    detail="Mercado Livre API did not return the created listing payload.",
                )

            description_payload = None
            if description_plain_text:
                item_id = listing.get("id")
                if not item_id:
                    raise HTTPException(
                        status_code=502,
                        detail="Mercado Livre API did not return the new listing id.",
                    )
                description_payload = await self._request_json(
                    client,
                    "POST",
                    f"/items/{item_id}/description",
                    payload={"plain_text": description_plain_text},
                )

        return {
            "validation": validation or {},
            "validation_error": validation_error or {},
            "validation_passed": validation_error is None,
            "listing": listing,
            "description": description_payload or {},
            "normalized_item": context["normalized_item"],
            "preflight": context["preflight"],
            "conditional_preflight": context["conditional_preflight"],
            "catalog_lookup": context["catalog_lookup"],
            "gtin_decision_source": context["gtin_analysis"].get("gtin_decision_source"),
            "gtin": context["gtin"],
            "gtin_analysis": context["gtin_analysis"],
            "force_publish_attempted": force_publish_attempted,
        }

    def _resolve_available_stock(self, item: dict[str, Any]) -> int:
        available_quantity = item.get("available_quantity")
        if available_quantity is not None:
            return max(int(available_quantity), 0)

        variation_stock = 0
        for variation in item.get("variations", []):
            quantity = variation.get("available_quantity")
            if quantity is not None:
                variation_stock += int(quantity)
        if variation_stock > 0:
            return max(variation_stock, 0)

        initial_quantity = item.get("initial_quantity", 0)
        return max(int(initial_quantity or 0), 0)

    def _collect_attributes(self, item: dict[str, Any]) -> dict[str, Any]:
        attributes: dict[str, Any] = {
            "condition": item.get("condition"),
            "listing_type_id": item.get("listing_type_id"),
            "permalink": item.get("permalink"),
            "status": item.get("status"),
            "thumbnail": item.get("thumbnail"),
            "secure_thumbnail": item.get("secure_thumbnail"),
            "catalog_product_id": item.get("catalog_product_id"),
            "domain_id": item.get("domain_id"),
            "accepts_mercadopago": item.get("accepts_mercadopago"),
            "buying_mode": item.get("buying_mode"),
            "shipping": item.get("shipping", {}),
            "seller_address": item.get("seller_address", {}),
            "seller_id": item.get("seller_id"),
            "warranty": item.get("warranty"),
            "health": item.get("health"),
            "description_plain_text": item.get("description_plain_text"),
            "pictures": item.get("pictures", []),
            "tags": item.get("tags", []),
        }

        for attribute in item.get("attributes", []):
            name = attribute.get("id") or attribute.get("name")
            value = attribute.get("value_name") or attribute.get("value_id")
            if name and value is not None:
                attributes[str(name).lower()] = value

        return {key: value for key, value in attributes.items() if value not in (None, "", [], {})}

    def to_listing_context(
        self,
        item: dict[str, Any],
        payload: ListingWorkflowRequest,
    ) -> ListingContext:
        category = item.get("category_id") or "unknown"
        title = item.get("title") or "Untitled listing"
        price = float(item.get("price") or 0)

        return ListingContext(
            marketplace=self.marketplace_name,
            listing_id=item.get("id"),
            title=title,
            category=category,
            price=price,
            cost=payload.cost,
            available_stock=self._resolve_available_stock(item),
            competitor_prices=payload.competitor_prices,
            views_last_7d=payload.views_last_7d,
            sales_last_30d=payload.sales_last_30d,
            conversion_rate=payload.conversion_rate,
            attributes=self._collect_attributes(item),
        )
