from datetime import UTC, datetime

from fastapi import APIRouter, Request, Response, status

from app.schemas.health import LivenessResponse, ReadinessResponse
from app.services.health import HealthService

router = APIRouter(tags=["health"])


@router.get("/health/live", response_model=LivenessResponse)
async def liveness(request: Request) -> LivenessResponse:
    settings = request.app.state.settings
    return LivenessResponse(
        service=settings.app_name,
        version=settings.app_version,
        build_sha=settings.build_sha,
        timestamp=datetime.now(UTC),
    )


@router.get("/health/ready", response_model=ReadinessResponse)
async def readiness(request: Request, response: Response) -> ReadinessResponse:
    service = HealthService(
        request.app.state.settings,
        request.app.state.database,
        request.app.state.redis,
    )
    ready, result = await service.readiness()
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return result
