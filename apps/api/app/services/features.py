"""Leakage-safe preparation of baseline model inputs.

The feature layer deliberately reads historical results through a frozen
``DataSnapshot`` manifest.  It never queries the mutable historical projection
as a whole, which keeps an old prediction reproducible after later ingestions.
"""

from __future__ import annotations

import math
import re
import unicodedata
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from starlette import status

from app.core.errors import AppError
from app.engines.prediction import DynamicElo, EloMatch
from app.ingestion.hashing import canonical_sha256
from app.models.competition import Match, Team
from app.models.intelligence import FeatureSnapshot, HistoricalMatchResult, ModelVersion
from app.models.provenance import DataSnapshotItem, Observation
from app.schemas.provenance import KnowledgeMode, LeakageReport, SnapshotCreate
from app.services.snapshots import LeakageValidator, SnapshotService

FEATURE_DEFINITION_VERSIONS = {
    "entity-normalization": "international-team-aliases-v1",
    "rating": "dynamic-elo-v1",
    "recent-scoring": "time-decay-shrinkage-v1",
    "expected-goals": "score-rate-v1",
}
BASELINE_MODEL_NAME = "baseline-dynamic-elo-dixon-coles"
BASELINE_MODEL_VERSION = "1.0.0"

# Explicit reconciliation rules for names used differently by FIFA and the CC0
# international-results source.  The original names remain in provenance and
# the applied normalization version is frozen into every feature manifest.
_TEAM_ALIASES = {
    "cape verde": "cabo verde",
    "china pr": "china",
    "congo dr": "dr congo",
    "czech republic": "czechia",
    "east timor": "timor leste",
    "iran": "ir iran",
    "ivory coast": "cote d ivoire",
    "north korea": "korea dpr",
    "republic of ireland": "ireland",
    "russia": "russian federation",
    "south korea": "korea republic",
    "syria": "syrian arab republic",
    "taiwan": "chinese taipei",
    "turkey": "turkiye",
    "usa": "united states",
    "vietnam": "viet nam",
}


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def canonical_team_key(name: str) -> str:
    """Return a stable, versioned comparison key without hiding the source name."""

    decomposed = unicodedata.normalize("NFKD", name)
    ascii_name = "".join(
        character for character in decomposed if not unicodedata.combining(character)
    )
    simplified = re.sub(r"[^a-z0-9]+", " ", ascii_name.casefold()).strip()
    return _TEAM_ALIASES.get(simplified, simplified)


@dataclass(frozen=True, slots=True)
class HistoricalFeatureMatch:
    observation_id: uuid.UUID
    external_key: str
    played_at: datetime
    result_available_at: datetime
    team_a_name: str
    team_b_name: str
    score_a: int
    score_b: int
    neutral_venue: bool
    importance: float
    published_at: datetime | None
    first_observed_at: datetime


@dataclass(frozen=True, slots=True)
class DerivedBaselineFeatures:
    values: dict[str, Any]
    lineage: list[dict[str, Any]]
    max_input_published_at: datetime | None
    max_input_observed_at: datetime | None


@dataclass(frozen=True, slots=True)
class PreparedPredictionInputs:
    feature_snapshot: FeatureSnapshot
    model_version: ModelVersion
    leakage_report: LeakageReport


def _prerequisite_error(detail: str, *, missing: Sequence[str]) -> AppError:
    return AppError(
        status_code=status.HTTP_409_CONFLICT,
        code="prediction_prerequisites_missing",
        title="Prediction prerequisites missing",
        detail=detail,
        metadata={"missing": list(missing)},
    )


def _weighted_team_rates(
    matches: Sequence[HistoricalFeatureMatch],
    *,
    team_key: str,
    cutoff_at: datetime,
    global_goal_rate: float,
    limit: int = 24,
    half_life_days: float = 365.0,
    prior_matches: float = 6.0,
) -> tuple[float, float, int]:
    team_matches = [
        item
        for item in matches
        if team_key in {canonical_team_key(item.team_a_name), canonical_team_key(item.team_b_name)}
    ]
    team_matches.sort(key=lambda item: (_utc(item.played_at), item.external_key), reverse=True)
    selected = team_matches[:limit]
    weighted_for = 0.0
    weighted_against = 0.0
    total_weight = 0.0
    cutoff = _utc(cutoff_at)
    for item in selected:
        age_days = max(0.0, (cutoff - _utc(item.played_at)).total_seconds() / 86_400.0)
        weight = 0.5 ** (age_days / half_life_days)
        is_a = canonical_team_key(item.team_a_name) == team_key
        goals_for = item.score_a if is_a else item.score_b
        goals_against = item.score_b if is_a else item.score_a
        weighted_for += weight * goals_for
        weighted_against += weight * goals_against
        total_weight += weight
    denominator = total_weight + prior_matches
    attack_rate = (weighted_for + prior_matches * global_goal_rate) / denominator
    defence_rate = (weighted_against + prior_matches * global_goal_rate) / denominator
    return attack_rate, defence_rate, len(selected)


