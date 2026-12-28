from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from app.core.errors import AppError
from app.engines.events import (
    DetailedEventEngine,
    DetailedMatchConfig,
    EventEngineRules,
    FormationSlot,
    PlayerProfile,
    TeamProfile,
)
from app.engines.prediction import ENGINE_VERSION, ScoreMatrix, simulate_score_matrix
from app.engines.prediction.monte_carlo_numpy import (
    ENGINE_VERSION as NUMPY_ENGINE_VERSION,
)
from app.engines.prediction.monte_carlo_numpy import simulate_score_matrix_numpy
from app.ingestion.hashing import canonical_sha256
from app.models.auth import User
from app.models.intelligence import (
    MatchPrediction,
    SimulationEvent,
    SimulationRun,
    SimulationTeamStatistics,
)
from app.repositories.product import ProductRepository
from app.schemas.product import (
    JobAccepted,
    MatchMonteCarloCreate,
    SimulationCreate,
    TournamentSimulationCreate,
)
from app.services.audit import AuditService
from app.services.product_queries import not_found, prerequisites_missing
from app.services.tournament_runs import (
    TOURNAMENT_ENGINE_VERSION,
    TournamentRunService,
)

DETAILED_ENGINE_VERSION = "detailed-event-v1"


def _score_matrix(prediction: MatchPrediction) -> ScoreMatrix:
    scorelines = prediction.scoreline_distribution
    if not scorelines:
        raise prerequisites_missing(
            "The saved prediction has no scoreline distribution",
            missing=["scoreline_distribution"],
        )
    max_goals = max(max(int(item["score_a"]), int(item["score_b"])) for item in scorelines)
    rows = [[0.0 for _ in range(max_goals + 1)] for _ in range(max_goals + 1)]
    for item in scorelines:
        rows[int(item["score_a"])][int(item["score_b"])] = float(item["probability"])
    component = prediction.component_outputs[0] if prediction.component_outputs else {}
    captured_mass = float(component.get("capturedMass", component.get("captured_mass", 1.0)))
    return ScoreMatrix(
        probabilities=tuple(tuple(row) for row in rows),
        home_rate=float(
            component.get("homeRate", component.get("home_rate", prediction.expected_goals_a))
        ),
        away_rate=float(
            component.get("awayRate", component.get("away_rate", prediction.expected_goals_b))
        ),
        captured_mass=captured_mass,
        model=str(component.get("model", "persisted-score-matrix")),
    )


def _player_profile(value: dict[str, Any]) -> PlayerProfile:
    return PlayerProfile(
        player_id=str(value["player_id"]),
        shirt_number=int(value["shirt_number"]),
        role=str(value["role"]),
        pass_skill=float(value["pass_skill"]),
        shot_weight=float(value["shot_weight"]),
        foul_tendency=float(value["foul_tendency"]),
        penalty_conversion=float(value["penalty_conversion"]),
        stamina=float(value["stamina"]),
    )


def _team_profile(value: dict[str, Any]) -> TeamProfile:
    return TeamProfile(
        team_id=str(value["team_id"]),
        starters=tuple(_player_profile(item) for item in value["starters"]),
        bench=tuple(_player_profile(item) for item in value["bench"]),
        formation=tuple(
            FormationSlot(role=str(item["role"]), x=float(item["x"]), y=float(item["y"]))
            for item in value["formation"]
        ),
        expected_goals_regulation=float(value["expected_goals_regulation"]),
        expected_shots_regulation=int(value["expected_shots_regulation"]),
        expected_goals_extra_time=float(value["expected_goals_extra_time"]),
        expected_shots_extra_time=int(value["expected_shots_extra_time"]),
        max_shot_xg=float(value["max_shot_xg"]),
        possession_strength=float(value["possession_strength"]),
        pass_accuracy_base=float(value["pass_accuracy_base"]),
        foul_probability=float(value["foul_probability"]),
        yellow_probability_per_foul=float(value["yellow_probability_per_foul"]),
        red_probability_per_foul=float(value["red_probability_per_foul"]),
        corner_probability=float(value["corner_probability"]),
        non_goal_on_target_probability=float(value["non_goal_on_target_probability"]),
        blocked_shot_corner_probability=float(value["blocked_shot_corner_probability"]),
        penalty_save_probability=float(value["penalty_save_probability"]),
    )


