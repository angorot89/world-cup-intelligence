from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, require_idempotency_key, require_roles
from app.core.config import Environment
from app.database.session import get_session
from app.models.auth import ROLE_ANALYST, User
from app.schemas.product import (
    BacktestCandidateList,
    BacktestCreate,
    BacktestList,
    BacktestRead,
    CalibrationRead,
    EvaluationRead,
    MetricsSummary,
)
from app.services.backtests import BacktestService
from app.services.product_queries import ProductQueryService

router = APIRouter(prefix="/backtests", tags=["backtests"])
analyst = require_roles(ROLE_ANALYST)


@router.get("/matches", response_model=BacktestCandidateList)
async def blind_match_candidates(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, alias="pageSize", ge=1, le=100),
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> BacktestCandidateList:
    return await ProductQueryService(session).backtest_candidates(
        page=page, page_size=page_size
    )


@router.get("/metrics", response_model=MetricsSummary)
async def aggregate_metrics(
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> MetricsSummary:
    return await BacktestService(session).metrics()


@router.get("/calibration", response_model=CalibrationRead)
async def calibration(
    bins: int = Query(default=10, ge=2, le=50),
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> CalibrationRead:
    return await BacktestService(session).calibration(bins=bins)


@router.get("", response_model=BacktestList)
async def list_backtests(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, alias="pageSize", ge=1, le=100),
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> BacktestList:
    return await BacktestService(session).list(page=page, page_size=page_size)


@router.post("", response_model=BacktestRead, status_code=status.HTTP_201_CREATED)
async def create_backtest(
    data: BacktestCreate,
    request: Request,
    _: str = Depends(require_idempotency_key),
    actor: User = Depends(analyst),
    session: AsyncSession = Depends(get_session),
) -> BacktestRead:
    return await BacktestService(
        session,
        code_revision=request.app.state.settings.build_sha,
        allow_test_fixtures=(
            request.app.state.settings.environment is Environment.TEST
        ),
    ).create(
        data,
        actor=actor,
        request_id=request.state.request_id,
    )


@router.get("/{backtest_id}", response_model=BacktestRead)
async def backtest_detail(
    backtest_id: uuid.UUID,
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> BacktestRead:
    return await BacktestService(session).get(backtest_id)


@router.post("/{backtest_id}/reveal", response_model=EvaluationRead)
async def reveal_backtest(
    backtest_id: uuid.UUID,
    request: Request,
    _: str = Depends(require_idempotency_key),
    actor: User = Depends(analyst),
    session: AsyncSession = Depends(get_session),
) -> EvaluationRead:
    return await BacktestService(session).reveal(
        backtest_id,
        actor=actor,
        request_id=request.state.request_id,
    )


@router.get("/{backtest_id}/evaluation", response_model=EvaluationRead)
async def backtest_evaluation(
    backtest_id: uuid.UUID,
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> EvaluationRead:
    return await BacktestService(session).evaluation(backtest_id)
