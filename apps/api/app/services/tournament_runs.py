"""Freeze and execute provenance-backed 48-team tournament simulations.

The product endpoint never accepts teams, scores, or probabilities from the
caller.  This module projects the canonical competition tables into the generic
tournament engine, locks completed results, and derives the still-possible pair
matrix from one immutable historical-data snapshot.  A saved match prediction
overrides the baseline pair estimate when an upcoming fixture already has both
participants resolved.
"""

from __future__ import annotations

import bisect
import itertools
import math
import random
import re
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from starlette import status

from app.core.errors import AppError
from app.engines.prediction import DynamicElo, EloMatch, ScoreMatrix, build_score_matrix
from app.engines.tournament import (
    BracketPlan,
    FixedTeamSlot,
    GroupDefinition,
    GroupRankSlot,
    KnockoutFixture,
    LoserSlot,
    MatchResult,
    QualifiedThirdSlot,
    TournamentEngine,
    TournamentState,
    TournamentValidationError,
    WinnerSlot,
)
from app.ingestion.hashing import canonical_sha256
from app.models.competition import (
    GroupMembership,
    Match,
    OfficialResult,
    Stage,
    Team,
    Tournament,
    TournamentGroup,
)
from app.models.intelligence import (
    FeatureSnapshot,
    HistoricalMatchResult,
    KnockoutSlot,
    MatchPrediction,
    SimulationRun,
    TeamAdvancementProbability,
    TournamentSimulationSummary,
)
from app.models.provenance import (
    DataSnapshot,
    DataSnapshotItem,
    EntityMapping,
    Observation,
)
from app.schemas.provenance import KnowledgeMode, LeakageReport, SnapshotCreate
from app.services.features import (
    FEATURE_DEFINITION_VERSIONS,
    HistoricalFeatureMatch,
    _weighted_team_rates,
    canonical_team_key,
)
from app.services.product_queries import not_found, prerequisites_missing
from app.services.snapshots import LeakageValidator, SnapshotService

TOURNAMENT_STATE_SCHEMA = "world-cup-48-state-v1"
TOURNAMENT_PROFILE_VERSION = "tournament-team-profiles-v1"
TOURNAMENT_PAIR_MODEL = "dynamic-elo-score-rate-dixon-coles-v1"
TOURNAMENT_ENGINE_VERSION = "world-cup-48-v1"
PAIR_MODEL_RHO = -0.06
PAIR_MODEL_MAX_GOALS = 12

_GROUP_KEYS = frozenset("ABCDEFGHIJKL")
_GROUP_NAME = re.compile(r"(?:^|\b)group\s+([A-L])(?:\b|$)", re.IGNORECASE)
_GROUP_SLOT = re.compile(r"^([123])([A-L])$", re.IGNORECASE)
_AMBIGUOUS_THIRD_SLOT = re.compile(r"^3([A-L]{2,})$", re.IGNORECASE)
_WINNER_SLOT = re.compile(r"^(?:W|WINNER\s*)(\d+)$", re.IGNORECASE)
_LOSER_SLOT = re.compile(r"^(?:L|LOSER\s*|RU)(\d+)$", re.IGNORECASE)


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _iso(value: datetime) -> str:
    return _utc(value).isoformat()


def _missing(detail: str, missing: Sequence[str], **metadata: Any) -> AppError:
    error = prerequisites_missing(detail, missing=list(missing))
    if metadata:
        error.metadata.update(metadata)
    return error


@dataclass(frozen=True, slots=True)
class PreparedTournamentRun:
    manifest: dict[str, Any]
    state_snapshot_sha256: str


@dataclass(frozen=True, slots=True)
class _TeamProfile:
    team_id: uuid.UUID
    source_name: str
    canonical_key: str
    rating: float
    rating_uncertainty: float
    rating_matches: int
    recent_matches: int
    attack_rate: float
    defence_rate: float

    def manifest(self) -> dict[str, Any]:
        return {
            "teamId": str(self.team_id),
            "sourceName": self.source_name,
            "canonicalKey": self.canonical_key,
            "rating": self.rating,
            "ratingUncertainty": self.rating_uncertainty,
            "ratingMatches": self.rating_matches,
            "recentMatches": self.recent_matches,
            "recentGoalsForRate": self.attack_rate,
            "recentGoalsAgainstRate": self.defence_rate,
        }


@dataclass(frozen=True, slots=True)
class _HistoricalProfileSet:
    profiles: dict[uuid.UUID, _TeamProfile]
    global_goal_rate: float
    eligible_observation_ids: tuple[str, ...]
    elo_matches_applied: int
    chronology_collisions_skipped: int


@dataclass(frozen=True, slots=True)
class _ScoreDistribution:
    team_a: str
    team_b: str
    scorelines: tuple[tuple[int, int, float], ...]
    cumulative: tuple[float, ...]
    decisive_a: float
    decisive_b: float

    @classmethod
    def from_matrix(cls, team_a: str, team_b: str, matrix: ScoreMatrix) -> _ScoreDistribution:
        return cls.from_scorelines(
            team_a,
            team_b,
            tuple(
                (score_a, score_b, probability)
                for score_a, row in enumerate(matrix.probabilities)
                for score_b, probability in enumerate(row)
            ),
        )

    @classmethod
    def from_scorelines(
        cls,
        team_a: str,
        team_b: str,
        scorelines: Sequence[tuple[int, int, float]],
    ) -> _ScoreDistribution:
        if not team_a or not team_b or team_a == team_b:
            raise TournamentValidationError("a pair distribution requires distinct teams")
        if not scorelines:
            raise TournamentValidationError(f"empty score distribution for {team_a} v {team_b}")
        ordered = sorted(scorelines, key=lambda item: (item[0], item[1]))
        seen: set[tuple[int, int]] = set()
        total = 0.0
        decisive_a = 0.0
        decisive_b = 0.0
        normalized_input: list[tuple[int, int, float]] = []
        for score_a, score_b, probability in ordered:
            if score_a < 0 or score_b < 0 or (score_a, score_b) in seen:
                raise TournamentValidationError(
                    f"invalid score cell in distribution for {team_a} v {team_b}"
                )
            if not math.isfinite(probability) or probability < 0:
                raise TournamentValidationError(
                    f"invalid probability in distribution for {team_a} v {team_b}"
                )
            seen.add((score_a, score_b))
            normalized_input.append((score_a, score_b, probability))
            total += probability
        if not math.isfinite(total) or total <= 0:
            raise TournamentValidationError(
                f"score distribution has no probability mass for {team_a} v {team_b}"
            )
        normalized: list[tuple[int, int, float]] = []
        cumulative: list[float] = []
        running = 0.0
        for score_a, score_b, probability in normalized_input:
            probability /= total
            normalized.append((score_a, score_b, probability))
            running += probability
            cumulative.append(running)
            if score_a > score_b:
                decisive_a += probability
            elif score_b > score_a:
                decisive_b += probability
        cumulative[-1] = 1.0
        if decisive_a + decisive_b <= 1e-15:
            raise TournamentValidationError(
                f"knockout advancement cannot be derived for {team_a} v {team_b}"
            )
        return cls(
            team_a=team_a,
            team_b=team_b,
            scorelines=tuple(normalized),
            cumulative=tuple(cumulative),
            decisive_a=decisive_a,
            decisive_b=decisive_b,
        )

    def reversed(self) -> _ScoreDistribution:
        return _ScoreDistribution.from_scorelines(
            self.team_b,
            self.team_a,
            tuple(
                (score_b, score_a, probability) for score_a, score_b, probability in self.scorelines
            ),
        )


