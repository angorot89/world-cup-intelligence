from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime

from fastapi import (
    APIRouter,
    Depends,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_idempotency_key, require_roles
from app.core.config import Environment
from app.database.session import get_session
from app.models.auth import ROLE_ANALYST, User
from app.repositories.product import ProductRepository
from app.schemas.product import (
    JobAccepted,
    ReplayEnvelope,
    SimulationCreate,
    SimulationEventRead,
    SimulationRead,
    SimulationStatisticsRead,
    StreamEnvelope,
)
from app.services.product_queries import ProductQueryService
from app.services.simulations import SimulationService

router = APIRouter(prefix="/simulations", tags=["simulations"])
analyst = require_roles(ROLE_ANALYST)


@router.post(
    "/detailed",
    response_model=JobAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_detailed_simulation(
    data: SimulationCreate,
    request: Request,
    idempotency_key: str = Depends(require_idempotency_key),
    actor: User = Depends(analyst),
    session: AsyncSession = Depends(get_session),
) -> JobAccepted:
    service = SimulationService(session)
    run = await service.create_detailed(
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


@router.get("/{simulation_id}", response_model=SimulationRead)
async def simulation_detail(
    simulation_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> SimulationRead:
    return await ProductQueryService(session).simulation(simulation_id)


@router.get("/{simulation_id}/events", response_model=list[SimulationEventRead])
async def simulation_events(
    simulation_id: uuid.UUID,
    after_sequence: int = Query(default=-1, alias="afterSequence", ge=-1),
    session: AsyncSession = Depends(get_session),
) -> list[SimulationEventRead]:
    repository = ProductRepository(session)
    if await repository.get_simulation(simulation_id) is None:
        from app.services.product_queries import not_found

        raise not_found("simulation")
    query_service = ProductQueryService(session)
    return [
        query_service.event_read(event)
        for event in await repository.simulation_events(
            simulation_id, after_sequence=after_sequence
        )
    ]


@router.get(
    "/{simulation_id}/statistics",
    response_model=list[SimulationStatisticsRead],
)
async def simulation_statistics(
    simulation_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> list[SimulationStatisticsRead]:
    repository = ProductRepository(session)
    if await repository.get_simulation(simulation_id) is None:
        from app.services.product_queries import not_found

        raise not_found("simulation")
    return [
        SimulationStatisticsRead(team_key=item.team_key, statistics=item.statistics)
        for item in await repository.simulation_statistics(simulation_id)
    ]


@router.get("/{simulation_id}/replay", response_model=ReplayEnvelope)
async def simulation_replay(
    simulation_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> ReplayEnvelope:
    simulation = await ProductQueryService(session).simulation(simulation_id)
    sequences = [event.sequence for event in simulation.events]
    return ReplayEnvelope(
        simulation=simulation,
        event_count=len(sequences),
        first_sequence=min(sequences) if sequences else None,
        last_sequence=max(sequences) if sequences else None,
    )


@router.websocket("/{simulation_id}/stream")
async def simulation_stream(
    websocket: WebSocket,
    simulation_id: uuid.UUID,
    after_sequence: int = Query(default=-1, alias="afterSequence", ge=-1),
) -> None:
    session_factory = websocket.app.state.database.session_factory
    async with session_factory() as session:
        repository = ProductRepository(session)
        simulation = await repository.get_simulation(simulation_id)
        if simulation is None:
            await websocket.close(code=4404, reason="simulation not found")
            return
    await websocket.accept()
    cursor = after_sequence
    try:
        while True:
            async with session_factory() as session:
                repository = ProductRepository(session)
                query_service = ProductQueryService(session)
                events = await repository.simulation_events(
                    simulation_id, after_sequence=cursor
                )
                for event in events:
                    envelope = StreamEnvelope(
                        simulation_id=simulation_id,
                        sequence=event.sequence,
                        kind="event",
                        payload=query_service.event_read(event).model_dump(
                            mode="json", by_alias=True
                        ),
                        persisted_at=event.created_at,
                    )
                    await websocket.send_json(
                        envelope.model_dump(mode="json", by_alias=True)
                    )
                    cursor = event.sequence
                simulation = await repository.get_simulation(simulation_id)
                if simulation is None:
                    await websocket.close(code=1011, reason="simulation disappeared")
                    return
                if simulation.status in {"completed", "failed"}:
                    envelope = StreamEnvelope(
                        simulation_id=simulation_id,
                        sequence=cursor,
                        kind="status",
                        payload={
                            "status": simulation.status,
                            "errorDetail": simulation.error_detail,
                        },
                        persisted_at=simulation.completed_at or datetime.now(UTC),
                    )
                    await websocket.send_json(
                        envelope.model_dump(mode="json", by_alias=True)
                    )
                    await websocket.close(code=1000)
                    return
            await asyncio.sleep(0.5)
    except WebSocketDisconnect:
        return