_FORMATION_433 = (
    ("GK", 6.0, 34.0),
    ("DF", 25.0, 9.0),
    ("DF", 22.0, 26.0),
    ("DF", 22.0, 42.0),
    ("DF", 25.0, 59.0),
    ("MF", 45.0, 18.0),
    ("MF", 40.0, 34.0),
    ("MF", 45.0, 50.0),
    ("FW", 68.0, 12.0),
    ("FW", 72.0, 34.0),
    ("FW", 68.0, 56.0),
)


def _anonymous_players(
    team_key: str,
    *,
    starters: bool,
    pass_accuracy: float,
) -> list[dict[str, Any]]:
    roles = (
        ("GK", "DF", "DF", "DF", "DF", "MF", "MF", "MF", "FW", "FW", "FW")
        if starters
        else ("GK", "DF", "DF", "MF", "MF", "FW", "FW")
    )
    offset = 0 if starters else 20
    role_pass_delta = {"GK": -0.06, "DF": -0.02, "MF": 0.03, "FW": 0.0}
    shot_weights = {"GK": 0.01, "DF": 0.28, "MF": 0.78, "FW": 1.5}
    foul_tendencies = {"GK": 0.04, "DF": 0.58, "MF": 0.4, "FW": 0.2}
    penalty_rates = {"GK": 0.55, "DF": 0.67, "MF": 0.74, "FW": 0.78}
    return [
        {
            # These are simulation-role identifiers, never claimed player identities.
            "player_id": f"anonymous:{team_key}:{offset + index + 1}",
            "shirt_number": offset + index + 1,
            "role": role,
            "pass_skill": min(0.96, max(0.55, pass_accuracy + role_pass_delta[role])),
            "shot_weight": shot_weights[role],
            "foul_tendency": foul_tendencies[role],
            "penalty_conversion": penalty_rates[role],
            "stamina": 0.84,
        }
        for index, role in enumerate(roles)
    ]


def _event_team_profile(
    *,
    team_key: str,
    rating: float,
    expected_goals: float,
) -> dict[str, Any]:
    pass_accuracy = min(0.9, max(0.72, 0.8 + (rating - 1500.0) / 5000.0))
    expected_shots = max(4, math.ceil(expected_goals / 0.18))
    extra_time_xg = expected_goals / 3.0
    extra_time_shots = max(2, math.ceil(extra_time_xg / 0.18))
    return {
        "team_id": team_key,
        "starters": _anonymous_players(
            team_key,
            starters=True,
            pass_accuracy=pass_accuracy,
        ),
        "bench": _anonymous_players(
            team_key,
            starters=False,
            pass_accuracy=pass_accuracy,
        ),
        "formation": [{"role": role, "x": x, "y": y} for role, x, y in _FORMATION_433],
        "expected_goals_regulation": expected_goals,
        "expected_shots_regulation": expected_shots,
        "expected_goals_extra_time": extra_time_xg,
        "expected_shots_extra_time": extra_time_shots,
        "max_shot_xg": 0.5,
        "possession_strength": math.exp((rating - 1500.0) / 800.0),
        "pass_accuracy_base": pass_accuracy,
        "foul_probability": 0.08,
        "yellow_probability_per_foul": 0.35,
        "red_probability_per_foul": 0.015,
        "corner_probability": 0.06,
        "non_goal_on_target_probability": 0.35,
        "blocked_shot_corner_probability": 0.25,
        "penalty_save_probability": 0.18,
    }


