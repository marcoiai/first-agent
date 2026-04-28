from __future__ import annotations

from sqlalchemy.orm import Session

from models import AgentProfile
from repositories import AgentProfileRepository
from schemas import AGENT_SCOPE_VALUES, AgentProfileCreate, AgentProfileResponse, AgentProfileUpdate


DEFAULT_AGENT_PROFILE = AgentProfileCreate(
    name="Default Operator",
    description="Baseline autonomous marketplace operator for pricing, replies, and listing improvements.",
    system_prompt=(
        "You are an autonomous marketplace operations agent. Protect contribution margin, "
        "improve conversion, keep buyer communication helpful, and prefer reversible changes."
    ),
    business_goal="maximize_profit_and_engagement",
    tone="helpful",
    policy_mode="suggest",
    min_margin_percent=10.0,
    target_position="competitive",
    max_price_change_percent=8.0,
    enabled=True,
    active_scopes=list(AGENT_SCOPE_VALUES),
    is_active=True,
)


class AgentProfileService:
    def __init__(self) -> None:
        self.default_profile = DEFAULT_AGENT_PROFILE

    def list_profiles(self, session: Session) -> list[AgentProfileResponse]:
        repository = AgentProfileRepository(session)
        repository.ensure_storage()
        if not repository.list_profiles():
            repository.create_profile(self.default_profile)
            session.commit()
        return [AgentProfileResponse.model_validate(profile) for profile in repository.list_profiles()]

    def get_profile(self, profile_id: str, session: Session) -> AgentProfileResponse:
        repository = AgentProfileRepository(session)
        repository.ensure_storage()
        profile = repository.get_profile(profile_id)
        if profile is None:
            raise ValueError(f"Agent profile '{profile_id}' was not found.")
        return AgentProfileResponse.model_validate(profile)

    def create_profile(self, payload: AgentProfileCreate, session: Session) -> AgentProfileResponse:
        repository = AgentProfileRepository(session)
        repository.ensure_storage()
        profile = repository.create_profile(payload)
        session.commit()
        session.refresh(profile)
        return AgentProfileResponse.model_validate(profile)

    def update_profile(
        self,
        profile_id: str,
        payload: AgentProfileUpdate,
        session: Session,
    ) -> AgentProfileResponse:
        repository = AgentProfileRepository(session)
        repository.ensure_storage()
        profile = repository.get_profile(profile_id)
        if profile is None:
            raise ValueError(f"Agent profile '{profile_id}' was not found.")
        repository.update_profile(profile, payload)
        session.commit()
        session.refresh(profile)
        return AgentProfileResponse.model_validate(profile)

    def activate_profile(
        self,
        profile_id: str,
        scopes: list[str] | None,
        session: Session,
    ) -> AgentProfileResponse:
        repository = AgentProfileRepository(session)
        repository.ensure_storage()
        profile = repository.get_profile(profile_id)
        if profile is None:
            raise ValueError(f"Agent profile '{profile_id}' was not found.")
        repository.activate_profile(profile, scopes=scopes)
        session.commit()
        session.refresh(profile)
        return AgentProfileResponse.model_validate(profile)

    def delete_profile(self, profile_id: str, session: Session) -> None:
        repository = AgentProfileRepository(session)
        repository.ensure_storage()
        profile = repository.get_profile(profile_id)
        if profile is None:
            raise ValueError(f"Agent profile '{profile_id}' was not found.")
        repository.delete_profile(profile)
        session.commit()
        self._ensure_default_profile(repository)
        session.commit()

    def _ensure_default_profile(self, repository: AgentProfileRepository) -> AgentProfile:
        existing = repository.list_profiles()
        if existing:
            return existing[0]
        return repository.create_profile(self.default_profile)
