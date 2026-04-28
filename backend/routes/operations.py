import asyncio

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from db import get_db_session
from schemas import (
    DirectListingWorkflowRequest,
    MarketplaceGtinScanJobResponse,
    MarketplaceGtinScanRequest,
    MarketplaceGtinScanResponse,
    SellerSyncRequest,
    SellerSyncResponse,
    ListingWorkflowRequest,
    ListingWorkflowResponse,
)
from services.operator_service import OperatorService


router = APIRouter(prefix="/operations", tags=["operations"])
service = OperatorService()


@router.post("/evaluate-marketplace-listing", response_model=ListingWorkflowResponse)
async def evaluate_marketplace_listing(
    payload: ListingWorkflowRequest,
    session: Session = Depends(get_db_session),
) -> ListingWorkflowResponse:
    return await service.evaluate_listing_from_marketplace(payload, session)


@router.post("/evaluate-direct-listing", response_model=ListingWorkflowResponse)
async def evaluate_direct_listing(
    payload: DirectListingWorkflowRequest,
    session: Session = Depends(get_db_session),
) -> ListingWorkflowResponse:
    return await service.evaluate_direct_listing(payload, session)


@router.post("/sync-seller-listings", response_model=SellerSyncResponse)
async def sync_seller_listings(
    payload: SellerSyncRequest,
    session: Session = Depends(get_db_session),
) -> SellerSyncResponse:
    return await service.sync_seller_listings(payload, session)


@router.post("/scan-seller-gtin", response_model=MarketplaceGtinScanResponse)
def scan_seller_gtin(
    payload: MarketplaceGtinScanRequest,
) -> MarketplaceGtinScanResponse:
    return asyncio.run(service.scan_seller_gtin(payload))


@router.post("/scan-seller-gtin/jobs", response_model=MarketplaceGtinScanJobResponse)
def start_scan_seller_gtin_job(
    payload: MarketplaceGtinScanRequest,
) -> MarketplaceGtinScanJobResponse:
    return service.start_gtin_scan_job(payload)


@router.get("/scan-seller-gtin/jobs/{job_id}", response_model=MarketplaceGtinScanJobResponse)
def get_scan_seller_gtin_job(
    job_id: str,
    include_result: bool = Query(default=False),
) -> MarketplaceGtinScanJobResponse:
    return service.get_gtin_scan_job(job_id, include_result=include_result)