class FrozenTournamentSampler:
    """Samples only from rates or exact scorelines frozen in the run manifest."""

    def __init__(self, manifest: Mapping[str, Any]) -> None:
        model = cast(Mapping[str, Any], manifest["pairModel"])
        self._rho = float(model["rho"])
        self._max_goals = int(model["maxGoals"])
        self._derived_rates: dict[frozenset[str], tuple[str, str, float, float]] = {}
        self._overrides: dict[frozenset[str], _ScoreDistribution] = {}
        self._cache: dict[tuple[str, str], _ScoreDistribution] = {}
        for item in cast(Sequence[Mapping[str, Any]], manifest["pairEstimates"]):
            team_a = str(item["teamA"])
            team_b = str(item["teamB"])
            key = frozenset((team_a, team_b))
            if len(key) != 2 or key in self._derived_rates:
                raise TournamentValidationError("duplicate or invalid baseline pair estimate")
            self._derived_rates[key] = (
                team_a,
                team_b,
                float(item["expectedGoalsA"]),
                float(item["expectedGoalsB"]),
            )
        for item in cast(Sequence[Mapping[str, Any]], manifest["predictionOverrides"]):
            team_a = str(item["teamA"])
            team_b = str(item["teamB"])
            scorelines = tuple(
                (int(cell["scoreA"]), int(cell["scoreB"]), float(cell["probability"]))
                for cell in cast(Sequence[Mapping[str, Any]], item["scorelines"])
            )
            distribution = _ScoreDistribution.from_scorelines(team_a, team_b, scorelines)
            key = frozenset((team_a, team_b))
            current = self._overrides.get(key)
            if current is not None and current != distribution:
                raise TournamentValidationError(
                    f"conflicting saved predictions for {team_a} v {team_b}"
                )
            self._overrides[key] = distribution

    def _distribution(self, team_a: str, team_b: str) -> _ScoreDistribution:
        cached = self._cache.get((team_a, team_b))
        if cached is not None:
            return cached
        key = frozenset((team_a, team_b))
        direct = self._overrides.get(key)
        if direct is not None:
            result = direct if direct.team_a == team_a else direct.reversed()
        else:
            try:
                source_a, _source_b, rate_a, rate_b = self._derived_rates[key]
            except KeyError as exc:
                raise TournamentValidationError(
                    f"missing frozen pair estimate for {team_a} v {team_b}"
                ) from exc
            if source_a != team_a:
                rate_a, rate_b = rate_b, rate_a
            result = _ScoreDistribution.from_matrix(
                team_a,
                team_b,
                build_score_matrix(
                    rate_a,
                    rate_b,
                    max_goals=self._max_goals,
                    rho=self._rho,
                ),
            )
        self._cache[(team_a, team_b)] = result
        return result

    def sample(
        self,
        team_a: str,
        team_b: str,
        *,
        knockout: bool,
        random_seed: int,
    ) -> MatchResult:
        distribution = self._distribution(team_a, team_b)
        rng = random.Random(random_seed)
        index = bisect.bisect_left(distribution.cumulative, rng.random())
        score_a, score_b, _probability = distribution.scorelines[index]
        if not knockout or score_a != score_b:
            return MatchResult(team_a, team_b, score_a, score_b)

        # MatchPrediction currently models 90-minute scorelines.  Until a source-backed
        # ET/shootout component is available, draw advancement is derived from the same
        # locked matrix's relative decisive mass.  The 5-4 marker is simulated output,
        # never persisted or presented as an observed score.
        advance_a = distribution.decisive_a / (distribution.decisive_a + distribution.decisive_b)
        a_wins = rng.random() < advance_a
        return MatchResult(
            team_a,
            team_b,
            score_a,
            score_b,
            extra_time_goals_a=0,
            extra_time_goals_b=0,
            penalties_a=5 if a_wins else 4,
            penalties_b=4 if a_wins else 5,
        )