def _detailed_config(
    *,
    match_id: uuid.UUID,
    seed: int,
    prediction: MatchPrediction,
    value: object,
) -> DetailedMatchConfig:
    if not isinstance(value, dict):
        raise prerequisites_missing(
            "Detailed simulation requires a frozen lineup and event-engine feature snapshot",
            missing=["event_engine.team_a", "event_engine.team_b"],
        )
    try:
        team_a = _team_profile(value["team_a"])
        team_b = _team_profile(value["team_b"])
        rules_payload = value.get("rules", {})
        if not isinstance(rules_payload, dict):
            raise TypeError("rules must be an object")
        rules = EventEngineRules(**rules_payload)
    except (KeyError, TypeError, ValueError) as exc:
        raise AppError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="invalid_event_engine_snapshot",
            title="Invalid event-engine snapshot",
            detail=f"The frozen event-engine input is invalid: {exc}",
        ) from exc
    matrix = _score_matrix(prediction)
    if (
        abs(team_a.expected_goals_regulation - matrix.home_rate) > 1e-6
        or abs(team_b.expected_goals_regulation - matrix.away_rate) > 1e-6
    ):
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="event_prediction_mismatch",
            title="Event input does not match prediction",
            detail="Detailed simulation expected-goals targets must match the locked prediction",
        )
    return DetailedMatchConfig(
        match_id=str(match_id),
        team_a=team_a,
        team_b=team_b,
        seed=seed,
        knockout=bool(value.get("knockout", False)),
        rules=rules,
    )


def _event_input_for_mode(value: object, mode: str) -> object:
    if mode == "natural":
        return value
    if not isinstance(value, dict):
        return value
    scenarios = value.get("scenarios")
    if isinstance(scenarios, dict) and isinstance(scenarios.get(mode), dict):
        return scenarios[mode]
    raise prerequisites_missing(
        f"The frozen feature snapshot has no {mode} detailed-simulation scenario",
        missing=[f"event_engine.scenarios.{mode}"],
    )