def derive_baseline_features(
    matches: Sequence[HistoricalFeatureMatch],
    *,
    team_a_name: str,
    team_b_name: str,
    cutoff_at: datetime,
    neutral_venue: bool,
    knockout: bool = False,
) -> DerivedBaselineFeatures:
    """Derive transparent score-rate features from already-frozen observations."""

    cutoff = _utc(cutoff_at)
    eligible_by_key: dict[str, HistoricalFeatureMatch] = {}
    for item in matches:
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
        raise _prerequisite_error(
            "No source-backed historical results are eligible at the requested cutoff",
            missing=("match.historical_result",),
        )

    team_a_key = canonical_team_key(team_a_name)
    team_b_key = canonical_team_key(team_b_name)
    if not team_a_key or not team_b_key or team_a_key == team_b_key:
        raise _prerequisite_error(
            "The target teams could not be reconciled to distinct historical identities",
            missing=("team_a_identity", "team_b_identity"),
        )

    recent_window_start = cutoff - timedelta(days=365 * 8)
    recent_pool = [item for item in eligible if _utc(item.played_at) >= recent_window_start]
    scoring_pool = recent_pool if len(recent_pool) >= 100 else eligible[-3000:]
    global_goal_rate = sum(item.score_a + item.score_b for item in scoring_pool) / (
        2.0 * len(scoring_pool)
    )
    global_goal_rate = min(3.0, max(0.5, global_goal_rate))

    attack_a, defence_a, history_a = _weighted_team_rates(
        eligible,
        team_key=team_a_key,
        cutoff_at=cutoff,
        global_goal_rate=global_goal_rate,
    )
    attack_b, defence_b, history_b = _weighted_team_rates(
        eligible,
        team_key=team_b_key,
        cutoff_at=cutoff,
        global_goal_rate=global_goal_rate,
    )
    if history_a < 3 or history_b < 3:
        missing = []
        if history_a < 3:
            missing.append(f"historical_results:{team_a_name}")
        if history_b < 3:
            missing.append(f"historical_results:{team_b_name}")
        raise _prerequisite_error(
            "At least three historical results per target team are required",
            missing=missing,
        )

    # Input eligibility uses the conservative source-availability timestamps above.
    # After selection, Elo is fit in match order; the derived day+1 timestamp is an
    # ordering device, not a claim about when the source originally published a row.
    elo = DynamicElo()
    applied = 0
    skipped_same_day = 0
    last_played_by_team: dict[str, datetime] = {}
    for item in eligible:
        home_key = canonical_team_key(item.team_a_name)
        away_key = canonical_team_key(item.team_b_name)
        played = _utc(item.played_at)
        if (
            last_played_by_team.get(home_key) == played
            or last_played_by_team.get(away_key) == played
        ):
            skipped_same_day += 1
            continue
        try:
            elo.update(
                EloMatch(
                    match_id=item.external_key,
                    home_team_id=home_key,
                    away_team_id=away_key,
                    played_at=played,
                    result_available_at=played + timedelta(days=1),
                    home_goals=item.score_a,
                    away_goals=item.score_b,
                    importance=item.importance,
                    neutral_venue=item.neutral_venue,
                )
            )
        except ValueError:
            # Source duplicates or chronology collisions are excluded deterministically
            # and disclosed in the feature values instead of silently changing order.
            skipped_same_day += 1
            continue
        last_played_by_team[home_key] = played
        last_played_by_team[away_key] = played
        applied += 1

    rating_a = elo.rating_at(team_a_key, cutoff)
    rating_b = elo.rating_at(team_b_key, cutoff)
    if rating_a.matches_played < 3 or rating_b.matches_played < 3:
        raise _prerequisite_error(
            "The chronological rating model has insufficient target-team history",
            missing=("team_rating_history",),
        )

    rating_difference = rating_a.rating - rating_b.rating
    rating_factor_a = math.exp(rating_difference / 1200.0)
    rating_factor_b = math.exp(-rating_difference / 1200.0)
    venue_factor = 1.0 if neutral_venue else math.exp(60.0 / 1200.0)
    expected_a = global_goal_rate * (attack_a / global_goal_rate) * (defence_b / global_goal_rate)
    expected_b = global_goal_rate * (attack_b / global_goal_rate) * (defence_a / global_goal_rate)
    expected_a = min(4.5, max(0.2, expected_a * rating_factor_a * venue_factor))
    expected_b = min(4.5, max(0.2, expected_b * rating_factor_b / venue_factor))
    normalized_uncertainty = min(
        1.0, max(0.0, (rating_a.uncertainty + rating_b.uncertainty) / 700.0)
    )

    published_values = [
        _utc(item.published_at) for item in eligible if item.published_at is not None
    ]
    observed_values = [_utc(item.first_observed_at) for item in eligible]
    observation_ids = sorted(str(item.observation_id) for item in eligible)
    values: dict[str, Any] = {
        "expected_goals": {"team_a": expected_a, "team_b": expected_b},
        "global_goals_per_team": global_goal_rate,
        "team_a": {
            "source_name": team_a_name,
            "canonical_key": team_a_key,
            "rating": rating_a.rating,
            "rating_uncertainty": rating_a.uncertainty,
            "rating_matches": rating_a.matches_played,
            "recent_matches": history_a,
            "recent_goals_for_rate": attack_a,
            "recent_goals_against_rate": defence_a,
        },
        "team_b": {
            "source_name": team_b_name,
            "canonical_key": team_b_key,
            "rating": rating_b.rating,
            "rating_uncertainty": rating_b.uncertainty,
            "rating_matches": rating_b.matches_played,
            "recent_matches": history_b,
            "recent_goals_for_rate": attack_b,
            "recent_goals_against_rate": defence_b,
        },
        "normalized_rating_uncertainty": normalized_uncertainty,
        "history_observation_count": len(eligible),
        "elo_matches_applied": applied,
        "chronology_collisions_skipped": skipped_same_day,
        # These are deliberately absent until approved sources supply them.
        "optional_total": 5,
        "optional_available": 0,
        "optional_missing": [
            "confirmed_lineups",
            "player_availability",
            "weather",
            "travel_rest",
            "player_level_performance",
        ],
        "stale_inputs": 0,
        "conflicting_inputs": 0,
        "event_engine": {
            "input_classification": "model_generated_anonymous_roles",
            "uses_confirmed_players": False,
            "formation_status": "baseline_model_estimate",
            "team_a": _event_team_profile(
                team_key=team_a_key,
                rating=rating_a.rating,
                expected_goals=expected_a,
            ),
            "team_b": _event_team_profile(
                team_key=team_b_key,
                rating=rating_b.rating,
                expected_goals=expected_b,
            ),
            "knockout": knockout,
            "rules": {},
        },
    }
    lineage = [
        {
            "input": "data_snapshot_items:match.historical_result",
            "observation_count": len(observation_ids),
            "observation_ids_sha256": canonical_sha256(observation_ids),
            "definition_versions": FEATURE_DEFINITION_VERSIONS,
            "eligibility": "played_at < cutoff and result_available_at <= cutoff",
            "elo_ordering": "source match date plus one day after cutoff eligibility",
        }
    ]
    return DerivedBaselineFeatures(
        values=values,
        lineage=lineage,
        max_input_published_at=max(published_values, default=None),
        max_input_observed_at=max(observed_values, default=None),
    )


