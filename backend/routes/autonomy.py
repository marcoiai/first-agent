from fastapi import APIRouter

from schemas import AutonomyRunRequest, AutonomyRunResponse
from services.autonomy_service import AutonomyService


router = APIRouter(prefix="/autonomy", tags=["autonomy"])
service = AutonomyService()


@router.post("/run", response_model=AutonomyRunResponse)
async def run_autonomy(payload: AutonomyRunRequest) -> AutonomyRunResponse:
    return await service.run(payload)
