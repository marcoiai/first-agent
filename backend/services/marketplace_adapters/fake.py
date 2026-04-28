from __future__ import annotations

from copy import deepcopy
from typing import Any

from schemas import ListingContext, ListingWorkflowRequest
from services.marketplace_adapter import MarketplaceAdapter


class FakeMarketplaceAdapter(MarketplaceAdapter):
    marketplace_name = "fake"
    _store: dict[str, dict[str, Any]] = {}

    def _seed_item(self, listing_id: str) -> dict[str, Any]:
        seed = sum(ord(char) for char in listing_id)
        price = round(80 + (seed % 120) + 0.9, 2)
        stock = 3 + (seed % 15)
        category = ["audio", "home", "gaming", "electronics"][seed % 4]
        item = {
            "id": listing_id,
            "title": f"Demo Listing {listing_id}",
            "category": category,
            "price": price,
            "available_stock": stock,
            "attributes": {
                "brand": "DemoBrand",
                "condition": "new",
                "origin": "fake-adapter",
            },
            "description_plain_text": (
                "Demo marketplace listing used for autonomous execution testing."
            ),
            "buyer_replies": [],
            "activity_log": [],
            "engagement_hint": {
                "views_last_7d": 40 + (seed % 200),
                "sales_last_30d": 1 + (seed % 12),
            },
        }
        self._store[listing_id] = item
        return item

    def _get_item(self, listing_id: str) -> dict[str, Any]:
        return self._store.setdefault(listing_id, self._seed_item(listing_id))

    async def get_listing(self, listing_id: str) -> dict[str, Any]:
        return deepcopy(self._get_item(listing_id))

    async def list_seller_listing_ids(
        self,
        seller_id: str | None = None,
        limit: int = 20,
    ) -> list[str]:
        prefix = (seller_id or "DEMO").upper()
        listing_ids = [f"{prefix}-{index:03d}" for index in range(1, max(limit, 1) + 1)]
        for listing_id in listing_ids:
            self._get_item(listing_id)
        return listing_ids

    async def update_price(self, listing_id: str, new_price: float) -> dict[str, Any]:
        item = self._get_item(listing_id)
        previous_price = float(item.get("price") or 0)
        item["price"] = round(new_price, 2)
        item["activity_log"].append(
            {
                "type": "price_update",
                "old_price": previous_price,
                "new_price": item["price"],
            }
        )
        return {
            "listing_id": listing_id,
            "old_price": previous_price,
            "new_price": item["price"],
            "applied": True,
        }

    async def update_listing_copy(
        self,
        listing_id: str,
        title: str,
        description: str,
    ) -> dict[str, Any]:
        item = self._get_item(listing_id)
        previous_title = str(item.get("title") or "")
        item["title"] = title
        item["description_plain_text"] = description
        item["activity_log"].append(
            {
                "type": "listing_copy_update",
                "old_title": previous_title,
                "new_title": title,
            }
        )
        return {
            "listing_id": listing_id,
            "old_title": previous_title,
            "new_title": title,
            "applied": True,
        }

    async def reply_to_buyer(self, listing_id: str, reply: str) -> dict[str, Any]:
        item = self._get_item(listing_id)
        item["buyer_replies"].append(reply)
        item["activity_log"].append(
            {
                "type": "buyer_reply",
                "reply": reply,
                "reply_count": len(item["buyer_replies"]),
            }
        )
        return {
            "listing_id": listing_id,
            "reply": reply,
            "reply_count": len(item["buyer_replies"]),
            "applied": True,
        }

    def to_listing_context(
        self,
        item: dict[str, Any],
        payload: ListingWorkflowRequest,
    ) -> ListingContext:
        engagement_hint = item.get("engagement_hint", {})
        attributes = dict(item.get("attributes", {}))
        if item.get("description_plain_text"):
            attributes["description_plain_text"] = item["description_plain_text"]
        if item.get("buyer_replies"):
            attributes["buyer_reply_count"] = len(item["buyer_replies"])
        return ListingContext(
            marketplace=self.marketplace_name,
            listing_id=str(item.get("id") or payload.listing_id),
            title=item.get("title") or f"Demo Listing {payload.listing_id}",
            category=str(item.get("category") or "demo"),
            price=float(item.get("price") or 0),
            cost=payload.cost,
            available_stock=int(item.get("available_stock") or 0),
            competitor_prices=payload.competitor_prices,
            views_last_7d=payload.views_last_7d or int(engagement_hint.get("views_last_7d", 0)),
            sales_last_30d=payload.sales_last_30d or int(engagement_hint.get("sales_last_30d", 0)),
            conversion_rate=payload.conversion_rate,
            attributes=attributes,
        )
