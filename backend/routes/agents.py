from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from db import get_db_session
from schemas import (
    AgentProfileActivationRequest,
    AgentProfileCreate,
    AgentProfileResponse,
    AgentProfileUpdate,
)
from services.agent_profile_service import AgentProfileService


router = APIRouter(prefix="/agents", tags=["agents"])
service = AgentProfileService()


@router.get("", response_model=list[AgentProfileResponse])
async def list_agent_profiles(session: Session = Depends(get_db_session)) -> list[AgentProfileResponse]:
    return service.list_profiles(session)


@router.get("/{profile_id}", response_model=AgentProfileResponse)
async def get_agent_profile(
    profile_id: str,
    session: Session = Depends(get_db_session),
) -> AgentProfileResponse:
    try:
        return service.get_profile(profile_id, session)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("", response_model=AgentProfileResponse, status_code=status.HTTP_201_CREATED)
async def create_agent_profile(
    payload: AgentProfileCreate,
    session: Session = Depends(get_db_session),
) -> AgentProfileResponse:
    return service.create_profile(payload, session)


@router.patch("/{profile_id}", response_model=AgentProfileResponse)
async def update_agent_profile(
    profile_id: str,
    payload: AgentProfileUpdate,
    session: Session = Depends(get_db_session),
) -> AgentProfileResponse:
    try:
        return service.update_profile(profile_id, payload, session)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{profile_id}/activate", response_model=AgentProfileResponse)
async def activate_agent_profile(
    profile_id: str,
    payload: AgentProfileActivationRequest | None = None,
    session: Session = Depends(get_db_session),
) -> AgentProfileResponse:
    try:
        scopes = payload.scopes if payload is not None else None
        return service.activate_profile(profile_id, scopes, session)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_agent_profile(
    profile_id: str,
    session: Session = Depends(get_db_session),
) -> Response:
    try:
        service.delete_profile(profile_id, session)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
