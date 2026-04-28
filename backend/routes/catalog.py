from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from db import get_db_session
from schemas import (
    MarketplaceIdeaDraftRequest,
    MarketplaceIdeaDraftResponse,
    MarketplaceListingDraftRequest,
    MarketplaceListingDraftResponse,
    MarketplaceListingPublishRequest,
    MarketplaceListingPublishResponse,
    MarketplaceProductRecordRequest,
    MarketplaceSourceImportRequest,
    MarketplaceSourceImportResponse,
    ProductRecordRequest,
    ProductRecordResponse,
)
from services.catalog_service import CatalogService


router = APIRouter(prefix="/catalog", tags=["catalog"])
service = CatalogService()


@router.post("/record-product", response_model=ProductRecordResponse)
async def record_product(
    payload: ProductRecordRequest,
    session: Session = Depends(get_db_session),
) -> ProductRecordResponse:
    return await service.record_product(payload, session=session)


@router.post("/record-marketplace-product", response_model=ProductRecordResponse)
async def record_marketplace_product(
    payload: MarketplaceProductRecordRequest,
    session: Session = Depends(get_db_session),
) -> ProductRecordResponse:
    return await service.record_product_from_marketplace(payload, session=session)


@router.post("/draft-marketplace-listing", response_model=MarketplaceListingDraftResponse)
async def draft_marketplace_listing(
    payload: MarketplaceListingDraftRequest,
) -> MarketplaceListingDraftResponse:
    return await service.draft_marketplace_listing(payload)


@router.post("/draft-marketplace-idea", response_model=MarketplaceIdeaDraftResponse)
async def draft_marketplace_idea(
    payload: MarketplaceIdeaDraftRequest,
) -> MarketplaceIdeaDraftResponse:
    return await service.draft_marketplace_idea(payload)


@router.post("/import-marketplace-source", response_model=MarketplaceSourceImportResponse)
async def import_marketplace_source(
    payload: MarketplaceSourceImportRequest,
) -> MarketplaceSourceImportResponse:
    return await service.import_marketplace_source(payload)


@router.post("/validate-marketplace-listing", response_model=MarketplaceListingPublishResponse)
async def validate_marketplace_listing(
    payload: MarketplaceListingPublishRequest,
) -> MarketplaceListingPublishResponse:
    return await service.validate_marketplace_listing(payload)


@router.post("/publish-marketplace-listing", response_model=MarketplaceListingPublishResponse)
async def publish_marketplace_listing(
    payload: MarketplaceListingPublishRequest,
) -> MarketplaceListingPublishResponse:
    return await service.publish_marketplace_listing(payload)
