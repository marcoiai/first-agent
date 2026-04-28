from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from schemas import ListingContext, ListingWorkflowRequest


class MarketplaceAdapter(ABC):
    marketplace_name: str

    @abstractmethod
    async def get_listing(self, listing_id: str) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    async def list_seller_listing_ids(
        self,
        seller_id: str | None = None,
        limit: int = 20,
    ) -> list[str]:
        raise NotImplementedError

    @abstractmethod
    def to_listing_context(
        self,
        item: dict[str, Any],
        payload: ListingWorkflowRequest,
    ) -> ListingContext:
        raise NotImplementedError

    async def update_price(self, listing_id: str, new_price: float) -> dict[str, Any]:
        raise NotImplementedError(
            f"{self.marketplace_name} price updates are not implemented yet."
        )

    async def update_listing_copy(
        self,
        listing_id: str,
        title: str,
        description: str,
    ) -> dict[str, Any]:
        raise NotImplementedError(
            f"{self.marketplace_name} listing copy updates are not implemented yet."
        )

    async def reply_to_buyer(self, listing_id: str, reply: str) -> dict[str, Any]:
        raise NotImplementedError(
            f"{self.marketplace_name} buyer reply actions are not implemented yet."
        )

    async def validate_listing(self, item_payload: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError(
            f"{self.marketplace_name} listing validation is not implemented yet."
        )

    async def create_listing(
        self,
        item_payload: dict[str, Any],
        description_plain_text: str | None = None,
        validate_before_publish: bool = True,
    ) -> dict[str, Any]:
        raise NotImplementedError(
            f"{self.marketplace_name} listing creation is not implemented yet."
        )
