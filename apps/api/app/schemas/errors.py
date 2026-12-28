from __future__ import annotations

from typing import Any

from pydantic import Field

from app.schemas.common import APIModel


class ValidationIssue(APIModel):
    location: list[str | int]
    message: str
    error_type: str


class ProblemDetail(APIModel):
    type: str = "about:blank"
    title: str
    status: int
    detail: str
    instance: str
    code: str
    request_id: str
    errors: list[ValidationIssue] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
