from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_idempotency_key, require_roles
from app.core.config import Environment
from app.database.session import get_session
from app.models.auth import ROLE_ANALYST, User
from app.schemas.product import (
    HeadToHeadRead,
    JobAccepted,
    MatchAvailability,
    MatchDetail,
    MatchDetailedSimulationCreate,
    MatchLineups,
    MatchList,
    MatchMonteCarloCreate,
    MatchSources,
    PredictionCreate,
    PredictionList,
    PredictionPrepareCreate,
    PredictionRead,
)
from app.services.features import BaselineFeatureService
from app.services.predictions import PredictionService
from app.services.product_queries import ProductQueryService
from app.services.simulations import SimulationService

router = APIRouter(prefix="/matches", tags=["matches"])
analyst = require_roles(ROLE_ANALYST)


@router.get("", response_model=MatchList)
async def list_matches(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, alias="pageSize", ge=1, le=100),
    tournament_id: uuid.UUID | None = Query(default=None, alias="tournamentId"),
    match_status: str | None = Query(default=None, alias="status", max_length=32),
    team_id: uuid.UUID | None = Query(default=None, alias="teamId"),
    search: str | None = Query(default=None, min_length=1, max_length=160),
    stage: str | None = Query(default=None, min_length=1, max_length=160),
    confidence: str | None = Query(
        default=None, pattern=r"^(low|medium|high)$"
    ),
    scope: str | None = Query(default=None, pattern=r"^(current|historical)$"),
    before: datetime | None = None,
    after: datetime | None = None,
    session: AsyncSession = Depends(get_session),
) -> MatchList:
    return await ProductQueryService(session).matches(
        page=page,
        page_size=page_size,
        tournament_id=tournament_id,
        match_status=match_status,
        team_id=team_id,
        search=search,
        stage=stage,
        confidence=confidence,
        scope=scope,
        before=before,
        after=after,
    )


@router.get("/{match_id}", response_model=MatchDetail)
async def match_detail(
    match_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> MatchDetail:
    return await ProductQueryService(session).match(match_id)


@router.get("/{match_id}/sources", response_model=MatchSources)
@router.get("/{match_id}/data-sources", response_model=MatchSources, include_in_schema=False)
async def match_sources(
    match_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> MatchSources:
    return await ProductQueryService(session).sources(match_id)


@router.get("/{match_id}/head-to-head", response_model=HeadToHeadRead)
async def match_head_to_head(
    match_id: uuid.UUID,
    limit: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
) -> HeadToHeadRead:
    return await ProductQueryService(session).head_to_head(match_id, limit=limit)


@router.get("/{match_id}/lineups", response_model=MatchLineups)
async def match_lineups(
    match_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> MatchLineups:
    return await ProductQueryService(session).lineups(match_id)


@router.get("/{match_id}/availability", response_model=MatchAvailability)
async def match_availability(
    match_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> MatchAvailability:
    return await ProductQueryService(session).availability(match_id)


@router.get("/{match_id}/prediction", response_model=PredictionRead)
async def current_prediction(
    match_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> PredictionRead:
    return await ProductQueryService(session).latest_prediction(match_id)


@router.get("/{match_id}/prediction-history", response_model=PredictionList)
async def prediction_history(
    match_id: uuid.UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, alias="pageSize", ge=1, le=100),
    session: AsyncSession = Depends(get_session),
) -> PredictionList:
    return await ProductQueryService(session).prediction_history(
        match_id, page=page, page_size=page_size
    )


@router.post("/{match_id}/predict", response_model=PredictionRead, status_code=201)
async def create_prediction(
    match_id: uuid.UUID,
    data: PredictionCreate,
    request: Request,
    _: str = Depends(require_idempotency_key),
    actor: User = Depends(analyst),
    session: AsyncSession = Depends(get_session),
) -> PredictionRead:
    return await PredictionService(
        session, code_revision=request.app.state.settings.build_sha
    ).create(
        match_id,
        data,
        actor=actor,
        request_id=request.state.request_id,
    )


@router.post(
    "/{match_id}/predictions/prepare-and-create",
    response_model=PredictionRead,
    status_code=status.HTTP_201_CREATED,
)
async def prepare_and_create_prediction(
    match_id: uuid.UUID,
    data: PredictionPrepareCreate,
    request: Request,
    _: str = Depends(require_idempotency_key),
    actor: User = Depends(analyst),
    session: AsyncSession = Depends(get_session),
) -> PredictionRead:
    prepared = await BaselineFeatureService(
        session,
        code_revision=request.app.state.settings.build_sha,
        allow_test_fixtures=(
            request.app.state.settings.environment is Environment.TEST
        ),
    ).prepare(
        match_id,
        cutoff_at=data.cutoff_at,
        knowledge_mode=data.knowledge_mode,
    )
    return await PredictionService(
        session, code_revision=request.app.state.settings.build_sha
    ).create(
        match_id,
        PredictionCreate(
            feature_snapshot_id=prepared.feature_snapshot.id,
            model_version_id=prepared.model_version.id,
            seed=data.seed,
            publish=data.publish,
            publication_reason=data.publication_reason,
        ),
        actor=actor,
        request_id=request.state.request_id,
    )


@router.post(
    "/{match_id}/simulate",
    response_model=JobAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
async def simulate_match(
    match_id: uuid.UUID,
    data: MatchMonteCarloCreate,
    request: Request,
    idempotency_key: str = Depends(require_idempotency_key),
    actor: User = Depends(analyst),
    session: AsyncSession = Depends(get_session),
) -> JobAccepted:
    service = SimulationService(session)
    run = await service.create_match_monte_carlo(
        match_id,
        data,
        actor=actor,
        request_id=request.state.request_id,
        idempotency_key=idempotency_key,
    )
    if request.app.state.settings.environment is Environment.TEST:
        await service.execute(run.id)
    else:
        from app.workers.product_tasks import run_simulation

        run_simulation.apply_async(args=[str(run.id)], task_id=str(run.id))
    return service.accepted(run, api_prefix=request.app.state.settings.api_v1_prefix)


@router.post(
    "/{match_id}/simulations",
    response_model=JobAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_match_replay(
    match_id: uuid.UUID,
    data: MatchDetailedSimulationCreate,
    request: Request,
    idempotency_key: str = Depends(require_idempotency_key),
    actor: User = Depends(analyst),
    session: AsyncSession = Depends(get_session),
) -> JobAccepted:
    """Convenience alias for the ID-backed detailed-simulation command."""

    from app.schemas.product import SimulationCreate

    service = SimulationService(session)
    run = await service.create_detailed(
        SimulationCreate(
            match_id=match_id,
            prediction_id=data.prediction_id,
            mode=data.mode,
            seed=data.seed,
            iterations=1,
        ),
        actor=actor,
        request_id=request.state.request_id,
        idempotency_key=idempotency_key,
    )
    if request.app.state.settings.environment is Environment.TEST:
        await service.execute(run.id)
    else:
        from app.workers.product_tasks import run_simulation

        run_simulation.apply_async(args=[str(run.id)], task_id=str(run.id))
    return service.accepted(run, api_prefix=request.app.state.settings.api_v1_prefix)
