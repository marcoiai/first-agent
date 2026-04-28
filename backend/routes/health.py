from fastapi import APIRouter

from db import check_database_health
from schemas import HealthResponse
from services.marketplace_listing_learning_service import MarketplaceListingLearningService
from services.openai_service import is_ai_enabled, is_openai_available, is_openai_configured


router = APIRouter(tags=["health"])
learning_service = MarketplaceListingLearningService()


@router.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    db_ok, db_message = check_database_health()
    learning_stats = learning_service.get_stats()
    return HealthResponse(
        status="ok" if db_ok else "degraded",
        database=db_message if not db_ok else "ok",
        ai_enabled=is_ai_enabled(),
        openai_configured=is_openai_configured(),
        openai_available=is_openai_available(),
        learning_record_count=int(learning_stats.get("record_count") or 0),
        latest_learning_recorded_at=learning_stats.get("latest_recorded_at"),
    )
