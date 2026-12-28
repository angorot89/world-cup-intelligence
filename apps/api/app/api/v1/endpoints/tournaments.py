from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_idempotency_key, require_roles
from app.core.config import Environment
from app.database.session import get_session
from app.models.auth import ROLE_ANALYST, User
from app.schemas.product import (
    JobAccepted,
    SimulationRead,
    TournamentBracket,
    TournamentGroups,
    TournamentList,
    TournamentProbabilities,
    TournamentSimulationCreate,
    TournamentState,
    TournamentSummary,
)
from app.services.product_queries import ProductQueryService
from app.services.simulations import SimulationService

router = APIRouter(prefix="/tournaments", tags=["tournaments"])
analyst = require_roles(ROLE_ANALYST)


@router.get("", response_model=TournamentList)
async def list_tournaments(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, alias="pageSize", ge=1, le=100),
    session: AsyncSession = Depends(get_session),
) -> TournamentList:
    return await ProductQueryService(session).tournaments(page=page, page_size=page_size)


@router.get("/current", response_model=TournamentSummary)
async def current_tournament(
    session: AsyncSession = Depends(get_session),
) -> TournamentSummary:
    return await ProductQueryService(session).current_tournament()


@router.get("/latest/simulations/latest", response_model=SimulationRead)
async def latest_current_tournament_simulation(
    session: AsyncSession = Depends(get_session),
) -> SimulationRead:
    query = ProductQueryService(session)
    tournament = await query.current_tournament()
    return await query.latest_tournament_simulation(tournament.id)


@router.get("/{tournament_id}", response_model=TournamentSummary)
async def tournament_detail(
    tournament_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> TournamentSummary:
    return await ProductQueryService(session).tournament(tournament_id)


@router.get("/{tournament_id}/state", response_model=TournamentState)
async def tournament_state(
    tournament_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> TournamentState:
    return await ProductQueryService(session).state(tournament_id)


@router.get("/{tournament_id}/groups", response_model=TournamentGroups)
async def tournament_groups(
    tournament_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> TournamentGroups:
    return await ProductQueryService(session).groups(tournament_id)


@router.get("/{tournament_id}/bracket", response_model=TournamentBracket)
async def tournament_bracket(
    tournament_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> TournamentBracket:
    return await ProductQueryService(session).bracket(tournament_id)


@router.get("/{tournament_id}/probabilities", response_model=TournamentProbabilities)
async def tournament_probabilities(
    tournament_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> TournamentProbabilities:
    return await ProductQueryService(session).tournament_probabilities(tournament_id)


@router.get(
    "/{tournament_id}/simulations/latest",
    response_model=SimulationRead,
)
async def latest_tournament_simulation(
    tournament_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> SimulationRead:
    return await ProductQueryService(session).latest_tournament_simulation(tournament_id)


@router.post(
    "/{tournament_id}/simulate",
    response_model=JobAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
async def simulate_tournament(
    tournament_id: uuid.UUID,
    data: TournamentSimulationCreate,
    request: Request,
    idempotency_key: str = Depends(require_idempotency_key),
    actor: User = Depends(analyst),
    session: AsyncSession = Depends(get_session),
) -> JobAccepted:
    service = SimulationService(session)
    run = await service.create_tournament(
        tournament_id,
        data,
        actor=actor,
        request_id=request.state.request_id,
        idempotency_key=idempotency_key,
    )
    if request.app.state.settings.environment is Environment.TEST:
        # Test mode runs through the same ID-only worker command without a broker.
        await service.execute(run.id)
    else:
        from app.workers.product_tasks import run_simulation

        run_simulation.apply_async(args=[str(run.id)], task_id=str(run.id))
    return service.accepted(run, api_prefix=request.app.state.settings.api_v1_prefix)
