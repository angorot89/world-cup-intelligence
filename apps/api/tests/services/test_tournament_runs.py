from __future__ import annotations

import itertools
import uuid
from datetime import UTC, datetime
from typing import Any, cast

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.ingestion.hashing import canonical_sha256
from app.models.competition import Match, Team, Tournament
from app.models.intelligence import (
    SimulationRun,
    TeamAdvancementProbability,
    TournamentSimulationSummary,
)
from app.schemas.product import TournamentSimulationCreate
from app.services.tournament_runs import (
    FrozenTournamentSampler,
    TournamentRunService,
)


def _sampler_manifest(*, override: bool) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "pairModel": {"rho": -0.06, "maxGoals": 8},
        "pairEstimates": [
            {
                "teamA": "alpha",
                "teamB": "bravo",
                "expectedGoalsA": 0.8,
                "expectedGoalsB": 1.4,
            }
        ],
        "predictionOverrides": [],
    }
    if override:
        manifest["predictionOverrides"] = [
            {
                "teamA": "alpha",
                "teamB": "bravo",
                "scorelines": [
                    {"scoreA": 2, "scoreB": 0, "probability": 1.0},
                ],
            }
        ]
    return manifest


def test_frozen_sampler_is_reproducible_and_prediction_overrides_baseline() -> None:
    baseline = FrozenTournamentSampler(_sampler_manifest(override=False))
    assert baseline.sample("alpha", "bravo", knockout=False, random_seed=88) == baseline.sample(
        "alpha", "bravo", knockout=False, random_seed=88
    )

    overridden = FrozenTournamentSampler(_sampler_manifest(override=True))
    direct = overridden.sample("alpha", "bravo", knockout=False, random_seed=1)
    reverse = overridden.sample("bravo", "alpha", knockout=False, random_seed=2)
    assert (direct.goals_a_90, direct.goals_b_90) == (2, 0)
    assert (reverse.goals_a_90, reverse.goals_b_90) == (0, 2)


def test_product_tournament_runs_require_at_least_ten_thousand_iterations() -> None:
    assert TournamentSimulationCreate().iterations == 10_000
    with pytest.raises(ValueError):
        TournamentSimulationCreate(iterations=9_999)


def test_current_knockout_source_slots_lock_resolved_teams_and_link_winner_loser() -> None:
    service = TournamentRunService(cast(AsyncSession, object()))
    source = Match(
        id=uuid.uuid4(),
        tournament_id=uuid.uuid4(),
        stage_id=uuid.uuid4(),
        kickoff_at=datetime(2026, 7, 14, tzinfo=UTC),
    )
    target = Match(
        id=uuid.uuid4(),
        tournament_id=source.tournament_id,
        stage_id=uuid.uuid4(),
        kickoff_at=datetime(2026, 7, 18, tzinfo=UTC),
    )
    resolved_team_id = uuid.uuid4()
    assert service._slot_manifest(
        target,
        "A",
        resolved_team_id,
        "3ABCDF",
        None,
        {102: source},
    )["teamId"] == str(resolved_team_id)
    assert service._slot_manifest(
        target,
        "B",
        None,
        "W102",
        None,
        {102: source},
    ) == {"kind": "winner", "fixtureId": str(source.id), "sourceSlot": "W102"}
    assert service._slot_manifest(
        target,
        "B",
        None,
        "RU102",
        None,
        {102: source},
    ) == {"kind": "loser", "fixtureId": str(source.id), "sourceSlot": "RU102"}


def _locked_result(team_a: str, team_b: str) -> dict[str, Any]:
    return {
        "officialResultId": str(uuid.uuid4()),
        "teamA": team_a,
        "teamB": team_b,
        "scoreAFinal": 1,
        "scoreBFinal": 0,
        "scoreA90": 1,
        "scoreB90": 0,
        "scoreAPenalties": None,
        "scoreBPenalties": None,
        "winnerTeamId": team_a,
        "providerResultType": 1,
        "confirmedAt": "2026-06-01T20:00:00+00:00",
        "lockedAt": "2026-06-01T20:00:00+00:00",
        "sourceReference": "TEST_FIXTURE:official",
        "engineScoreA": 1,
        "engineScoreB": 0,
        "official": True,
    }