class BaselineFeatureService:
    """Freeze, validate, and materialize one reproducible baseline feature set."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        code_revision: str,
        allow_test_fixtures: bool = False,
    ) -> None:
        self._session = session
        self._code_revision = code_revision
        self._allow_test_fixtures = allow_test_fixtures

    async def prepare(
        self,
        match_id: uuid.UUID,
        *,
        cutoff_at: datetime,
        knowledge_mode: KnowledgeMode,
    ) -> PreparedPredictionInputs:
        match = await self._session.scalar(
            select(Match).where(Match.id == match_id).options(selectinload(Match.participants))
        )
        if match is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="match_not_found",
                title="Match not found",
                detail="The requested match does not exist",
            )
        cutoff = _utc(cutoff_at)
        kickoff = _utc(match.kickoff_at)
        if cutoff > kickoff:
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="post_kickoff_features_blocked",
                title="Post-kickoff features blocked",
                detail="The feature cutoff cannot be later than kickoff",
            )
        participant_by_side = {item.side: item for item in match.participants}
        if set(participant_by_side) != {"A", "B"} or any(
            participant_by_side[side].team_id is None for side in ("A", "B")
        ):
            raise _prerequisite_error(
                "Both target match participants must be resolved before prediction",
                missing=("team_a", "team_b"),
            )
        team_ids = {
            participant.team_id
            for participant in participant_by_side.values()
            if participant.team_id is not None
        }
        teams = {
            team.id: team
            for team in await self._session.scalars(select(Team).where(Team.id.in_(team_ids)))
        }
        team_a_id = participant_by_side["A"].team_id
        team_b_id = participant_by_side["B"].team_id
        assert team_a_id is not None and team_b_id is not None
        team_a = teams.get(team_a_id)
        team_b = teams.get(team_b_id)
        if team_a is None or team_b is None:
            raise _prerequisite_error(
                "Target team records are missing",
                missing=("team_a", "team_b"),
            )

        snapshot_configuration = {
            "purpose": "match-prediction-baseline",
            "definitions": FEATURE_DEFINITION_VERSIONS,
            "fact_types": ["match.historical_result", "match.fixture"],
            "required_fact_types": ["match.historical_result", "match.fixture"],
        }
        snapshot = await SnapshotService(
            self._session,
            allow_test_fixtures=self._allow_test_fixtures,
        ).create(
            SnapshotCreate(
                purpose="match-prediction-baseline",
                cutoff_at=cutoff,
                effective_at=kickoff,
                knowledge_mode=knowledge_mode,
                target_match_id=match.id,
                required_fact_types=("match.historical_result", "match.fixture"),
                fact_types=("match.historical_result", "match.fixture"),
                feature_definition_versions=FEATURE_DEFINITION_VERSIONS,
                code_version=self._code_revision,
                configuration_hash=canonical_sha256(snapshot_configuration),
            )
        )
        leakage_report = await LeakageValidator(self._session).validate(snapshot.id)
        if not leakage_report.passed:
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="feature_leakage_detected",
                title="Feature leakage detected",
                detail="The frozen input manifest did not pass temporal validation",
                metadata={
                    "snapshotId": str(snapshot.id),
                    "failures": [item.model_dump(mode="json") for item in leakage_report.failures],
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
        derived = derive_baseline_features(
            history,
            team_a_name=team_a.name,
            team_b_name=team_b.name,
            cutoff_at=cutoff,
            neutral_venue=match.neutral_venue,
            knockout=match.group_id is None,
        )
        available_counts = snapshot.completeness_report.get("available_counts", {})
        fixture_evidence_available = (
            isinstance(available_counts, dict)
            and int(available_counts.get("match.fixture", 0)) > 0
        )
        derived.values["target_fixture_provenance"] = (
            "cutoff_eligible_observation"
            if fixture_evidence_available
            else "reconstructed_target_identity_without_verified_publication_time"
        )
        derived.values["target_fixture_publication_verified"] = fixture_evidence_available
        feature_manifest = {
            "data_snapshot_id": str(snapshot.id),
            "data_snapshot_sha256": snapshot.manifest_sha256,
            "match_id": str(match.id),
            "cutoff_at": cutoff.isoformat(),
            "definition_versions": FEATURE_DEFINITION_VERSIONS,
            "values": derived.values,
            "lineage": derived.lineage,
        }
        feature_manifest_sha256 = canonical_sha256(feature_manifest)
        feature = await self._session.scalar(
            select(FeatureSnapshot).where(
                FeatureSnapshot.manifest_sha256 == feature_manifest_sha256
            )
        )
        if feature is None:
            feature = FeatureSnapshot(
                id=uuid.uuid4(),
                data_snapshot_id=snapshot.id,
                match_id=match.id,
                cutoff_at=cutoff,
                definition_versions=FEATURE_DEFINITION_VERSIONS,
                values=derived.values,
                lineage=derived.lineage,
                manifest_sha256=feature_manifest_sha256,
                max_input_published_at=derived.max_input_published_at,
                max_input_observed_at=derived.max_input_observed_at,
            )
            self._session.add(feature)

        model = await self._baseline_model()
        await self._session.flush()
        return PreparedPredictionInputs(
            feature_snapshot=feature,
            model_version=model,
            leakage_report=leakage_report,
        )

    async def _baseline_model(self) -> ModelVersion:
        model = await self._session.scalar(
            select(ModelVersion).where(
                ModelVersion.name == BASELINE_MODEL_NAME,
                ModelVersion.version == BASELINE_MODEL_VERSION,
            )
        )
        if model is not None:
            return model
        model = ModelVersion(
            id=uuid.uuid4(),
            name=BASELINE_MODEL_NAME,
            version=BASELINE_MODEL_VERSION,
            engine_type="dixon_coles",
            status="validated",
            training_cutoff_at=None,
            configuration={
                "max_goals": 12,
                "rho": -0.06,
                "rating_model": "dynamic-elo-v1",
                "expected_goals_feature": "score-rate-v1",
                "calibration": "not-yet-out-of-time-calibrated",
            },
            metrics={
                "calibration_support": 0.0,
                "validation_scope": "probability-and-replay-invariants-only",
            },
            artifact_uri=None,
            artifact_sha256=None,
            code_revision=self._code_revision,
            published_at=None,
            published_by_user_id=None,
        )
        self._session.add(model)
        return model