class SimulationService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        code_revision: str = TOURNAMENT_ENGINE_VERSION,
        allow_test_fixtures: bool = False,
    ) -> None:
        self.session = session
        self.repository = ProductRepository(session)
        self.audit = AuditService(session)
        self.tournaments = TournamentRunService(
            session,
            code_revision=code_revision,
            allow_test_fixtures=allow_test_fixtures,
        )

    async def _prediction_for_match(
        self, match_id: uuid.UUID, prediction_id: uuid.UUID | None
    ) -> MatchPrediction:
        prediction = (
            await self.repository.get_prediction(prediction_id)
            if prediction_id is not None
            else await self.repository.latest_prediction(match_id)
        )
        if prediction is None:
            raise prerequisites_missing(
                "Simulation requires an immutable match prediction",
                missing=["match_prediction"],
            )
        if prediction.match_id != match_id:
            raise AppError(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="prediction_match_mismatch",
                title="Prediction mismatch",
                detail="The selected prediction belongs to a different match",
            )
        return prediction

    async def _existing_idempotent_run(
        self,
        *,
        actor: User,
        idempotency_key: str,
        command: dict[str, Any],
    ) -> SimulationRun | None:
        existing = await self.repository.simulation_by_idempotency_key(
            actor_user_id=actor.id, idempotency_key=idempotency_key
        )
        if existing is None:
            return None
        if existing.configuration.get("commandSha256") != canonical_sha256(command):
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="idempotency_key_reused",
                title="Idempotency key reused",
                detail="The Idempotency-Key was already used for a different command",
            )
        return existing

    async def create_match_monte_carlo(
        self,
        match_id: uuid.UUID,
        request: MatchMonteCarloCreate,
        *,
        actor: User,
        request_id: str,
        idempotency_key: str,
    ) -> SimulationRun:
        if await self.repository.get_match(match_id) is None:
            raise not_found("match")
        prediction = await self._prediction_for_match(match_id, request.prediction_id)
        _score_matrix(prediction)
        draw_resolver = request.knockout_draw_win_a
        if (
            draw_resolver is None
            and prediction.qualify_a is not None
            and prediction.draw > 1e-12
        ):
            draw_resolver = min(
                1.0,
                max(0.0, (prediction.qualify_a - prediction.win_a) / prediction.draw),
            )
        command = {
            "type": "match_monte_carlo",
            "matchId": str(match_id),
            "predictionId": str(prediction.id),
            "seed": request.seed,
            "iterations": request.iterations,
            "knockoutDrawWinA": draw_resolver,
        }
        existing = await self._existing_idempotent_run(
            actor=actor, idempotency_key=idempotency_key, command=command
        )
        if existing is not None:
            return existing
        run = SimulationRun(
            id=uuid.uuid4(),
            match_id=match_id,
            tournament_id=None,
            prediction_id=prediction.id,
            run_type="match_monte_carlo",
            mode="aggregate",
            seed=request.seed,
            iterations=request.iterations,
            engine_version=(
                NUMPY_ENGINE_VERSION if request.iterations >= 100_000 else ENGINE_VERSION
            ),
            configuration={
                "knockoutDrawWinA": draw_resolver,
                "idempotencyKey": idempotency_key,
                "commandSha256": canonical_sha256(command),
            },
            status="queued",
            created_by_user_id=actor.id,
        )
        self.session.add(run)
        await self.audit.record(
            "simulation.queued",
            actor_user_id=actor.id,
            resource_type="simulation_run",
            resource_id=str(run.id),
            request_id=request_id,
            details={"runType": run.run_type, "predictionId": str(prediction.id)},
        )
        await self.session.commit()
        return run

    async def create_detailed(
        self,
        request: SimulationCreate,
        *,
        actor: User,
        request_id: str,
        idempotency_key: str,
    ) -> SimulationRun:
        if await self.repository.get_match(request.match_id) is None:
            raise not_found("match")
        prediction = await self._prediction_for_match(request.match_id, request.prediction_id)
        feature = await self.repository.get_feature_snapshot(prediction.feature_snapshot_id)
        if feature is None:
            raise prerequisites_missing(
                "The prediction's frozen feature snapshot is unavailable",
                missing=["feature_snapshot"],
            )
        event_input = feature.values.get("event_engine", feature.values.get("eventEngine"))
        selected_input = _event_input_for_mode(event_input, request.mode)
        _detailed_config(
            match_id=request.match_id,
            seed=request.seed,
            prediction=prediction,
            value=selected_input,
        )
        command = {
            "type": "detailed",
            "matchId": str(request.match_id),
            "predictionId": str(prediction.id),
            "mode": request.mode,
            "seed": request.seed,
        }
        existing = await self._existing_idempotent_run(
            actor=actor, idempotency_key=idempotency_key, command=command
        )
        if existing is not None:
            return existing
        run = SimulationRun(
            id=uuid.uuid4(),
            match_id=request.match_id,
            tournament_id=None,
            prediction_id=prediction.id,
            run_type="detailed",
            mode=request.mode,
            seed=request.seed,
            iterations=1,
            engine_version=DETAILED_ENGINE_VERSION,
            configuration={
                "featureSnapshotId": str(feature.id),
                "idempotencyKey": idempotency_key,
                "commandSha256": canonical_sha256(command),
            },
            status="queued",
            created_by_user_id=actor.id,
        )
        self.session.add(run)
        await self.audit.record(
            "simulation.queued",
            actor_user_id=actor.id,
            resource_type="simulation_run",
            resource_id=str(run.id),
            request_id=request_id,
            details={"runType": run.run_type, "predictionId": str(prediction.id)},
        )
        await self.session.commit()
        return run

    async def create_tournament(
        self,
        tournament_id: uuid.UUID,
        request: TournamentSimulationCreate,
        *,
        actor: User,
        request_id: str,
        idempotency_key: str,
    ) -> SimulationRun:
        if await self.repository.get_tournament(tournament_id) is None:
            raise not_found("tournament")
        command = {
            "type": "tournament",
            "tournamentId": str(tournament_id),
            "seed": request.seed,
            "iterations": request.iterations,
        }
        existing = await self._existing_idempotent_run(
            actor=actor, idempotency_key=idempotency_key, command=command
        )
        if existing is not None:
            return existing
        prepared = await self.tournaments.prepare(tournament_id)
        # The worker receives only this run ID. Teams, completed scores, baseline pair
        # rates, and prediction overrides are retained in this content-addressed state.
        run = SimulationRun(
            id=uuid.uuid4(),
            match_id=None,
            tournament_id=tournament_id,
            prediction_id=None,
            run_type="tournament",
            mode="current_state",
            seed=request.seed,
            iterations=request.iterations,
            engine_version=TOURNAMENT_ENGINE_VERSION,
            configuration={
                "idempotencyKey": idempotency_key,
                "commandSha256": canonical_sha256(command),
                "stateSnapshotSha256": prepared.state_snapshot_sha256,
                "stateManifest": prepared.manifest,
            },
            status="queued",
            created_by_user_id=actor.id,
        )
        self.session.add(run)
        await self.audit.record(
            "simulation.queued",
            actor_user_id=actor.id,
            resource_type="simulation_run",
            resource_id=str(run.id),
            request_id=request_id,
            details={"runType": run.run_type, "tournamentId": str(tournament_id)},
        )
        await self.session.commit()
        return run

    @staticmethod
    def accepted(run: SimulationRun, *, api_prefix: str) -> JobAccepted:
        return JobAccepted(
            job_id=run.id,
            status=run.status,
            status_url=f"{api_prefix}/simulations/{run.id}",
            stream_url=(
                f"{api_prefix}/simulations/{run.id}/stream" if run.run_type == "detailed" else None
            ),
        )

    async def execute(self, simulation_id: uuid.UUID) -> None:
        run = await self.repository.get_simulation(simulation_id)
        if run is None:
            raise not_found("simulation")
        if run.status == "completed":
            return
        if run.status == "running":
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="simulation_already_running",
                title="Simulation already running",
                detail="The requested simulation is already being processed",
            )
        run.status = "running"
        run.started_at = datetime.now(UTC)
        await self.session.commit()
        try:
            if run.run_type == "match_monte_carlo":
                await self._execute_match_monte_carlo(run)
            elif run.run_type == "detailed":
                await self._execute_detailed(run)
            elif run.run_type == "tournament":
                await self.tournaments.execute(run)
            else:
                raise ValueError(f"unknown simulation run type: {run.run_type}")
        except Exception as exc:
            run.status = "failed"
            run.error_detail = str(exc)[:2000]
            run.completed_at = datetime.now(UTC)
            await self.session.commit()
            raise
        run.status = "completed"
        run.completed_at = datetime.now(UTC)
        await self.session.commit()

    async def _execute_match_monte_carlo(self, run: SimulationRun) -> None:
        if run.prediction_id is None:
            raise ValueError("match Monte Carlo run has no prediction id")
        prediction = await self.repository.get_prediction(run.prediction_id)
        if prediction is None:
            raise ValueError("match Monte Carlo prediction is unavailable")
        matrix = _score_matrix(prediction)
        knockout = run.configuration.get("knockoutDrawWinA")
        simulator = (
            simulate_score_matrix_numpy
            if run.engine_version == NUMPY_ENGINE_VERSION
            else simulate_score_matrix
        )
        result = simulator(
            matrix,
            simulations=run.iterations,
            seed=run.seed,
            knockout_home_probability_if_draw=(float(knockout) if knockout is not None else None),
        )
        run.result = asdict(result)

    async def _execute_detailed(self, run: SimulationRun) -> None:
        if run.match_id is None or run.prediction_id is None:
            raise ValueError("detailed run has no match or prediction id")
        prediction = await self.repository.get_prediction(run.prediction_id)
        if prediction is None:
            raise ValueError("detailed prediction is unavailable")
        feature = await self.repository.get_feature_snapshot(prediction.feature_snapshot_id)
        if feature is None:
            raise ValueError("detailed feature snapshot is unavailable")
        config = _detailed_config(
            match_id=run.match_id,
            seed=run.seed,
            prediction=prediction,
            value=_event_input_for_mode(
                feature.values.get("event_engine", feature.values.get("eventEngine")),
                run.mode,
            ),
        )
        simulation = DetailedEventEngine().simulate(config)
        self.session.add_all(
            SimulationEvent(
                id=uuid.uuid4(),
                simulation_run_id=run.id,
                sequence=event.sequence,
                event_key=event.event_id,
                match_second=event.match_second,
                event_type=event.event_type.value,
                acting_team_key=event.acting_team_id,
                acting_player_key=event.acting_player_id,
                secondary_player_key=event.secondary_player_id,
                start_coordinates=asdict(event.start),
                end_coordinates=asdict(event.end),
                ball_start_coordinates=asdict(event.ball_start),
                ball_end_coordinates=asdict(event.ball_end),
                duration_ms=event.duration_seconds * 1000,
                outcome=event.outcome,
                xg=event.xg,
                score_a=event.score_a_after,
                score_b=event.score_b_after,
                commentary_token=event.commentary_token,
                importance=str(event.importance),
                player_states=[asdict(state) for state in event.player_states],
            )
            for event in simulation.events
        )
        self.session.add_all(
            SimulationTeamStatistics(
                id=uuid.uuid4(),
                simulation_run_id=run.id,
                team_key=team_id,
                statistics=asdict(statistics),
            )
            for team_id, statistics in simulation.statistics.items()
        )
        run.result = {
            "score_a": simulation.score_a,
            "score_b": simulation.score_b,
            "penalties_a": simulation.penalties_a,
            "penalties_b": simulation.penalties_b,
            "event_count": len(simulation.events),
        }