def _bracket(team_ids: list[str]) -> list[dict[str, Any]]:
    fixtures: list[dict[str, Any]] = []
    previous: list[str] = []
    for index in range(16):
        fixture_id = str(uuid.uuid4())
        fixtures.append(
            {
                "fixtureId": fixture_id,
                "roundId": "round_of_32",
                "slotA": {"kind": "fixed_team", "teamId": team_ids[index]},
                "slotB": {"kind": "fixed_team", "teamId": team_ids[31 - index]},
                "officialResult": None,
            }
        )
        previous.append(fixture_id)
    for round_id in ("round_of_16", "quarterfinal", "semifinal"):
        current: list[str] = []
        for index in range(0, len(previous), 2):
            fixture_id = str(uuid.uuid4())
            fixtures.append(
                {
                    "fixtureId": fixture_id,
                    "roundId": round_id,
                    "slotA": {"kind": "winner", "fixtureId": previous[index]},
                    "slotB": {"kind": "winner", "fixtureId": previous[index + 1]},
                    "officialResult": None,
                }
            )
            current.append(fixture_id)
        previous = current
    fixtures.append(
        {
            "fixtureId": str(uuid.uuid4()),
            "roundId": "third_place",
            "slotA": {"kind": "loser", "fixtureId": previous[0]},
            "slotB": {"kind": "loser", "fixtureId": previous[1]},
            "officialResult": None,
        }
    )
    fixtures.append(
        {
            "fixtureId": str(uuid.uuid4()),
            "roundId": "final",
            "slotA": {"kind": "winner", "fixtureId": previous[0]},
            "slotB": {"kind": "winner", "fixtureId": previous[1]},
            "officialResult": None,
        }
    )
    return fixtures


def _execution_manifest(team_ids: list[str]) -> dict[str, Any]:
    groups: list[dict[str, Any]] = []
    group_fixtures: list[dict[str, Any]] = []
    for group_index, group_id in enumerate("ABCDEFGHIJKL"):
        teams = team_ids[group_index * 4 : group_index * 4 + 4]
        groups.append({"groupId": group_id, "teams": teams})
        for team_a, team_b in itertools.combinations(teams, 2):
            group_fixtures.append(
                {
                    "officialResult": _locked_result(team_a, team_b),
                }
            )
    return {
        "schemaVersion": "world-cup-48-state-v1",
        "engineVersion": "world-cup-48-v1",
        "tournamentId": "replaced-before-use",
        "profileSnapshot": {
            "dataSnapshotId": str(uuid.uuid4()),
            "dataSnapshotSha256": "a" * 64,
        },
        "pairModel": {
            "rho": -0.06,
            "maxGoals": 8,
        },
        "pairEstimates": [
            {
                "teamA": team_a,
                "teamB": team_b,
                "expectedGoalsA": 1.2,
                "expectedGoalsB": 1.1,
            }
            for team_a, team_b in itertools.combinations(team_ids, 2)
        ],
        "predictionOverrides": [],
        "groups": groups,
        "groupFixtures": group_fixtures,
        "bracketFixtures": _bracket(team_ids),
    }


async def test_execute_persists_summary_and_48_normalized_team_rows(
    application: Any,
) -> None:
    tournament_id = uuid.uuid4()
    team_ids = [uuid.uuid4() for _ in range(48)]
    manifest = _execution_manifest([str(team_id) for team_id in team_ids])
    manifest["tournamentId"] = str(tournament_id)
    state_hash = canonical_sha256(manifest)
    run_id = uuid.uuid4()
    async with application.state.database.session_factory() as session:
        session.add(
            Tournament(
                id=tournament_id,
                name="TEST_FIXTURE Tournament",
                edition="TEST_FIXTURE:2026",
                status="in_progress",
            )
        )
        session.add_all(
            Team(id=team_id, name=f"TEST_FIXTURE Team {index:02d}")
            for index, team_id in enumerate(team_ids)
        )
        run = SimulationRun(
            id=run_id,
            tournament_id=tournament_id,
            run_type="tournament",
            mode="current_state",
            seed=2026,
            iterations=100,
            engine_version="world-cup-48-v1",
            configuration={
                "stateManifest": manifest,
                "stateSnapshotSha256": state_hash,
            },
            status="running",
        )
        session.add(run)
        await session.flush()
        await TournamentRunService(session).execute(run)
        await session.commit()

        summary = await session.scalar(
            select(TournamentSimulationSummary).where(
                TournamentSimulationSummary.simulation_run_id == run_id
            )
        )
        assert summary is not None
        assert summary.state_snapshot_sha256 == state_hash
        assert summary.completed_results_locked is True
        probabilities = list(
            await session.scalars(
                select(TeamAdvancementProbability).where(
                    TeamAdvancementProbability.summary_id == summary.id
                )
            )
        )
        assert len(probabilities) == 48
        assert sum(item.champion for item in probabilities) == pytest.approx(1.0)
        assert all(
            sum(item.group_position_probabilities.values()) == pytest.approx(1.0)
            for item in probabilities
        )
        assert (
            await session.scalar(select(func.count()).select_from(TeamAdvancementProbability)) >= 48
        )


async def test_execute_rejects_a_tampered_state_manifest(application: Any) -> None:
    async with application.state.database.session_factory() as session:
        run = SimulationRun(
            id=uuid.uuid4(),
            tournament_id=uuid.uuid4(),
            run_type="tournament",
            mode="current_state",
            seed=1,
            iterations=100,
            engine_version="world-cup-48-v1",
            configuration={
                "stateManifest": {"tournamentId": "tampered"},
                "stateSnapshotSha256": "0" * 64,
            },
            status="running",
        )
        with pytest.raises(AppError, match="content hash"):
            await TournamentRunService(session).execute(run)
