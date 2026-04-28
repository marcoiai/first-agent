from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
from threading import Lock
from typing import Any


class MarketplaceListingLearningService:
    _write_lock = Lock()
    _unsafe_reusable_attribute_ids = {
        "EMPTY_GTIN_REASON",
        "EAN",
        "GTIN",
        "ISBN",
        "JAN",
        "SELLER_SKU",
        "SKU",
        "UPC",
    }
    _generic_brand_tokens = {
        "GENERICA",
        "GENERICA/SEM MARCA",
        "GENERIC",
        "NO BRAND",
        "SEM MARCA",
        "UNBRANDED",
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
        "tws",
    }
    _low_signal_lessons = {
        "review the required attributes for this category and add the missing ones.",
        "confirm that the category_id is the best category for this exact product.",
        "run draft with agent again so the draft can use the category attribute rules before publish.",
    }
    _low_signal_model_patterns = (
        re.compile(r"^\d{1,4}$"),
        re.compile(r"^\d+(?:\.\d+)?G$", flags=re.IGNORECASE),
        re.compile(r"^\d+(?:\.\d+)?GHZ$", flags=re.IGNORECASE),
        re.compile(r"^\d+(?:\.\d+)?DPI$", flags=re.IGNORECASE),
        re.compile(r"^\d+(?:MAH|GB|TB|W|HZ)$", flags=re.IGNORECASE),
    )

    def __init__(self) -> None:
        self.storage_path = Path(__file__).resolve().parent.parent / ".marketplace_listing_learning.json"
        self.max_records = 200

    def record_feedback(
        self,
        *,
        marketplace: str,
        operation: str,
        item: dict[str, Any] | None,
        detail: dict[str, Any],
    ) -> dict[str, Any]:
        record = {
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "record_kind": "feedback",
            "marketplace": marketplace,
            "operation": operation,
            "summary": str(detail.get("summary") or "").strip(),
            "message": str(detail.get("message") or "").strip(),
            "hints": self._normalize_string_list(detail.get("hints")),
            "issues": self._normalize_issues(detail.get("issues")),
            "context": self._build_item_context(item or {}),
        }

        payload = self._load_payload()
        records = payload.get("records", [])
        if not isinstance(records, list):
            records = []
        records.append(record)
        payload["records"] = records[-self.max_records :]
        self._save_payload(payload)
        return record

    def record_accepted_payload(
        self,
        *,
        marketplace: str,
        operation: str,
        item: dict[str, Any] | None,
        summary: str = "Marketplace accepted this payload.",
    ) -> dict[str, Any]:
        record = {
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "record_kind": "accepted_payload",
            "marketplace": marketplace,
            "operation": operation,
            "summary": summary.strip(),
            "message": "",
            "hints": [],
            "issues": [],
            "context": self._build_item_context(item or {}),
        }

        payload = self._load_payload()
        records = payload.get("records", [])
        if not isinstance(records, list):
            records = []
        records.append(record)
        payload["records"] = records[-self.max_records :]
        self._save_payload(payload)
        return record

    def get_applicable_lessons(
        self,
        *,
        marketplace: str,
        item: dict[str, Any] | None,
        limit: int = 5,
    ) -> list[str]:
        item_context = self._build_item_context(item or {})
        scored_lessons: dict[str, dict[str, Any]] = {}

        for record, base_score in self._iter_applicable_records(marketplace=marketplace, item_context=item_context):
            if not isinstance(record, dict):
                continue

            for lesson in self._record_lessons(record):
                if self._is_false_brand_mismatch_lesson(lesson):
                    continue
                if self._is_low_signal_lesson(lesson):
                    continue
                if not self._lesson_applies_to_item(lesson, item_context):
                    continue
                normalized = self._normalize_lesson(lesson)
                if not normalized:
                    continue
                score = base_score + self._score_lesson(lesson, item_context)
                existing = scored_lessons.get(normalized)
                if existing:
                    existing["score"] += score
                    existing["count"] += 1
                else:
                    scored_lessons[normalized] = {
                        "text": lesson,
                        "score": score,
                        "count": 1,
                    }

        ordered = sorted(
            scored_lessons.values(),
            key=lambda value: (value["score"], value["count"], len(value["text"])),
            reverse=True,
        )
        return [entry["text"] for entry in ordered[:limit]]

    def get_learning_signals(
        self,
        *,
        marketplace: str,
        item: dict[str, Any] | None,
    ) -> dict[str, Any]:
        item_context = self._build_item_context(item or {})
        lessons = self.get_applicable_lessons(
            marketplace=marketplace,
            item=item,
        )
        issue_codes: set[str] = set()
        issue_code_counts: dict[str, int] = {}
        required_attribute_ids: set[str] = set()
        needs_brand_match = False
        needs_title_shortening = False
        needs_real_images = False
        needs_category_review = False
        needs_listing_type_review = False
        requires_free_shipping = False
        has_shipping_mode_issue = False
        requires_real_gtin = False
        blocking_issues: list[str] = []
        payload_blockers: list[str] = []
        account_blockers: list[str] = []
        learned_attribute_values = self._build_learned_attribute_values(
            marketplace=marketplace,
            item=item or {},
            item_context=item_context,
        )

        for record, _ in self._iter_applicable_records(marketplace=marketplace, item_context=item_context):
            record_context = record.get("context")
            if not isinstance(record_context, dict):
                record_context = {}
            gtin_context_match = self._gtin_requirement_context_matches(
                item_context=item_context,
                record_context=record_context,
            )
            for issue in self._normalize_issues(record.get("issues")):
                code = str(issue.get("code") or "").strip().upper()
                field = str(issue.get("field") or "").strip().upper()
                if code:
                    issue_codes.add(code)
                    issue_code_counts[code] = issue_code_counts.get(code, 0) + 1
                message = str(issue.get("message") or "").strip()
                required_attribute_ids.update(self._extract_required_attribute_ids(message))
                if (
                    field
                    and self._is_likely_attribute_id(field)
                    and (
                        "ATTRIBUTE" in code
                        or "REQUIRED" in code
                        or "categoria" in message.lower()
                        or "category" in message.lower()
                    )
                ):
                    required_attribute_ids.add(field)
                if gtin_context_match and "GTIN" in self._extract_required_attribute_ids(message):
                    requires_real_gtin = True
                if gtin_context_match and field == "GTIN":
                    requires_real_gtin = True
                if "MANDATORY_FREE_SHIPPING" in code:
                    requires_free_shipping = True
                if "LOST_ME1" in code or "SHIPPING_PREFERENCES" in str(issue.get("field") or "").upper():
                    has_shipping_mode_issue = True

            for lesson in self._record_lessons(record):
                if self._is_low_signal_lesson(lesson):
                    continue
                normalized = self._normalize_lesson(lesson)
                if not normalized:
                    continue
                if any(token in normalized for token in ("title", "titulo")):
                    needs_title_shortening = True
                if any(token in normalized for token in ("picture", "image", "photo", "foto", "imagem")):
                    needs_real_images = True
                if any(token in normalized for token in ("category", "category_id", "categoria")):
                    needs_category_review = True
                if any(token in normalized for token in ("listing_type", "listing type", "type_id")):
                    needs_listing_type_review = True
                if any(token in normalized for token in ("brand attribute match", "brand in attributes matches", "marca")):
                    if not self._is_false_brand_mismatch_lesson(lesson):
                        needs_brand_match = True
                required_attribute_ids.update(self._extract_required_attribute_ids(lesson))
                if gtin_context_match and any(token in normalized for token in ("gtin", "ean", "barcode")):
                    requires_real_gtin = True

        for blocker in self._build_shipping_account_blockers(
            requires_free_shipping=requires_free_shipping,
            has_shipping_mode_issue=has_shipping_mode_issue,
        ):
            self._append_unique(account_blockers, blocker)

        if requires_real_gtin and not item_context.get("has_gtin"):
            self._append_unique(
                payload_blockers,
                "Mercado Livre is requiring a real GTIN/EAN for this item context. Retrying the same draft without a real code will keep failing.",
            )

        for blocker in account_blockers + payload_blockers:
            self._append_unique(blocking_issues, blocker)

        repeated_issue_codes = sorted(
            code
            for code, count in issue_code_counts.items()
            if count >= 2
        )
        is_stuck = bool(payload_blockers and repeated_issue_codes)

        return {
            "lessons": lessons,
            "issue_codes": sorted(issue_codes),
            "repeated_issue_codes": repeated_issue_codes,
            "required_attribute_ids": sorted(required_attribute_ids),
            "learned_attribute_values": learned_attribute_values,
            "needs_brand_match": needs_brand_match,
            "needs_title_shortening": needs_title_shortening,
            "needs_real_images": needs_real_images,
            "needs_category_review": needs_category_review,
            "needs_listing_type_review": needs_listing_type_review,
            "requires_free_shipping": requires_free_shipping,
            "has_shipping_mode_issue": has_shipping_mode_issue,
            "requires_real_gtin": requires_real_gtin,
            "blocking_issues": blocking_issues,
            "payload_blockers": payload_blockers,
            "account_blockers": account_blockers,
            "is_stuck": is_stuck,
        }

    def get_stats(self) -> dict[str, Any]:
        records = self._load_payload().get("records", [])
        if not isinstance(records, list):
            records = []

        latest_recorded_at = None
        for record in reversed(records):
            if not isinstance(record, dict):
                continue
            candidate = str(record.get("recorded_at") or "").strip()
            if candidate:
                latest_recorded_at = candidate
                break

        return {
            "record_count": len(records),
            "latest_recorded_at": latest_recorded_at,
        }

    def _record_lessons(self, record: dict[str, Any]) -> list[str]:
        if str(record.get("record_kind") or "").strip().lower() == "accepted_payload":
            return []

        hints = self._normalize_string_list(record.get("hints"))
        if hints:
            return hints

        lessons: list[str] = []
        for issue in self._normalize_issues(record.get("issues")):
            field = str(issue.get("field") or "").strip()
            message = str(issue.get("message") or "").strip()
            if field and message:
                lessons.append(f"{field}: {message}")
            elif message:
                lessons.append(message)

        if lessons:
            return lessons

        summary = str(record.get("summary") or "").strip()
        return [summary] if summary else []

    def _iter_applicable_records(
        self,
        *,
        marketplace: str,
        item_context: dict[str, Any],
    ) -> list[tuple[dict[str, Any], int]]:
        records = self._load_payload().get("records", [])
        if not isinstance(records, list):
            return []

        applicable_records: list[tuple[dict[str, Any], int]] = []
        for record in reversed(records):
            if not isinstance(record, dict):
                continue
            if str(record.get("marketplace") or "").strip().lower() != marketplace.strip().lower():
                continue

            record_context = record.get("context")
            if not isinstance(record_context, dict):
                record_context = {}
            score = self._score_record(item_context, record_context)
            if score <= 1:
                continue
            applicable_records.append((record, score))
        return applicable_records

    def _score_record(
        self,
        item_context: dict[str, Any],
        record_context: dict[str, Any],
    ) -> int:
        score = 1
        if item_context.get("category_id") and item_context.get("category_id") == record_context.get("category_id"):
            score += 5
        if item_context.get("listing_type_id") and item_context.get("listing_type_id") == record_context.get("listing_type_id"):
            score += 3
        if (
            item_context.get("brand")
            and item_context.get("brand") == record_context.get("brand")
            and not self._context_brand_is_generic(item_context)
            and not self._context_brand_is_generic(record_context)
        ):
            score += 2
        if (
            item_context.get("model")
            and item_context.get("model") == record_context.get("model")
            and not self._context_model_is_low_signal(item_context)
            and not self._context_model_is_low_signal(record_context)
        ):
            score += 3
        if item_context.get("title_too_long") and record_context.get("title_too_long"):
            score += 3
        if item_context.get("has_placeholder_images") and record_context.get("has_placeholder_images"):
            score += 3

        item_attribute_ids = set(item_context.get("attribute_ids") or [])
        record_attribute_ids = set(record_context.get("attribute_ids") or [])
        if item_attribute_ids and record_attribute_ids:
            score += min(2, len(item_attribute_ids & record_attribute_ids))
        return score

    def _score_lesson(self, lesson: str, item_context: dict[str, Any]) -> int:
        normalized = lesson.lower()
        score = 0
        if item_context.get("title_too_long") and any(token in normalized for token in ("title", "titulo")):
            score += 4
        if item_context.get("has_placeholder_images") and any(
            token in normalized for token in ("picture", "image", "photo", "foto", "imagem")
        ):
            score += 4
        if item_context.get("category_id") and any(token in normalized for token in ("category", "categoria")):
            score += 3
        if item_context.get("listing_type_id") and "listing_type" in normalized:
            score += 2
        if (
            item_context.get("brand")
            and not self._context_brand_is_generic(item_context)
            and any(token in normalized for token in ("brand", "marca"))
        ):
            score += 2
        if item_context.get("attribute_ids") and any(token in normalized for token in ("attribute", "atribut")):
            score += 2
        return score

    def _build_item_context(self, item: dict[str, Any]) -> dict[str, Any]:
        title = str(item.get("title") or "").strip()
        pictures = item.get("pictures")
        if not isinstance(pictures, list):
            pictures = []

        attribute_ids: list[str] = []
        brand = ""
        model = ""
        attributes = item.get("attributes")
        if isinstance(attributes, list):
            for attribute in attributes:
                if not isinstance(attribute, dict):
                    continue
                attribute_id = str(attribute.get("id") or attribute.get("name") or "").strip().upper()
                if attribute_id:
                    attribute_ids.append(attribute_id)
                if attribute_id == "BRAND" and not brand:
                    brand = str(attribute.get("value_name") or attribute.get("value") or "").strip().upper()
                if attribute_id == "MODEL" and not model:
                    model = str(attribute.get("value_name") or attribute.get("value") or "").strip().upper()

        if not brand:
            title_brand = self._title_brand(title)
            if title_brand:
                brand = title_brand
        if not model:
            title_model = self._title_model(title, brand)
            if title_model:
                model = title_model

        picture_sources = [
            str(picture.get("source") or "").strip()
            for picture in pictures
            if isinstance(picture, dict)
        ]
        return {
            "category_id": str(item.get("category_id") or "").strip(),
            "listing_type_id": str(item.get("listing_type_id") or "").strip(),
            "title": title,
            "brand": brand,
            "brand_is_generic": self._is_generic_brand(brand),
            "model": model,
            "model_is_low_signal": self._is_low_signal_model(model),
            "attribute_ids": sorted(set(attribute_ids)),
            "attribute_values": self._collect_attribute_values(item),
            "has_gtin": any(attribute_id in {"GTIN", "EAN", "UPC"} for attribute_id in attribute_ids),
            "has_empty_gtin_reason": "EMPTY_GTIN_REASON" in attribute_ids,
            "title_too_long": len(title) > 60,
            "has_placeholder_images": any(
                "httpbin.org" in source or "example.com" in source for source in picture_sources
            ),
        }

    def _load_payload(self) -> dict[str, Any]:
        if not self.storage_path.exists():
            return {"records": []}
        try:
            payload = json.loads(self.storage_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"records": []}
        return payload if isinstance(payload, dict) else {"records": []}

    def _save_payload(self, payload: dict[str, Any]) -> None:
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(payload, ensure_ascii=True, indent=2, sort_keys=True)
        temp_path = self.storage_path.with_suffix(".tmp")
        with self._write_lock:
            temp_path.write_text(serialized, encoding="utf-8")
            temp_path.replace(self.storage_path)

    def _normalize_issues(self, value: Any) -> list[dict[str, str | None]]:
        issues: list[dict[str, str | None]] = []
        if not isinstance(value, list):
            return issues
        for item in value:
            if not isinstance(item, dict):
                continue
            message = str(item.get("message") or "").strip()
            if not message:
                continue
            field = str(item.get("field") or "").strip() or None
            code = str(item.get("code") or "").strip() or None
            issues.append({"field": field, "message": message, "code": code})
        return issues

    def _normalize_string_list(self, value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        normalized: list[str] = []
        seen = set()
        for item in value:
            text = str(item).strip()
            if not text or text in seen:
                continue
            normalized.append(text)
            seen.add(text)
        return normalized

    def _normalize_lesson(self, lesson: str) -> str:
        return re.sub(r"\s+", " ", lesson.strip().lower())

    def _build_learned_attribute_values(
        self,
        *,
        marketplace: str,
        item: dict[str, Any],
        item_context: dict[str, Any],
    ) -> dict[str, dict[str, Any]]:
        learned: dict[str, dict[str, Any]] = {}
        if not str(item_context.get("category_id") or "").strip():
            return learned
        if self._context_model_is_low_signal(item_context):
            return learned

        collected: dict[str, dict[str, Any]] = {}
        for record, _ in self._iter_applicable_records(marketplace=marketplace, item_context=item_context):
            record_context = record.get("context")
            if not isinstance(record_context, dict):
                continue
            if not self._attribute_value_record_applies(item_context=item_context, record_context=record_context):
                continue
            record_attribute_values = record_context.get("attribute_values")
            if not isinstance(record_attribute_values, dict):
                continue

            for raw_attribute_id, raw_attribute in record_attribute_values.items():
                attribute_id = str(raw_attribute_id or "").strip().upper()
                if not attribute_id or attribute_id in self._unsafe_reusable_attribute_ids:
                    continue
                if not isinstance(raw_attribute, dict):
                    continue
                attribute_name = str(raw_attribute.get("name") or attribute_id).strip() or attribute_id
                attribute_value = self._normalize_reusable_attribute_value(
                    attribute_id,
                    raw_attribute.get("value"),
                )
                if not attribute_value:
                    continue

                candidates = collected.setdefault(
                    attribute_id,
                    {"name": attribute_name, "values": {}},
                )
                values = candidates["values"]
                values[attribute_value] = int(values.get(attribute_value, 0)) + 1

        for attribute_id, candidate in collected.items():
            values = candidate.get("values")
            if not isinstance(values, dict) or len(values) != 1:
                continue
            attribute_value, record_count = next(iter(values.items()))
            learned[attribute_id] = {
                "name": candidate.get("name") or attribute_id,
                "value": attribute_value,
                "record_count": int(record_count),
            }

        return learned

    def _collect_attribute_values(self, item: dict[str, Any]) -> dict[str, dict[str, str]]:
        attribute_values: dict[str, dict[str, str]] = {}
        attributes = item.get("attributes")
        if not isinstance(attributes, list):
            return attribute_values

        for attribute in attributes:
            if not isinstance(attribute, dict):
                continue
            attribute_id = str(attribute.get("id") or attribute.get("name") or "").strip().upper()
            if not attribute_id:
                continue
            attribute_value = self._attribute_entry_value(attribute)
            if not attribute_value:
                continue
            attribute_values[attribute_id] = {
                "name": str(attribute.get("name") or attribute_id).strip() or attribute_id,
                "value": attribute_value,
            }
        return attribute_values

    def _attribute_entry_value(self, attribute: dict[str, Any]) -> str:
        for key in ("value_name", "value", "value_id"):
            candidate = str(attribute.get(key) or "").strip()
            if candidate:
                return candidate

        values = attribute.get("values")
        if isinstance(values, list):
            normalized_values = [
                str(
                    value.get("name")
                    or value.get("value_name")
                    or value.get("id")
                    or value.get("value_id")
                    or ""
                ).strip()
                for value in values
                if isinstance(value, dict)
            ]
            normalized_values = [value for value in normalized_values if value]
            if normalized_values:
                return ", ".join(normalized_values)

        value_struct = attribute.get("value_struct")
        if isinstance(value_struct, dict):
            number = str(value_struct.get("number") or "").strip()
            unit = str(value_struct.get("unit") or "").strip()
            combined = " ".join(part for part in (number, unit) if part).strip()
            if combined:
                return combined

        return ""

    def _attribute_value_record_applies(
        self,
        *,
        item_context: dict[str, Any],
        record_context: dict[str, Any],
    ) -> bool:
        item_category = str(item_context.get("category_id") or "").strip()
        record_category = str(record_context.get("category_id") or "").strip()
        if not item_category or not record_category or item_category != record_category:
            return False

        item_model = str(item_context.get("model") or "").strip().upper()
        record_model = str(record_context.get("model") or "").strip().upper()
        if not item_model or self._context_model_is_low_signal(item_context):
            return False
        if not record_model or self._context_model_is_low_signal(record_context):
            return False
        if item_model != record_model:
            return False

        item_brand = str(item_context.get("brand") or "").strip().upper()
        record_brand = str(record_context.get("brand") or "").strip().upper()
        if item_brand and not self._context_brand_is_generic(item_context):
            if not record_brand or self._context_brand_is_generic(record_context):
                return False
            if item_brand != record_brand:
                return False

        return True

    def _normalize_reusable_attribute_value(self, attribute_id: str, raw_value: Any) -> str:
        normalized = str(raw_value or "").strip()
        if not normalized:
            return ""
        if len(normalized) > 120:
            return ""
        if attribute_id == "BRAND" and self._is_generic_brand(normalized):
            return ""
        if attribute_id == "MODEL" and self._is_low_signal_model(normalized):
            return ""
        return normalized

    def _is_low_signal_lesson(self, lesson: str) -> bool:
        return self._normalize_lesson(lesson) in self._low_signal_lessons

    def _lesson_applies_to_item(self, lesson: str, item_context: dict[str, Any]) -> bool:
        normalized = self._normalize_lesson(lesson)
        if any(token in normalized for token in ("picture", "image", "photo", "foto", "imagem")):
            return bool(item_context.get("has_placeholder_images"))
        if any(token in normalized for token in ("title", "titulo")) and "brand" not in normalized:
            return bool(item_context.get("title_too_long"))
        return True

    def _is_likely_attribute_id(self, candidate: str) -> bool:
        normalized = str(candidate or "").strip().upper()
        if not normalized:
            return False
        if re.fullmatch(r"ML[A-Z]*\d+", normalized):
            return False
        if normalized.isdigit():
            return False
        if not normalized[0].isalpha():
            return False
        return True

    def _extract_required_attribute_ids(self, text: str) -> set[str]:
        required_ids: set[str] = set()
        normalized = str(text or "").strip()
        if not normalized:
            return required_ids

        for match in re.findall(r"\[([A-Z0-9_,\-\s]+)\]", normalized):
            for candidate in match.split(","):
                candidate = candidate.strip().upper()
                if self._is_likely_attribute_id(candidate):
                    required_ids.add(candidate)

        if re.search(r"\bmodelo\b", normalized, flags=re.IGNORECASE):
            required_ids.add("MODEL")
        return required_ids

    def _is_false_brand_mismatch_lesson(self, lesson: str) -> bool:
        match = re.search(r"vs\s+'([^']+)'", lesson, flags=re.IGNORECASE)
        if not match:
            return False
        candidate = self._normalize_lesson(match.group(1)).strip(" -_,.")
        return candidate in self._generic_title_tokens

    def _append_unique(self, values: list[str], value: str) -> None:
        text = str(value or "").strip()
        if text and text not in values:
            values.append(text)

    def _build_shipping_account_blockers(
        self,
        *,
        requires_free_shipping: bool,
        has_shipping_mode_issue: bool,
    ) -> list[str]:
        if requires_free_shipping and has_shipping_mode_issue:
            return [
                (
                    "Mercado Livre shipping policy is blocking publish for this seller/context: "
                    "free shipping is mandatory and the seller shipping mode settings must be updated "
                    "in Mercado Livre before retrying."
                )
            ]
        if requires_free_shipping:
            return [
                (
                    "Mercado Livre is forcing free shipping for this listing context. "
                    "Review the seller shipping policy in Mercado Livre because the draft cannot remove that requirement."
                )
            ]
        if has_shipping_mode_issue:
            return [
                (
                    "Mercado Livre shipping mode configuration is blocking publish for this seller account. "
                    "Update the account shipping settings in Mercado Livre before retrying."
                )
            ]
        return []

    def _gtin_requirement_context_matches(
        self,
        *,
        item_context: dict[str, Any],
        record_context: dict[str, Any],
    ) -> bool:
        item_category = str(item_context.get("category_id") or "").strip()
        record_category = str(record_context.get("category_id") or "").strip()
        if item_category and record_category and item_category != record_category:
            return False

        item_brand = str(item_context.get("brand") or "").strip().upper()
        record_brand = str(record_context.get("brand") or "").strip().upper()
        item_brand_is_generic = self._context_brand_is_generic(item_context)
        record_brand_is_generic = self._context_brand_is_generic(record_context)
        item_model = str(item_context.get("model") or "").strip().upper()
        record_model = str(record_context.get("model") or "").strip().upper()
        item_model_is_low_signal = self._context_model_is_low_signal(item_context)
        record_model_is_low_signal = self._context_model_is_low_signal(record_context)
        item_has_strong_brand = bool(item_brand and not item_brand_is_generic)
        record_has_strong_brand = bool(record_brand and not record_brand_is_generic)
        item_has_strong_model = bool(item_model and not item_model_is_low_signal)
        record_has_strong_model = bool(record_model and not record_model_is_low_signal)

        # Historical GTIN blockers are only trustworthy when the current item has
        # a reasonably strong identity signal beyond the category alone.
        if not item_has_strong_brand and not item_has_strong_model:
            return False

        if item_has_strong_brand:
            if not record_has_strong_brand or item_brand != record_brand:
                return False
        elif item_brand:
            return False

        if item_has_strong_model:
            if not record_has_strong_model or item_model != record_model:
                return False
        elif item_model:
            return False

        # Do not let a product-specific GTIN lesson leak from a strong model record
        # onto a brand-only item, or from a strong brand record onto a weak/generic brand.
        if not item_has_strong_model and record_has_strong_model:
            return False
        if not item_has_strong_brand and record_has_strong_brand:
            return False

        return True

    def _title_brand(self, raw_title: str) -> str:
        match = re.match(r"([A-Za-z0-9]+)", raw_title)
        if not match:
            return ""
        token = match.group(1)
        if token.isdigit():
            return ""
        return token.upper()

    def _title_model(self, raw_title: str, brand: str) -> str:
        normalized = str(raw_title or "").replace("_", " ").replace("/", " ").strip()
        if not normalized:
            return ""
        if brand:
            normalized = re.sub(rf"^{re.escape(brand)}[\s\-]*", "", normalized, flags=re.IGNORECASE)
        match = re.search(r"\b([A-Za-z]*\d+[A-Za-z0-9\-]*)\b", normalized)
        return match.group(1).upper() if match else ""

    def _is_generic_brand(self, raw_brand: str) -> bool:
        normalized = self._normalize_lesson(str(raw_brand or "")).strip(" -_,.").upper()
        if not normalized:
            return False
        if normalized in self._generic_brand_tokens:
            return True
        return normalized.lower() in self._generic_title_tokens

    def _is_low_signal_model(self, raw_model: str) -> bool:
        normalized = str(raw_model or "").strip().upper()
        if not normalized:
            return False
        if len(normalized) <= 1:
            return True
        if normalized.lower() in self._generic_title_tokens:
            return True
        for pattern in self._low_signal_model_patterns:
            if pattern.fullmatch(normalized):
                return True
        return False

    def _context_brand_is_generic(self, context: dict[str, Any]) -> bool:
        if bool(context.get("brand_is_generic")):
            return True
        return self._is_generic_brand(str(context.get("brand") or ""))

    def _context_model_is_low_signal(self, context: dict[str, Any]) -> bool:
        if bool(context.get("model_is_low_signal")):
            return True
        return self._is_low_signal_model(str(context.get("model") or ""))
