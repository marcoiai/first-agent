from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from db import get_db_session
from schemas import (
    BuyerQuestionLogRecordResponse,
    ListingEvaluationRecordResponse,
    ListingSnapshotRecordResponse,
    PricingDecisionRecordResponse,
)
from services.records_service import RecordsService


router = APIRouter(prefix="/records", tags=["records"])
service = RecordsService()


@router.get("/snapshots", response_model=list[ListingSnapshotRecordResponse])
async def list_snapshots(
    limit: int = Query(default=100, ge=1, le=500),
    session: Session = Depends(get_db_session),
) -> list[ListingSnapshotRecordResponse]:
    return service.list_snapshots(session, limit=limit)


@router.get("/pricing-decisions", response_model=list[PricingDecisionRecordResponse])
async def list_pricing_decisions(
    limit: int = Query(default=100, ge=1, le=500),
    session: Session = Depends(get_db_session),
) -> list[PricingDecisionRecordResponse]:
    return service.list_pricing_decisions(session, limit=limit)


@router.get("/evaluations", response_model=list[ListingEvaluationRecordResponse])
async def list_evaluations(
    limit: int = Query(default=100, ge=1, le=500),
    session: Session = Depends(get_db_session),
) -> list[ListingEvaluationRecordResponse]:
    return service.list_evaluations(session, limit=limit)


@router.get("/buyer-question-logs", response_model=list[BuyerQuestionLogRecordResponse])
async def list_buyer_question_logs(
    limit: int = Query(default=100, ge=1, le=500),
    session: Session = Depends(get_db_session),
) -> list[BuyerQuestionLogRecordResponse]:
    return service.list_buyer_question_logs(session, limit=limit)
