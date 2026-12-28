from datetime import datetime
from typing import Literal

from pydantic import Field

from app.schemas.common import APIModel


class LivenessResponse(APIModel):
    status: Literal["ok"] = "ok"
    service: str
    version: str
    build_sha: str
    timestamp: datetime


class DependencyCheck(APIModel):
    status: Literal["ok", "error", "skipped"]
    latency_ms: float = Field(ge=0)


class ReadinessResponse(APIModel):
    status: Literal["ready", "not_ready"]
    service: str
    version: str
    timestamp: datetime
    checks: dict[str, DependencyCheck]
