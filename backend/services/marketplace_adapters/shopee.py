import re
from typing import Any

from fastapi import HTTPException

from config import get_settings
from schemas import ListingContext, ListingWorkflowRequest
from services.marketplace_adapter import MarketplaceAdapter
from services.marketplace_source_import_service import MarketplaceSourceImportService


class ShopeeAdapter(MarketplaceAdapter):
    marketplace_name = "shopee"
    _listing_pair_pattern = re.compile(r"^\s*(\d+)\s*[/:\-]\s*(\d+)\s*$")

    def __init__(
        self,
        source_import_service: MarketplaceSourceImportService | None = None,
    ) -> None:
        self.settings = get_settings()
        self.source_import_service = source_import_service or MarketplaceSourceImportService()

    def _normalize_listing_reference(self, listing_id: str) -> str:
        raw_listing_id = str(listing_id or "").strip()
        if not raw_listing_id:
            raise HTTPException(status_code=422, detail="Shopee listing_id is required.")

        if raw_listing_id.startswith(("http://", "https://")):
            canonical_url = self.source_import_service._canonical_product_url(raw_listing_id)
            if canonical_url:
                return canonical_url
        else:
            pair_match = self._listing_pair_pattern.match(raw_listing_id)
            if pair_match:
                shop_id, item_id = pair_match.groups()
                return f"https://shopee.com.br/product/{shop_id}/{item_id}"
            if raw_listing_id.startswith("shopee."):
                canonical_url = self.source_import_service._canonical_product_url(f"https://{raw_listing_id}")
                if canonical_url:
                    return canonical_url

        raise HTTPException(
            status_code=422,
            detail=(
                "Shopee listing_id must be a Shopee product URL like "
                "'https://shopee.com.br/product/{shop_id}/{item_id}' or a "
                "'shop_id/item_id' pair."
            ),
        )

    @staticmethod
    def _extract_shop_and_item_ids(product_url: str) -> tuple[str | None, str | None]:
        match = re.search(r"/product/(\d+)/(\d+)", str(product_url or "").strip(), flags=re.IGNORECASE)
        if not match:
            return None, None
        return match.group(1), match.group(2)

    async def get_listing(self, listing_id: str) -> dict[str, Any]:
        product_url = self._normalize_listing_reference(listing_id)
        html_text, final_url = await self.source_import_service._fetch_source_page(product_url, purpose="import")
        canonical_url = self.source_import_service._canonical_product_url(final_url) or product_url
        extracted = self.source_import_service._extract_page_data(html_text, canonical_url)

        title = str(extracted.get("title") or "").strip() or self.source_import_service._guess_product_title_from_url(
            canonical_url
        )
        if not title:
            raise HTTPException(
                status_code=422,
                detail="The Shopee product page did not expose a usable title for this listing.",
            )

        raw_price = extracted.get("price")
        if not isinstance(raw_price, (int, float)) or float(raw_price) <= 0:
            raise HTTPException(
                status_code=422,
                detail=(
                    "The Shopee product page did not expose a reliable numeric price for this listing. "
                    "Use a public product URL with a visible price."
                ),
            )

        shop_id, item_id = self._extract_shop_and_item_ids(canonical_url)
        currency_id = str(extracted.get("currency_id") or "").strip().upper()
        images = [
            str(image).strip()
            for image in extracted.get("images", [])
            if str(image).strip()
        ]

        return {
            "item_id": item_id or listing_id,
            "shop_id": shop_id,
            "item_name": title,
            "category_id": str(extracted.get("category_id") or "unknown"),
            "price_info": {
                "current_price": round(float(raw_price), 2),
                "currency": currency_id or None,
            },
            "stock_info": {
                "seller_stock": int(extracted.get("stock") or 0),
            },
            "image_info": {
                "image_url_list": images,
            },
            "source_url": canonical_url,
            "attributes": {
                "brand": str(extracted.get("brand") or "").strip() or None,
                "model": str(extracted.get("model") or "").strip() or None,
                "description_plain_text": str(extracted.get("description") or "").strip() or None,
                "currency_id": currency_id or None,
                "pictures": [{"source": image} for image in images],
                "source_url": canonical_url,
                "public_listing": True,
            },
        }

    async def list_seller_listing_ids(
        self,
        seller_id: str | None = None,
        limit: int = 20,
    ) -> list[str]:
        raise NotImplementedError(
            "Shopee seller listing sync is not implemented yet. The current Shopee adapter only supports public product URLs or shop_id/item_id pairs for read-only evaluation."
        )

    def to_listing_context(
        self,
        item: dict[str, Any],
        payload: ListingWorkflowRequest,
    ) -> ListingContext:
        attributes = dict(item.get("attributes") or {})
        attributes.setdefault("shop_id", item.get("shop_id"))
        attributes.setdefault("source_url", item.get("source_url"))
        attributes.setdefault("price_currency", item.get("price_info", {}).get("currency"))
        if item.get("image_info", {}).get("image_url_list"):
            attributes.setdefault(
                "pictures",
                [{"source": image} for image in item["image_info"]["image_url_list"]],
            )
        return ListingContext(
            marketplace=self.marketplace_name,
            listing_id=str(item.get("item_id") or payload.listing_id),
            title=item.get("item_name") or "Untitled listing",
            category=str(item.get("category_id") or "unknown"),
            price=float(item.get("price_info", {}).get("current_price") or 0),
            cost=payload.cost,
            available_stock=int(item.get("stock_info", {}).get("seller_stock", 0)),
            competitor_prices=payload.competitor_prices,
            views_last_7d=payload.views_last_7d,
            sales_last_30d=payload.sales_last_30d,
            conversion_rate=payload.conversion_rate,
            attributes=attributes,
        )
