from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from models import AgentProfile, BuyerQuestionLog, ListingEvaluation, ListingSnapshot, PricingDecision
from schemas import (
    AGENT_SCOPE_VALUES,
    AgentProfileCreate,
    AgentProfileUpdate,
    BuyerQuestionRequest,
    BuyerQuestionResponse,
    ListingContext,
    ListingDecisionRequest,
    ListingDecisionResponse,
    PricingRecommendation,
    PricingRecommendationRequest,
)


class ListingRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create_snapshot(self, listing: ListingContext) -> ListingSnapshot:
        snapshot = ListingSnapshot(
            marketplace=listing.marketplace,
            external_listing_id=listing.listing_id,
            title=listing.title,
            category=listing.category,
            current_price=listing.price,
            cost=listing.cost,
            available_stock=listing.available_stock,
            competitor_prices=listing.competitor_prices,
            views_last_7d=listing.views_last_7d,
            sales_last_30d=listing.sales_last_30d,
            conversion_rate=listing.conversion_rate,
            attributes=listing.attributes,
        )
        self.session.add(snapshot)
        self.session.flush()
        return snapshot

    def log_pricing_decision(
        self,
        snapshot_id: str,
        request: PricingRecommendationRequest,
        recommendation: PricingRecommendation,
    ) -> PricingDecision:
        decision = PricingDecision(
            listing_snapshot_id=snapshot_id,
            min_margin_percent=request.min_margin_percent,
            target_position=request.target_position,
            recommended_price=recommendation.recommended_price,
            expected_margin_percent=recommendation.expected_margin_percent,
            confidence=recommendation.confidence,
            source=recommendation.source,
            rationale=recommendation.rationale,
        )
        self.session.add(decision)
        self.session.flush()
        return decision

    def log_listing_evaluation(
        self,
        snapshot_id: str,
        request: ListingDecisionRequest,
        response: ListingDecisionResponse,
    ) -> ListingEvaluation:
        evaluation = ListingEvaluation(
            listing_snapshot_id=snapshot_id,
            business_goal=request.business_goal,
            summary=response.summary,
            actions=response.actions,
            risks=response.risks,
            pricing_source=response.pricing.source,
            source=response.source,
        )
        self.session.add(evaluation)
        self.session.flush()
        return evaluation

    def log_buyer_question(
        self,
        snapshot_id: str,
        request: BuyerQuestionRequest,
        response: BuyerQuestionResponse,
    ) -> BuyerQuestionLog:
        question_log = BuyerQuestionLog(
            listing_snapshot_id=snapshot_id,
            buyer_question=request.buyer_question,
            tone=request.tone,
            reply=response.reply,
            follow_up_actions=response.follow_up_actions,
            source=response.source,
        )
        self.session.add(question_log)
        self.session.flush()
        return question_log


class AgentProfileRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def ensure_storage(self) -> None:
        bind = self.session.get_bind()
        AgentProfile.__table__.create(bind=bind, checkfirst=True)

        inspector = inspect(bind)
        columns = {column["name"] for column in inspector.get_columns(AgentProfile.__tablename__)}
        if "active_scopes" not in columns:
            if bind.dialect.name == "postgresql":
                self.session.execute(
                    text(
                        "ALTER TABLE agent_profiles "
                        "ADD COLUMN active_scopes JSONB NOT NULL DEFAULT '[]'::jsonb"
                    )
                )
            else:
                self.session.execute(
                    text(
                        "ALTER TABLE agent_profiles "
                        "ADD COLUMN active_scopes JSON NOT NULL DEFAULT '[]'"
                    )
                )
            self.session.flush()

        self._migrate_profile_scope_state()

    def list_profiles(self) -> list[AgentProfile]:
        return (
            self.session.query(AgentProfile)
            .order_by(AgentProfile.is_active.desc(), AgentProfile.updated_at.desc(), AgentProfile.name.asc())
            .all()
        )

    def get_profile(self, profile_id: str) -> AgentProfile | None:
        return self.session.get(AgentProfile, profile_id)

    def create_profile(self, payload: AgentProfileCreate) -> AgentProfile:
        requested_scopes = self._normalize_requested_scopes(
            payload.active_scopes,
            legacy_is_active=payload.is_active,
        )
        if not payload.enabled:
            requested_scopes = []

        total_profiles = self.session.query(AgentProfile).count()
        if total_profiles == 0 and not requested_scopes:
            requested_scopes = list(AGENT_SCOPE_VALUES)

        profile = AgentProfile(
            name=payload.name,
            description=payload.description,
            system_prompt=payload.system_prompt,
            business_goal=payload.business_goal,
            tone=payload.tone,
            policy_mode=payload.policy_mode,
            min_margin_percent=payload.min_margin_percent,
            target_position=payload.target_position,
            max_price_change_percent=payload.max_price_change_percent,
            enabled=payload.enabled,
            is_active=False,
            active_scopes=[],
        )
        self.session.add(profile)
        self.session.flush()
        self._set_active_scopes(profile, requested_scopes)
        return profile

    def update_profile(self, profile: AgentProfile, payload: AgentProfileUpdate) -> AgentProfile:
        updates = payload.model_dump(exclude_unset=True)
        requested_scopes = updates.pop("active_scopes", None)
        legacy_is_active = updates.pop("is_active", None)
        for field, value in updates.items():
            setattr(profile, field, value)

        if requested_scopes is not None or legacy_is_active is not None or profile.enabled is False:
            normalized_scopes = (
                self._normalize_requested_scopes(requested_scopes, legacy_is_active)
                if requested_scopes is not None or legacy_is_active is not None
                else list(profile.active_scopes or [])
            )
            if profile.enabled is False:
                normalized_scopes = []
            self._set_active_scopes(profile, normalized_scopes)
        else:
            profile.active_scopes = self._normalize_scopes(profile.active_scopes)
            profile.is_active = bool(profile.active_scopes)
        self.session.flush()
        return profile

    def activate_profile(self, profile: AgentProfile, scopes: list[str] | None = None) -> AgentProfile:
        profile.enabled = True
        normalized_scopes = self._normalize_requested_scopes(
            scopes if scopes is not None else profile.active_scopes,
            legacy_is_active=scopes is None,
        )
        self._set_active_scopes(profile, normalized_scopes)
        self.session.flush()
        return profile

    def delete_profile(self, profile: AgentProfile) -> None:
        self.session.delete(profile)
        self.session.flush()
        self._ensure_scope_coverage()
        self.session.flush()

    def get_active_profile(self, scope: str) -> AgentProfile | None:
        normalized_scope = self._normalize_scopes([scope])
        if not normalized_scope:
            return None
        target = normalized_scope[0]
        for profile in self.list_profiles():
            if target in self._normalize_scopes(profile.active_scopes):
                return profile
        return None

    def _normalize_scopes(self, scopes: list[str] | None) -> list[str]:
        normalized: list[str] = []
        for scope in scopes or []:
            if scope in AGENT_SCOPE_VALUES and scope not in normalized:
                normalized.append(scope)
        return normalized

    def _normalize_requested_scopes(
        self,
        scopes: list[str] | None,
        legacy_is_active: bool | None = None,
    ) -> list[str]:
        normalized_scopes = self._normalize_scopes(scopes)
        if normalized_scopes:
            return normalized_scopes
        if legacy_is_active:
            return list(AGENT_SCOPE_VALUES)
        return []

    def _set_active_scopes(self, profile: AgentProfile, scopes: list[str]) -> None:
        normalized_scopes = self._normalize_scopes(scopes)
        if normalized_scopes:
            for other in self.session.query(AgentProfile).filter(AgentProfile.id != profile.id).all():
                other_scopes = self._normalize_scopes(other.active_scopes)
                next_scopes = [scope for scope in other_scopes if scope not in normalized_scopes]
                if next_scopes != other_scopes:
                    other.active_scopes = next_scopes
                    other.is_active = bool(next_scopes)

        profile.active_scopes = normalized_scopes
        profile.is_active = bool(normalized_scopes)

    def _migrate_profile_scope_state(self) -> None:
        profiles = self.session.query(AgentProfile).all()
        if not profiles:
            return

        changed = False
        any_scoped_profile = False
        for profile in profiles:
            normalized_scopes = self._normalize_scopes(profile.active_scopes)
            if profile.is_active and not normalized_scopes:
                normalized_scopes = list(AGENT_SCOPE_VALUES)
            if normalized_scopes != list(profile.active_scopes or []):
                profile.active_scopes = normalized_scopes
                changed = True
            expected_active = bool(normalized_scopes)
            if profile.is_active != expected_active:
                profile.is_active = expected_active
                changed = True
            if expected_active:
                any_scoped_profile = True

        if not any_scoped_profile:
            replacement = next((profile for profile in profiles if profile.enabled), profiles[0])
            replacement.active_scopes = list(AGENT_SCOPE_VALUES)
            replacement.is_active = True
            changed = True

        if changed:
            self.session.flush()

    def _ensure_scope_coverage(self) -> None:
        profiles = self.session.query(AgentProfile).order_by(AgentProfile.updated_at.desc()).all()
        if not profiles:
            return

        by_scope = {scope: False for scope in AGENT_SCOPE_VALUES}
        for profile in profiles:
            for scope in self._normalize_scopes(profile.active_scopes):
                by_scope[scope] = True

        missing_scopes = [scope for scope, present in by_scope.items() if not present]
        if not missing_scopes:
            return

        replacement = next((profile for profile in profiles if profile.enabled), profiles[0])
        next_scopes = self._normalize_scopes(replacement.active_scopes) + missing_scopes
        self._set_active_scopes(replacement, next_scopes)


class RecordsRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list_snapshots(self, limit: int = 100) -> list[dict]:
        snapshots = (
            self.session.query(ListingSnapshot)
            .order_by(ListingSnapshot.created_at.desc())
            .limit(limit)
            .all()
        )
        return [
            {
                "id": snapshot.id,
                "marketplace": snapshot.marketplace,
                "external_listing_id": snapshot.external_listing_id,
                "title": snapshot.title,
                "category": snapshot.category,
                "current_price": snapshot.current_price,
                "cost": snapshot.cost,
                "available_stock": snapshot.available_stock,
                "created_at": snapshot.created_at,
                "updated_at": snapshot.updated_at,
            }
            for snapshot in snapshots
        ]

    def list_pricing_decisions(self, limit: int = 100) -> list[dict]:
        rows = (
            self.session.query(PricingDecision, ListingSnapshot)
            .join(ListingSnapshot, ListingSnapshot.id == PricingDecision.listing_snapshot_id)
            .order_by(PricingDecision.created_at.desc())
            .limit(limit)
            .all()
        )
        return [
            {
                "id": decision.id,
                "listing_snapshot_id": decision.listing_snapshot_id,
                "marketplace": snapshot.marketplace,
                "listing_title": snapshot.title,
                "external_listing_id": snapshot.external_listing_id,
                "recommended_price": decision.recommended_price,
                "expected_margin_percent": decision.expected_margin_percent,
                "confidence": decision.confidence,
                "source": decision.source,
                "target_position": decision.target_position,
                "min_margin_percent": decision.min_margin_percent,
                "created_at": decision.created_at,
            }
            for decision, snapshot in rows
        ]

    def list_evaluations(self, limit: int = 100) -> list[dict]:
        rows = (
            self.session.query(ListingEvaluation, ListingSnapshot)
            .join(ListingSnapshot, ListingSnapshot.id == ListingEvaluation.listing_snapshot_id)
            .order_by(ListingEvaluation.created_at.desc())
            .limit(limit)
            .all()
        )
        return [
            {
                "id": evaluation.id,
                "listing_snapshot_id": evaluation.listing_snapshot_id,
                "marketplace": snapshot.marketplace,
                "listing_title": snapshot.title,
                "external_listing_id": snapshot.external_listing_id,
                "business_goal": evaluation.business_goal,
                "summary": evaluation.summary,
                "pricing_source": evaluation.pricing_source,
                "source": evaluation.source,
                "created_at": evaluation.created_at,
            }
            for evaluation, snapshot in rows
        ]

    def list_buyer_question_logs(self, limit: int = 100) -> list[dict]:
        rows = (
            self.session.query(BuyerQuestionLog, ListingSnapshot)
            .join(ListingSnapshot, ListingSnapshot.id == BuyerQuestionLog.listing_snapshot_id)
            .order_by(BuyerQuestionLog.created_at.desc())
            .limit(limit)
            .all()
        )
        return [
            {
                "id": log.id,
                "listing_snapshot_id": log.listing_snapshot_id,
                "marketplace": snapshot.marketplace,
                "listing_title": snapshot.title,
                "external_listing_id": snapshot.external_listing_id,
                "buyer_question": log.buyer_question,
                "tone": log.tone,
                "reply": log.reply,
                "source": log.source,
                "created_at": log.created_at,
            }
            for log, snapshot in rows
        ]
