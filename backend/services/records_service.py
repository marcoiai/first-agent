from sqlalchemy.orm import Session

from repositories import RecordsRepository
from schemas import (
    BuyerQuestionLogRecordResponse,
    ListingEvaluationRecordResponse,
    ListingSnapshotRecordResponse,
    PricingDecisionRecordResponse,
)


class RecordsService:
    def list_snapshots(self, session: Session, limit: int = 100) -> list[ListingSnapshotRecordResponse]:
        repository = RecordsRepository(session)
        rows = repository.list_snapshots(limit=limit)
        return [ListingSnapshotRecordResponse.model_validate(row) for row in rows]

    def list_pricing_decisions(
        self,
        session: Session,
        limit: int = 100,
    ) -> list[PricingDecisionRecordResponse]:
        repository = RecordsRepository(session)
        rows = repository.list_pricing_decisions(limit=limit)
        return [PricingDecisionRecordResponse.model_validate(row) for row in rows]

    def list_evaluations(
        self,
        session: Session,
        limit: int = 100,
    ) -> list[ListingEvaluationRecordResponse]:
        repository = RecordsRepository(session)
        rows = repository.list_evaluations(limit=limit)
        return [ListingEvaluationRecordResponse.model_validate(row) for row in rows]

    def list_buyer_question_logs(
        self,
        session: Session,
        limit: int = 100,
    ) -> list[BuyerQuestionLogRecordResponse]:
        repository = RecordsRepository(session)
        rows = repository.list_buyer_question_logs(limit=limit)
        return [BuyerQuestionLogRecordResponse.model_validate(row) for row in rows]