class TournamentRunService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        code_revision: str = TOURNAMENT_ENGINE_VERSION,
        allow_test_fixtures: bool = False,
    ) -> None:
        self._session = session
        self._code_revision = code_revision
        self._allow_test_fixtures = allow_test_fixtures

    async def prepare(
        self,
        tournament_id: uuid.UUID,
        *,
        as_of: datetime | None = None,
    ) -> PreparedTournamentRun:
        tournament = await self._session.get(Tournament, tournament_id)
        if tournament is None:
            raise not_found("tournament")
        cutoff = _utc(as_of or datetime.now(UTC))
        matches = list(
            await self._session.scalars(
                select(Match)
                .where(Match.tournament_id == tournament_id)
                .options(selectinload(Match.participants))
                .order_by(Match.kickoff_at, Match.id)
            )
        )
        if not matches:
            raise _missing(
                "Tournament simulation requires the canonical fixture list",
                ("tournament.matches",),
            )

        group_matches = [match for match in matches if match.group_id is not None]
        knockout_matches = [match for match in matches if match.group_id is None]
        groups, teams = await self._groups_and_teams(tournament_id, group_matches)
        results = await self._official_results({match.id for match in matches})
        fixture_evidence = await self._fixture_evidence(matches)
        knockout_slots = await self._knockout_slots({match.id for match in knockout_matches})

        snapshot, leakage, history = await self._historical_snapshot(
            tournament_id=tournament_id,
            cutoff=cutoff,
        )
        profile_set = self._derive_profiles(history, teams, cutoff=cutoff)
        pair_estimates = self._pair_estimates(profile_set)
        predictions = await self._latest_predictions(matches, cutoff=cutoff)
        prediction_features = await self._prediction_features(predictions.values())
        overrides = self._prediction_overrides(
            matches,
            results,
            predictions,
            prediction_features,
            teams,
        )
        resolved_unplayed_match_ids = sorted(
            str(match.id)
            for match in matches
            if match.id not in results
            and {
                participant.side
                for participant in match.participants
                if participant.team_id is not None
            }
            == {"A", "B"}
        )
        override_match_ids = sorted(str(item["matchId"]) for item in overrides)

        group_manifest = self._group_manifest(groups)
        group_fixture_manifest, official_group_results = self._group_fixture_manifest(
            group_matches,
            results,
            fixture_evidence,
        )
        bracket_manifest, official_knockout_results = self._bracket_manifest(
            knockout_matches,
            results,
            fixture_evidence,
            knockout_slots,
        )
        # Build the engine once during preparation so malformed source slots, official
        # participants, and the 48-team invariant fail before a durable job is queued.
        state = self._engine_state(
            group_manifest,
            bracket_manifest,
            official_group_results,
            official_knockout_results,
        )

        manifest: dict[str, Any] = {
            "schemaVersion": TOURNAMENT_STATE_SCHEMA,
            "engineVersion": TOURNAMENT_ENGINE_VERSION,
            "tournamentId": str(tournament_id),
            "asOf": cutoff.isoformat(),
            "sourceState": {
                "fixtureCount": len(matches),
                "completedResultCount": len(results),
                "fixtureObservationIds": sorted(
                    value["observationId"] for value in fixture_evidence.values()
                ),
                "resolvedUnplayedMatchIds": resolved_unplayed_match_ids,
                "predictionOverrideMatchIds": override_match_ids,
                "baselineFallbackMatchIds": sorted(
                    set(resolved_unplayed_match_ids) - set(override_match_ids)
                ),
            },
            "profileSnapshot": {
                "dataSnapshotId": str(snapshot.id),
                "dataSnapshotSha256": snapshot.manifest_sha256,
                "leakageValidationId": str(leakage.validation_id),
                "leakageValidationSha256": leakage.validation_hash,
                "knowledgeMode": KnowledgeMode.AS_KNOWN.value,
                "eligibleObservationCount": len(profile_set.eligible_observation_ids),
                "eligibleObservationIdsSha256": canonical_sha256(
                    profile_set.eligible_observation_ids
                ),
                "definitionVersions": {
                    **FEATURE_DEFINITION_VERSIONS,
                    "tournamentProfiles": TOURNAMENT_PROFILE_VERSION,
                },
            },
            "pairModel": {
                "name": TOURNAMENT_PAIR_MODEL,
                "rho": PAIR_MODEL_RHO,
                "maxGoals": PAIR_MODEL_MAX_GOALS,
                "globalGoalsPerTeam": profile_set.global_goal_rate,
                "ratingFactorScale": 1200.0,
                "minimumExpectedGoals": 0.2,
                "maximumExpectedGoals": 4.5,
                "drawAdvancement": "relative-decisive-mass-from-frozen-score-matrix",
                "codeRevision": self._code_revision,
            },
            "profiles": [
                profile_set.profiles[team_id].manifest()
                for team_id in sorted(profile_set.profiles, key=str)
            ],
            "profileDerivation": {
                "eloMatchesApplied": profile_set.elo_matches_applied,
                "chronologyCollisionsSkipped": profile_set.chronology_collisions_skipped,
            },
            "pairEstimates": pair_estimates,
            "predictionOverrides": overrides,
            "groups": group_manifest,
            "groupFixtures": group_fixture_manifest,
            "bracketFixtures": bracket_manifest,
        }
        # Sampler construction and one deterministic dry run validate every source
        # slot, official-result participant, and reachable frozen pair before a
        # durable worker job is queued.
        try:
            sampler = FrozenTournamentSampler(manifest)
            TournamentEngine(state, sampler).simulate_once(0)
        except TournamentValidationError as exc:
            raise _missing(
                "The frozen canonical tournament state is not executable",
                (f"tournament_state:{exc}",),
            ) from exc
        state_hash = canonical_sha256(manifest)
        return PreparedTournamentRun(manifest=manifest, state_snapshot_sha256=state_hash)

    async def execute(self, run: SimulationRun) -> None:
        if run.tournament_id is None:
            raise TournamentValidationError("tournament run has no tournament identifier")
        manifest_value = run.configuration.get("stateManifest")
        state_hash = run.configuration.get("stateSnapshotSha256")
        if not isinstance(manifest_value, dict) or not isinstance(state_hash, str):
            raise _missing(
                "Tournament run has no frozen canonical state manifest",
                ("tournament_state_manifest",),
            )
        manifest = cast(dict[str, Any], manifest_value)
        if canonical_sha256(manifest) != state_hash:
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="tournament_state_hash_mismatch",
                title="Tournament state hash mismatch",
                detail="The retained tournament state manifest failed its content hash",
            )
        if manifest.get("tournamentId") != str(run.tournament_id):
            raise TournamentValidationError("frozen tournament manifest belongs to another run")
        existing = await self._session.scalar(
            select(TournamentSimulationSummary).where(
                TournamentSimulationSummary.simulation_run_id == run.id
            )
        )
        if existing is not None:
            return

        group_fixtures = cast(Sequence[Mapping[str, Any]], manifest["groupFixtures"])
        bracket_fixtures = cast(Sequence[Mapping[str, Any]], manifest["bracketFixtures"])
        state = self._engine_state(
            cast(Sequence[Mapping[str, Any]], manifest["groups"]),
            bracket_fixtures,
            tuple(
                self._result_from_manifest(cast(Mapping[str, Any], item["officialResult"]))
                for item in group_fixtures
                if item.get("officialResult") is not None
            ),
            {
                str(item["fixtureId"]): self._result_from_manifest(
                    cast(Mapping[str, Any], item["officialResult"])
                )
                for item in bracket_fixtures
                if item.get("officialResult") is not None
            },
        )
        summary = TournamentEngine(state, FrozenTournamentSampler(manifest)).simulate_many(
            run.iterations,
            run.seed,
        )
        summary_row = TournamentSimulationSummary(
            id=uuid.uuid4(),
            simulation_run_id=run.id,
            tournament_id=run.tournament_id,
            state_snapshot_sha256=state_hash,
            completed_results_locked=True,
            summary={
                "engineVersion": TOURNAMENT_ENGINE_VERSION,
                "seed": summary.seed,
                "simulationCount": summary.simulation_count,
                "profileSnapshot": manifest["profileSnapshot"],
                "predictionOverrideCount": len(
                    cast(Sequence[object], manifest["predictionOverrides"])
                ),
                "runnerUpProbabilities": {
                    team_id: probability.runner_up_probability
                    for team_id, probability in summary.teams.items()
                },
                "thirdPlaceFinishProbabilities": {
                    team_id: probability.third_place_probability
                    for team_id, probability in summary.teams.items()
                },
            },
        )
        # Persist the parent summary before its per-team advancement rows. Flush
        # ordering follows ORM relationship() dependencies, and these children
        # carry only a bare summary_id ForeignKey, so without an explicit flush
        # SQLAlchemy can emit the child INSERTs first and violate
        # fk_team_advancement_probabilities_summary_id.
        self._session.add(summary_row)
        await self._session.flush()
        self._session.add_all(
            TeamAdvancementProbability(
                id=uuid.uuid4(),
                summary_id=summary_row.id,
                team_id=uuid.UUID(team_id),
                round_of_32=probability.round_probabilities.get("round_of_32", 0.0),
                round_of_16=probability.round_probabilities.get("round_of_16", 0.0),
                quarterfinal=probability.round_probabilities.get("quarterfinal", 0.0),
                semifinal=probability.round_probabilities.get("semifinal", 0.0),
                final=probability.round_probabilities.get("final", 0.0),
                third_place=probability.third_place_probability,
                champion=probability.championship_probability,
                group_position_probabilities={
                    str(position): value
                    for position, value in enumerate(
                        probability.group_position_probabilities,
                        start=1,
                    )
                },
            )
            for team_id, probability in summary.teams.items()
        )
        run.result = {
            "summary_id": str(summary_row.id),
            "state_snapshot_sha256": state_hash,
            "simulation_count": summary.simulation_count,
            "completed_results_locked": True,
        }
        await self._session.flush()

    async def _groups_and_teams(
        self,
        tournament_id: uuid.UUID,
        group_matches: Sequence[Match],
    ) -> tuple[dict[str, tuple[uuid.UUID, tuple[uuid.UUID, ...]]], dict[uuid.UUID, Team]]:
        group_rows = list(
            await self._session.scalars(
                select(TournamentGroup)
                .join(Stage, Stage.id == TournamentGroup.stage_id)
                .where(Stage.tournament_id == tournament_id)
            )
        )
        if len(group_rows) != 12:
            raise _missing(
                "The 2026 tournament engine requires exactly twelve canonical groups",
                ("tournament.groups:12",),
                observedGroupCount=len(group_rows),
            )
        group_key_by_id: dict[uuid.UUID, str] = {}
        for group in group_rows:
            candidates = [group.code.strip(), group.name.strip()]
            key = next(
                (candidate.upper() for candidate in candidates if candidate.upper() in _GROUP_KEYS),
                None,
            )
            if key is None:
                key = next(
                    (
                        label_match.group(1).upper()
                        for candidate in candidates
                        if (label_match := _GROUP_NAME.search(candidate)) is not None
                    ),
                    None,
                )
            if key is None:
                raise _missing(
                    "A canonical group cannot be reconciled to FIFA group A-L",
                    (f"group_key:{group.id}",),
                )
            if key in group_key_by_id.values():
                raise _missing(
                    "Canonical group labels are not unique",
                    (f"duplicate_group_key:{key}",),
                )
            group_key_by_id[group.id] = key
        if set(group_key_by_id.values()) != _GROUP_KEYS:
            raise _missing(
                "Canonical groups do not cover FIFA groups A-L",
                tuple(
                    f"group:{key}" for key in sorted(_GROUP_KEYS - set(group_key_by_id.values()))
                ),
            )

        group_ids = set(group_key_by_id)
        memberships = list(
            await self._session.scalars(
                select(GroupMembership).where(GroupMembership.group_id.in_(group_ids))
            )
        )
        team_ids_by_group: dict[uuid.UUID, set[uuid.UUID]] = {
            group_id: set() for group_id in group_ids
        }
        for membership in memberships:
            team_ids_by_group[membership.group_id].add(membership.team_id)
        for match in group_matches:
            assert match.group_id is not None
            if match.group_id not in team_ids_by_group:
                raise _missing(
                    "A group fixture references a group outside this tournament",
                    (f"match_group:{match.id}",),
                )
            for participant in match.participants:
                if participant.team_id is not None:
                    team_ids_by_group[match.group_id].add(participant.team_id)

        missing: list[str] = []
        for group_id, team_ids in team_ids_by_group.items():
            if len(team_ids) != 4:
                missing.append(
                    f"group_membership:{group_key_by_id[group_id]}:expected=4:observed={len(team_ids)}"
                )
        all_team_ids = set().union(*team_ids_by_group.values())
        if missing or len(all_team_ids) != 48:
            if len(all_team_ids) != 48:
                missing.append(f"tournament_teams:expected=48:observed={len(all_team_ids)}")
            raise _missing(
                "Tournament simulation requires 48 distinct source-backed group participants",
                missing,
            )
        teams = {
            team.id: team
            for team in await self._session.scalars(select(Team).where(Team.id.in_(all_team_ids)))
        }
        if len(teams) != 48:
            raise _missing(
                "One or more canonical tournament teams are unavailable",
                tuple(f"team:{team_id}" for team_id in sorted(all_team_ids - set(teams), key=str)),
            )
        groups = {
            group_key_by_id[group_id]: (
                group_id,
                tuple(sorted(team_ids, key=str)),
            )
            for group_id, team_ids in team_ids_by_group.items()
        }
        return groups, teams

    async def _official_results(self, match_ids: set[uuid.UUID]) -> dict[uuid.UUID, OfficialResult]:
        return {
            result.match_id: result
            for result in await self._session.scalars(
                select(OfficialResult).where(OfficialResult.match_id.in_(match_ids))
            )
        }

    async def _fixture_evidence(self, matches: Sequence[Match]) -> dict[uuid.UUID, dict[str, Any]]:
        match_ids = {match.id for match in matches}
        rows = (
            await self._session.execute(
                select(EntityMapping.canonical_entity_id, Observation)
                .join(
                    Observation,
                    and_(
                        Observation.provider_id == EntityMapping.provider_id,
                        Observation.provider_entity_type == EntityMapping.entity_type,
                        Observation.provider_entity_id == EntityMapping.external_entity_id,
                    ),
                )
                .where(
                    EntityMapping.entity_type == "match",
                    EntityMapping.canonical_entity_id.in_(match_ids),
                    EntityMapping.valid_to.is_(None),
                    Observation.fact_type == "match.fixture",
                )
                .order_by(Observation.ingested_at.desc(), Observation.id.desc())
            )
        ).all()
        evidence: dict[uuid.UUID, dict[str, Any]] = {}
        for match_id, observation in rows:
            if match_id in evidence:
                continue
            match_number = observation.payload.get("match_number")
            evidence[match_id] = {
                "observationId": str(observation.id),
                "observationHash": observation.observation_hash,
                "providerEntityId": observation.provider_entity_id,
                "matchNumber": (
                    match_number
                    if isinstance(match_number, int) and not isinstance(match_number, bool)
                    else None
                ),
            }
        missing = [
            f"fixture_observation:{match.id}" for match in matches if match.id not in evidence
        ]
        if missing:
            raise _missing(
                "Every canonical fixture requires retained source observation evidence",
                missing,
            )
        return evidence

    async def _knockout_slots(
        self, match_ids: set[uuid.UUID]
    ) -> dict[tuple[uuid.UUID, str], KnockoutSlot]:
        if not match_ids:
            return {}
        rows = await self._session.scalars(
            select(KnockoutSlot).where(KnockoutSlot.match_id.in_(match_ids))
        )
        return {(slot.match_id, slot.side): slot for slot in rows}

    async def _historical_snapshot(
        self,
        *,
        tournament_id: uuid.UUID,
        cutoff: datetime,
    ) -> tuple[DataSnapshot, LeakageReport, list[HistoricalFeatureMatch]]:
        definitions = {
            **FEATURE_DEFINITION_VERSIONS,
            "tournamentProfiles": TOURNAMENT_PROFILE_VERSION,
        }
        configuration = {
            "purpose": "tournament-simulation-team-profiles",
            "tournamentId": str(tournament_id),
            "factTypes": ["match.historical_result"],
            "definitions": definitions,
        }
        snapshot = await SnapshotService(
            self._session,
            allow_test_fixtures=self._allow_test_fixtures,
        ).create(
            SnapshotCreate(
                purpose="tournament-simulation-team-profiles",
                cutoff_at=cutoff,
                effective_at=cutoff,
                knowledge_mode=KnowledgeMode.AS_KNOWN,
                required_fact_types=("match.historical_result",),
                fact_types=("match.historical_result",),
                feature_definition_versions=definitions,
                code_version=self._code_revision,
                configuration_hash=canonical_sha256(configuration),
            )
        )
        leakage = await LeakageValidator(self._session).validate(snapshot.id)
        if not leakage.passed:
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="tournament_profile_leakage_detected",
                title="Tournament profile leakage detected",
                detail="The shared historical profile snapshot failed temporal validation",
                metadata={
                    "snapshotId": str(snapshot.id),
                    "failures": [item.model_dump(mode="json") for item in leakage.failures],
                },
            )
        rows = (
            await self._session.execute(
                select(HistoricalMatchResult, Observation)
                .join(
                    DataSnapshotItem,
                    DataSnapshotItem.observation_id == HistoricalMatchResult.observation_id,
                )
                .join(Observation, Observation.id == HistoricalMatchResult.observation_id)
                .where(DataSnapshotItem.snapshot_id == snapshot.id)
                .order_by(HistoricalMatchResult.played_at, HistoricalMatchResult.external_key)
            )
        ).all()
        history = [
            HistoricalFeatureMatch(
                observation_id=result.observation_id,
                external_key=result.external_key,
                played_at=_utc(result.played_at),
                result_available_at=_utc(result.result_available_at),
                team_a_name=result.team_a_name,
                team_b_name=result.team_b_name,
                score_a=result.score_a,
                score_b=result.score_b,
                neutral_venue=result.neutral_venue,
                importance=result.importance,
                published_at=(
                    _utc(observation.published_at) if observation.published_at is not None else None
                ),
                first_observed_at=_utc(observation.first_observed_at),
            )
            for result, observation in rows
        ]
        if not history:
            raise _missing(
                "Tournament team profiles require source-backed historical results",
                ("match.historical_result",),
            )
        return snapshot, leakage, history

    def _derive_profiles(
        self,
        history: Sequence[HistoricalFeatureMatch],
        teams: Mapping[uuid.UUID, Team],
        *,
        cutoff: datetime,
    ) -> _HistoricalProfileSet:
        eligible_by_key: dict[str, HistoricalFeatureMatch] = {}
        for item in history:
            if _utc(item.played_at) >= cutoff or _utc(item.result_available_at) > cutoff:
                continue
            current = eligible_by_key.get(item.external_key)
            if current is None or (_utc(item.first_observed_at), str(item.observation_id)) > (
                _utc(current.first_observed_at),
                str(current.observation_id),
            ):
                eligible_by_key[item.external_key] = item
        eligible = sorted(
            eligible_by_key.values(),
            key=lambda item: (_utc(item.played_at), item.external_key, str(item.observation_id)),
        )
        if not eligible:
            raise _missing(
                "No historical results are eligible at the tournament state cutoff",
                ("eligible_historical_results",),
            )
        recent_start = cutoff - timedelta(days=365 * 8)
        recent_pool = [item for item in eligible if _utc(item.played_at) >= recent_start]
        scoring_pool = recent_pool if len(recent_pool) >= 100 else eligible[-3000:]
        global_goal_rate = sum(item.score_a + item.score_b for item in scoring_pool) / (
            2.0 * len(scoring_pool)
        )
        global_goal_rate = min(3.0, max(0.5, global_goal_rate))

        elo = DynamicElo()
        applied = 0
        skipped = 0
        last_played_by_team: dict[str, datetime] = {}
        for item in eligible:
            team_a = canonical_team_key(item.team_a_name)
            team_b = canonical_team_key(item.team_b_name)
            played = _utc(item.played_at)
            if (
                last_played_by_team.get(team_a) == played
                or last_played_by_team.get(team_b) == played
            ):
                skipped += 1
                continue
            try:
                elo.update(
                    EloMatch(
                        match_id=item.external_key,
                        home_team_id=team_a,
                        away_team_id=team_b,
                        played_at=played,
                        result_available_at=played + timedelta(days=1),
                        home_goals=item.score_a,
                        away_goals=item.score_b,
                        importance=item.importance,
                        neutral_venue=item.neutral_venue,
                    )
                )
            except ValueError:
                skipped += 1
                continue
            last_played_by_team[team_a] = played
            last_played_by_team[team_b] = played
            applied += 1

        profiles: dict[uuid.UUID, _TeamProfile] = {}
        canonical_owners: dict[str, uuid.UUID] = {}
        missing: list[str] = []
        for team_id, team in teams.items():
            team_key = canonical_team_key(team.name)
            owner = canonical_owners.get(team_key)
            if not team_key or (owner is not None and owner != team_id):
                missing.append(f"historical_team_identity:{team.name}")
                continue
            canonical_owners[team_key] = team_id
            attack, defence, recent_matches = _weighted_team_rates(
                eligible,
                team_key=team_key,
                cutoff_at=cutoff,
                global_goal_rate=global_goal_rate,
            )
            rating = elo.rating_at(team_key, cutoff)
            if recent_matches < 3 or rating.matches_played < 3:
                missing.append(
                    f"historical_team_profile:{team.name}:recent={recent_matches}:rated={rating.matches_played}"
                )
                continue
            profiles[team_id] = _TeamProfile(
                team_id=team_id,
                source_name=team.name,
                canonical_key=team_key,
                rating=rating.rating,
                rating_uncertainty=rating.uncertainty,
                rating_matches=rating.matches_played,
                recent_matches=recent_matches,
                attack_rate=attack,
                defence_rate=defence,
            )
        if missing:
            raise _missing(
                "Every tournament team needs a reconciled source-backed historical profile",
                missing,
            )
        return _HistoricalProfileSet(
            profiles=profiles,
            global_goal_rate=global_goal_rate,
            eligible_observation_ids=tuple(sorted(str(item.observation_id) for item in eligible)),
            elo_matches_applied=applied,
            chronology_collisions_skipped=skipped,
        )

    @staticmethod
    def _pair_estimates(profile_set: _HistoricalProfileSet) -> list[dict[str, Any]]:
        global_rate = profile_set.global_goal_rate
        estimates: list[dict[str, Any]] = []
        for team_a_id, team_b_id in itertools.combinations(
            sorted(profile_set.profiles, key=str), 2
        ):
            team_a = profile_set.profiles[team_a_id]
            team_b = profile_set.profiles[team_b_id]
            rating_difference = team_a.rating - team_b.rating
            rating_factor_a = math.exp(rating_difference / 1200.0)
            rating_factor_b = math.exp(-rating_difference / 1200.0)
            expected_a = (
                global_rate
                * (team_a.attack_rate / global_rate)
                * (team_b.defence_rate / global_rate)
                * rating_factor_a
            )
            expected_b = (
                global_rate
                * (team_b.attack_rate / global_rate)
                * (team_a.defence_rate / global_rate)
                * rating_factor_b
            )
            estimates.append(
                {
                    "teamA": str(team_a_id),
                    "teamB": str(team_b_id),
                    "expectedGoalsA": min(4.5, max(0.2, expected_a)),
                    "expectedGoalsB": min(4.5, max(0.2, expected_b)),
                    "inputClass": "baseline_model_estimate_from_frozen_data_snapshot",
                }
            )
        return estimates

    async def _latest_predictions(
        self,
        matches: Sequence[Match],
        *,
        cutoff: datetime,
    ) -> dict[uuid.UUID, MatchPrediction]:
        rows = list(
            await self._session.scalars(
                select(MatchPrediction)
                .where(
                    MatchPrediction.match_id.in_({match.id for match in matches}),
                    MatchPrediction.locked_at <= cutoff,
                )
                .order_by(
                    MatchPrediction.match_id,
                    MatchPrediction.locked_at.desc(),
                    MatchPrediction.created_at.desc(),
                    MatchPrediction.id.desc(),
                )
            )
        )
        latest: dict[uuid.UUID, MatchPrediction] = {}
        for prediction in rows:
            latest.setdefault(prediction.match_id, prediction)
        return latest

    async def _prediction_features(
        self,
        predictions: Iterable[MatchPrediction],
    ) -> dict[uuid.UUID, FeatureSnapshot]:
        materialized = list(predictions)
        feature_ids = {prediction.feature_snapshot_id for prediction in materialized}
        if not feature_ids:
            return {}
        return {
            feature.id: feature
            for feature in await self._session.scalars(
                select(FeatureSnapshot).where(FeatureSnapshot.id.in_(feature_ids))
            )
        }

    def _prediction_overrides(
        self,
        matches: Sequence[Match],
        results: Mapping[uuid.UUID, OfficialResult],
        predictions: Mapping[uuid.UUID, MatchPrediction],
        features: Mapping[uuid.UUID, FeatureSnapshot],
        teams: Mapping[uuid.UUID, Team],
    ) -> list[dict[str, Any]]:
        overrides: dict[frozenset[str], dict[str, Any]] = {}
        for match in matches:
            if match.id in results:
                continue
            participants = {participant.side: participant for participant in match.participants}
            if (
                set(participants) != {"A", "B"}
                or participants["A"].team_id is None
                or participants["B"].team_id is None
            ):
                continue
            prediction = predictions.get(match.id)
            if prediction is None:
                continue
            if _utc(prediction.cutoff_at) > _utc(match.kickoff_at):
                raise _missing(
                    "A saved prediction uses inputs after its fixture kickoff",
                    (f"prediction_cutoff:{prediction.id}",),
                )
            team_a = str(participants["A"].team_id)
            team_b = str(participants["B"].team_id)
            feature = features.get(prediction.feature_snapshot_id)
            if feature is None:
                raise _missing(
                    "A saved prediction's immutable feature snapshot is unavailable",
                    (f"feature_snapshot:{prediction.feature_snapshot_id}",),
                )
            expected_identities = (
                (
                    "team_a",
                    participants["A"].team_id,
                    feature.values.get("team_a", feature.values.get("teamA")),
                ),
                (
                    "team_b",
                    participants["B"].team_id,
                    feature.values.get("team_b", feature.values.get("teamB")),
                ),
            )
            for side, team_id, identity in expected_identities:
                assert team_id is not None
                canonical_key = (
                    identity.get("canonical_key", identity.get("canonicalKey"))
                    if isinstance(identity, dict)
                    else None
                )
                team = teams.get(team_id)
                if team is None or canonical_key != canonical_team_key(team.name):
                    raise _missing(
                        "A saved prediction cannot be attributed to the current resolved teams",
                        (f"prediction_team_identity:{prediction.id}:{side}",),
                    )
            scorelines: list[dict[str, Any]] = []
            raw_scorelines: list[tuple[int, int, float]] = []
            for cell in prediction.scoreline_distribution:
                try:
                    score_a = int(cell["score_a"])
                    score_b = int(cell["score_b"])
                    probability = float(cell["probability"])
                except (KeyError, TypeError, ValueError) as exc:
                    raise _missing(
                        "A saved prediction has an invalid scoreline distribution",
                        (f"scoreline_distribution:{prediction.id}",),
                    ) from exc
                raw_scorelines.append((score_a, score_b, probability))
                scorelines.append(
                    {"scoreA": score_a, "scoreB": score_b, "probability": probability}
                )
            _ScoreDistribution.from_scorelines(team_a, team_b, raw_scorelines)
            item = {
                "teamA": team_a,
                "teamB": team_b,
                "matchId": str(match.id),
                "predictionId": str(prediction.id),
                "configurationSha256": prediction.configuration_sha256,
                "dataSnapshotId": str(prediction.data_snapshot_id),
                "featureSnapshotId": str(prediction.feature_snapshot_id),
                "featureSnapshotSha256": feature.manifest_sha256,
                "modelVersionId": str(prediction.model_version_id),
                "lockedAt": _iso(prediction.locked_at),
                "scorelines": sorted(scorelines, key=lambda cell: (cell["scoreA"], cell["scoreB"])),
                "inputClass": "immutable_match_prediction_override",
            }
            key = frozenset((team_a, team_b))
            previous = overrides.get(key)
            if previous is not None and previous["scorelines"] != item["scorelines"]:
                raise _missing(
                    "Two unresolved fixtures have conflicting predictions for the same team pair",
                    (f"prediction_pair_conflict:{previous['predictionId']}:{prediction.id}",),
                )
            overrides[key] = item
        return sorted(overrides.values(), key=lambda item: (item["teamA"], item["teamB"]))

    @staticmethod
    def _group_manifest(
        groups: Mapping[str, tuple[uuid.UUID, tuple[uuid.UUID, ...]]],
    ) -> list[dict[str, Any]]:
        return [
            {
                "groupId": group_key,
                "canonicalGroupId": str(groups[group_key][0]),
                "teams": [str(team_id) for team_id in groups[group_key][1]],
            }
            for group_key in sorted(groups)
        ]

    def _group_fixture_manifest(
        self,
        matches: Sequence[Match],
        results: Mapping[uuid.UUID, OfficialResult],
        evidence: Mapping[uuid.UUID, Mapping[str, Any]],
    ) -> tuple[list[dict[str, Any]], tuple[MatchResult, ...]]:
        fixtures: list[dict[str, Any]] = []
        official: list[MatchResult] = []
        pairs_by_group: dict[uuid.UUID, set[frozenset[str]]] = {}
        missing: list[str] = []
        for match in matches:
            participants = {participant.side: participant for participant in match.participants}
            if (
                set(participants) != {"A", "B"}
                or participants["A"].team_id is None
                or participants["B"].team_id is None
            ):
                missing.append(f"group_fixture_participants:{match.id}")
                continue
            team_a = str(participants["A"].team_id)
            team_b = str(participants["B"].team_id)
            pair = frozenset((team_a, team_b))
            assert match.group_id is not None
            group_pairs = pairs_by_group.setdefault(match.group_id, set())
            if len(pair) != 2 or pair in group_pairs:
                missing.append(f"duplicate_group_fixture:{match.id}")
                continue
            group_pairs.add(pair)
            official_result = None
            result = results.get(match.id)
            if result is not None:
                engine_result, official_result = self._official_result_manifest(
                    match,
                    result,
                    knockout=False,
                )
                official.append(engine_result)
            elif match.status == "completed":
                missing.append(f"official_result:{match.id}")
            fixtures.append(
                {
                    "matchId": str(match.id),
                    "groupCanonicalId": str(match.group_id),
                    "teamA": team_a,
                    "teamB": team_b,
                    "fixtureObservation": dict(evidence[match.id]),
                    "officialResult": official_result,
                }
            )
        for group_id, pairs in pairs_by_group.items():
            if len(pairs) != 6:
                missing.append(f"group_fixtures:{group_id}:expected=6:observed={len(pairs)}")
        if len(pairs_by_group) != 12:
            missing.append(f"groups_with_fixtures:expected=12:observed={len(pairs_by_group)}")
        if missing:
            raise _missing(
                "The canonical group-stage fixture/result projection is incomplete",
                missing,
            )
        fixtures.sort(key=lambda item: (item["groupCanonicalId"], item["matchId"]))
        return fixtures, tuple(official)

    def _bracket_manifest(
        self,
        matches: Sequence[Match],
        results: Mapping[uuid.UUID, OfficialResult],
        evidence: Mapping[uuid.UUID, Mapping[str, Any]],
        knockout_slots: Mapping[tuple[uuid.UUID, str], KnockoutSlot],
    ) -> tuple[list[dict[str, Any]], dict[str, MatchResult]]:
        number_to_match: dict[int, Match] = {}
        for match in matches:
            match_number = evidence[match.id].get("matchNumber")
            if isinstance(match_number, int):
                if match_number in number_to_match:
                    raise _missing(
                        "Knockout match numbers are not unique",
                        (f"match_number:{match_number}",),
                    )
                number_to_match[match_number] = match
        fixtures: list[dict[str, Any]] = []
        official: dict[str, MatchResult] = {}
        missing: list[str] = []
        for match in matches:
            try:
                round_id = self._round_id(match.round_label)
            except ValueError:
                missing.append(f"knockout_round:{match.id}:{match.round_label}")
                continue
            participants = {participant.side: participant for participant in match.participants}
            if set(participants) != {"A", "B"}:
                missing.append(f"knockout_slots:{match.id}")
                continue
            slots: dict[str, dict[str, Any]] = {}
            for side in ("A", "B"):
                try:
                    slots[side] = self._slot_manifest(
                        match,
                        side,
                        participants[side].team_id,
                        participants[side].source_slot,
                        knockout_slots.get((match.id, side)),
                        number_to_match,
                    )
                except ValueError as exc:
                    missing.append(f"knockout_slot:{match.id}:{side}:{exc}")
            official_result = None
            result = results.get(match.id)
            if result is not None:
                if participants["A"].team_id is None or participants["B"].team_id is None:
                    missing.append(f"official_knockout_participants:{match.id}")
                else:
                    engine_result, official_result = self._official_result_manifest(
                        match,
                        result,
                        knockout=True,
                    )
                    official[str(match.id)] = engine_result
            elif match.status == "completed":
                missing.append(f"official_result:{match.id}")
            if set(slots) == {"A", "B"}:
                fixtures.append(
                    {
                        "fixtureId": str(match.id),
                        "matchId": str(match.id),
                        "matchNumber": evidence[match.id].get("matchNumber"),
                        "roundId": round_id,
                        "kickoffAt": _iso(match.kickoff_at),
                        "teamA": (
                            str(participants["A"].team_id)
                            if participants["A"].team_id is not None
                            else None
                        ),
                        "teamB": (
                            str(participants["B"].team_id)
                            if participants["B"].team_id is not None
                            else None
                        ),
                        "sourceSlotA": participants["A"].source_slot,
                        "sourceSlotB": participants["B"].source_slot,
                        "slotA": slots["A"],
                        "slotB": slots["B"],
                        "fixtureObservation": dict(evidence[match.id]),
                        "officialResult": official_result,
                    }
                )
        if missing:
            raise _missing(
                "The canonical knockout bracket cannot be resolved without inventing slots/results",
                missing,
            )
        fixtures.sort(
            key=lambda item: (
                self._round_sequence(str(item["roundId"])),
                str(item["kickoffAt"]),
                str(item["fixtureId"]),
            )
        )
        if len(fixtures) != 32:
            raise _missing(
                "The 48-team World Cup bracket requires exactly 32 knockout fixtures",
                (f"knockout_fixtures:expected=32:observed={len(fixtures)}",),
            )
        return fixtures, official

    @staticmethod
    def _round_id(round_label: str | None) -> str:
        normalized = re.sub(r"[^a-z0-9]+", " ", (round_label or "").casefold()).strip()
        if "round of 32" in normalized or normalized in {"r32", "round 32"}:
            return "round_of_32"
        if "round of 16" in normalized or normalized in {"r16", "round 16"}:
            return "round_of_16"
        if "quarter" in normalized:
            return "quarterfinal"
        if "semi" in normalized:
            return "semifinal"
        if "bronze" in normalized or "third" in normalized:
            return "third_place"
        if normalized == "final" or normalized.endswith(" final"):
            return "final"
        raise ValueError("unrecognized round label")

    @staticmethod
    def _round_sequence(round_id: str) -> int:
        return {
            "round_of_32": 1,
            "round_of_16": 2,
            "quarterfinal": 3,
            "semifinal": 4,
            "third_place": 5,
            "final": 6,
        }[round_id]

    def _slot_manifest(
        self,
        match: Match,
        side: str,
        resolved_team_id: uuid.UUID | None,
        source_slot: str | None,
        canonical_slot: KnockoutSlot | None,
        number_to_match: Mapping[int, Match],
    ) -> dict[str, Any]:
        if resolved_team_id is not None:
            return {
                "kind": "fixed_team",
                "teamId": str(resolved_team_id),
                "sourceSlot": source_slot,
                "resolutionObservationId": (
                    str(canonical_slot.resolution_observation_id)
                    if canonical_slot is not None
                    and canonical_slot.resolution_observation_id is not None
                    else None
                ),
            }
        if source_slot is None:
            raise ValueError("unresolved participant has no source slot")
        compact = re.sub(r"[\s_-]+", "", source_slot).upper()
        if canonical_slot is not None and canonical_slot.resolved_by_match_id is not None:
            if compact.startswith(("RU", "L", "LOSER")):
                return {
                    "kind": "loser",
                    "fixtureId": str(canonical_slot.resolved_by_match_id),
                    "sourceSlot": source_slot,
                }
            return {
                "kind": "winner",
                "fixtureId": str(canonical_slot.resolved_by_match_id),
                "sourceSlot": source_slot,
            }
        group_match = _GROUP_SLOT.fullmatch(compact)
        if group_match is not None:
            rank = int(group_match.group(1))
            group_id = group_match.group(2).upper()
            if rank == 3:
                return {
                    "kind": "qualified_third",
                    "groupId": group_id,
                    "sourceSlot": source_slot,
                }
            return {
                "kind": "group_rank",
                "groupId": group_id,
                "rank": rank,
                "sourceSlot": source_slot,
            }
        ambiguous = _AMBIGUOUS_THIRD_SLOT.fullmatch(compact)
        if ambiguous is not None:
            raise ValueError(f"ambiguous qualified-third slot {source_slot!r} is not yet resolved")
        winner = _WINNER_SLOT.fullmatch(compact)
        loser = _LOSER_SLOT.fullmatch(compact)
        dependency = winner or loser
        if dependency is not None:
            number = int(dependency.group(1))
            source = number_to_match.get(number)
            if source is None:
                raise ValueError(f"source match number {number} is unavailable")
            return {
                "kind": "winner" if winner is not None else "loser",
                "fixtureId": str(source.id),
                "sourceSlot": source_slot,
            }
        raise ValueError(f"unsupported source slot {source_slot!r}")

    def _official_result_manifest(
        self,
        match: Match,
        result: OfficialResult,
        *,
        knockout: bool,
    ) -> tuple[MatchResult, dict[str, Any]]:
        participants = {participant.side: participant for participant in match.participants}
        if (
            set(participants) != {"A", "B"}
            or participants["A"].team_id is None
            or participants["B"].team_id is None
        ):
            raise _missing(
                "An official result requires two resolved canonical participants",
                (f"official_result_participants:{result.id}",),
            )
        team_a = str(participants["A"].team_id)
        team_b = str(participants["B"].team_id)
        if knockout:
            score_a = result.score_a_final
            score_b = result.score_b_final
        else:
            if result.score_a_90 is None or result.score_b_90 is None:
                raise _missing(
                    "A group result requires a source-backed regulation score",
                    (f"regulation_score:{result.id}",),
                )
            score_a = result.score_a_90
            score_b = result.score_b_90
        extra_a: int | None = None
        extra_b: int | None = None
        penalties_a = result.score_a_penalties
        penalties_b = result.score_b_penalties
        if penalties_a is not None or penalties_b is not None:
            if penalties_a is None or penalties_b is None:
                raise _missing(
                    "An official shootout score must contain both teams",
                    (f"penalty_score:{result.id}",),
                )
            extra_a = 0
            extra_b = 0
        engine_result = MatchResult(
            team_a=team_a,
            team_b=team_b,
            goals_a_90=score_a,
            goals_b_90=score_b,
            extra_time_goals_a=extra_a,
            extra_time_goals_b=extra_b,
            penalties_a=penalties_a,
            penalties_b=penalties_b,
            official=True,
        )
        if knockout:
            winner = engine_result.winner(require_decisive=True)
            if result.winner_team_id is not None and winner != str(result.winner_team_id):
                raise _missing(
                    "The official winner conflicts with the retained final score",
                    (f"official_winner:{result.id}",),
                )
        manifest = {
            "officialResultId": str(result.id),
            "teamA": team_a,
            "teamB": team_b,
            "scoreAFinal": result.score_a_final,
            "scoreBFinal": result.score_b_final,
            "scoreA90": result.score_a_90,
            "scoreB90": result.score_b_90,
            "scoreAPenalties": penalties_a,
            "scoreBPenalties": penalties_b,
            "winnerTeamId": (
                str(result.winner_team_id) if result.winner_team_id is not None else None
            ),
            "providerResultType": result.provider_result_type,
            "confirmedAt": _iso(result.confirmed_at),
            "lockedAt": _iso(result.locked_at),
            "sourceReference": result.source_reference,
            "engineScoreA": score_a,
            "engineScoreB": score_b,
            "official": True,
        }
        return engine_result, manifest

    @staticmethod
    def _result_from_manifest(value: Mapping[str, Any]) -> MatchResult:
        penalties_a = value.get("scoreAPenalties")
        penalties_b = value.get("scoreBPenalties")
        has_penalties = penalties_a is not None or penalties_b is not None
        return MatchResult(
            team_a=str(value["teamA"]),
            team_b=str(value["teamB"]),
            goals_a_90=int(value["engineScoreA"]),
            goals_b_90=int(value["engineScoreB"]),
            extra_time_goals_a=0 if has_penalties else None,
            extra_time_goals_b=0 if has_penalties else None,
            penalties_a=int(penalties_a) if penalties_a is not None else None,
            penalties_b=int(penalties_b) if penalties_b is not None else None,
            official=True,
        )

    @classmethod
    def _engine_state(
        cls,
        groups: Sequence[Mapping[str, Any]],
        bracket: Sequence[Mapping[str, Any]],
        official_group_results: tuple[MatchResult, ...],
        official_knockout_results: Mapping[str, MatchResult],
    ) -> TournamentState:
        return TournamentState(
            groups=tuple(
                GroupDefinition(
                    group_id=str(group["groupId"]),
                    teams=tuple(str(team_id) for team_id in cast(Sequence[Any], group["teams"])),
                )
                for group in groups
            ),
            bracket=BracketPlan(
                tuple(
                    KnockoutFixture(
                        fixture_id=str(fixture["fixtureId"]),
                        round_id=str(fixture["roundId"]),
                        team_a_slot=cls._engine_slot(cast(Mapping[str, Any], fixture["slotA"])),
                        team_b_slot=cls._engine_slot(cast(Mapping[str, Any], fixture["slotB"])),
                        championship=fixture["roundId"] == "final",
                        third_place=fixture["roundId"] == "third_place",
                    )
                    for fixture in bracket
                )
            ),
            official_group_results=official_group_results,
            official_knockout_results=official_knockout_results,
        )

    @staticmethod
    def _engine_slot(value: Mapping[str, Any]) -> Any:
        kind = value["kind"]
        if kind == "fixed_team":
            return FixedTeamSlot(str(value["teamId"]))
        if kind == "group_rank":
            return GroupRankSlot(str(value["groupId"]), int(value["rank"]))
        if kind == "qualified_third":
            return QualifiedThirdSlot(str(value["groupId"]))
        if kind == "winner":
            return WinnerSlot(str(value["fixtureId"]))
        if kind == "loser":
            return LoserSlot(str(value["fixtureId"]))
        raise TournamentValidationError(f"unsupported frozen bracket slot kind {kind!r}")
