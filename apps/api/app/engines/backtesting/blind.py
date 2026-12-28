"""Result-free prediction locking and explicit reveal/evaluation domain objects."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

from app.engines.prediction.poisson import OutcomeProbabilities

from .cutoff import KnowledgeMode, require_aware
from .leakage import LeakageValidation
from .metrics import (
    EvaluationScores,
    ExpectedGoalsError,
    MatchOutcome,
    evaluate_outcome,
    expected_goals_error,
    outcome_from_score,
)


@dataclass(frozen=True, slots=True)
class LockedBlindPrediction:
    """The pre-reveal type intentionally contains no actual-result field."""

    prediction_id: str
    match_id: str
    feature_snapshot_fingerprint: str
    leakage_pass_hash: str
    cutoff: datetime
    knowledge_mode: KnowledgeMode
    locked_at: datetime
    probabilities: OutcomeProbabilities
    home_expected_goals: float
    away_expected_goals: float
    model_version: str

    def __post_init__(self) -> None:
        if not all(
            (
                self.prediction_id,
                self.match_id,
                self.feature_snapshot_fingerprint,
                self.leakage_pass_hash,
                self.model_version,
            )
        ):
            raise ValueError("locked prediction identifiers cannot be empty")
        cutoff = require_aware(self.cutoff, "cutoff")
        if require_aware(self.locked_at, "locked_at") < cutoff:
            raise ValueError("prediction cannot be locked before its cutoff")
        if any(
            not math.isfinite(value) or value < 0.0
            for value in (self.home_expected_goals, self.away_expected_goals)
        ):
            raise ValueError("expected goals must be finite and non-negative")


@dataclass(frozen=True, slots=True)
class ActualMatchOutcome:
    match_id: str
    home_goals: int
    away_goals: int
    result_available_at: datetime
    home_observed_xg: float | None = None
    away_observed_xg: float | None = None

    def __post_init__(self) -> None:
        if not self.match_id:
            raise ValueError("match_id cannot be empty")
        if self.home_goals < 0 or self.away_goals < 0:
            raise ValueError("goals cannot be negative")
        require_aware(self.result_available_at, "result_available_at")
        if (self.home_observed_xg is None) != (self.away_observed_xg is None):
            raise ValueError("observed xG must be supplied for both teams or neither")
        observed = (self.home_observed_xg, self.away_observed_xg)
        if any(
            value is not None and (not math.isfinite(value) or value < 0.0) for value in observed
        ):
            raise ValueError("observed xG must be finite and non-negative")


@dataclass(frozen=True, slots=True)
class RevealedEvaluation:
    prediction_id: str
    match_id: str
    revealed_at: datetime
    outcome: MatchOutcome
    home_goals: int
    away_goals: int
    scores: EvaluationScores
    expected_goals: ExpectedGoalsError | None


def lock_blind_prediction(
    *,
    prediction_id: str,
    match_id: str,
    feature_snapshot_fingerprint: str,
    cutoff: datetime,
    knowledge_mode: KnowledgeMode,
    locked_at: datetime,
    probabilities: OutcomeProbabilities,
    home_expected_goals: float,
    away_expected_goals: float,
    model_version: str,
    leakage_validation: LeakageValidation,
) -> LockedBlindPrediction:
    if not leakage_validation.passed or leakage_validation.pass_hash is None:
        raise ValueError("prediction cannot lock until leakage validation passes")
    if leakage_validation.snapshot_fingerprint != feature_snapshot_fingerprint:
        raise ValueError("leakage validation belongs to a different feature snapshot")
    return LockedBlindPrediction(
        prediction_id=prediction_id,
        match_id=match_id,
        feature_snapshot_fingerprint=feature_snapshot_fingerprint,
        leakage_pass_hash=leakage_validation.pass_hash,
        cutoff=cutoff,
        knowledge_mode=knowledge_mode,
        locked_at=locked_at,
        probabilities=probabilities,
        home_expected_goals=home_expected_goals,
        away_expected_goals=away_expected_goals,
        model_version=model_version,
    )


def reveal_and_evaluate(
    prediction: LockedBlindPrediction,
    actual: ActualMatchOutcome,
    *,
    revealed_at: datetime,
) -> RevealedEvaluation:
    reveal_time = require_aware(revealed_at, "revealed_at")
    if actual.match_id != prediction.match_id:
        raise ValueError("actual outcome belongs to a different match")
    if reveal_time < require_aware(prediction.locked_at, "locked_at"):
        raise ValueError("reveal cannot occur before prediction lock")
    if reveal_time < require_aware(actual.result_available_at, "result_available_at"):
        raise ValueError("reveal cannot occur before the result is available")
    outcome = outcome_from_score(actual.home_goals, actual.away_goals)
    xg_error: ExpectedGoalsError | None = None
    if actual.home_observed_xg is not None and actual.away_observed_xg is not None:
        xg_error = expected_goals_error(
            prediction.home_expected_goals,
            prediction.away_expected_goals,
            actual.home_observed_xg,
            actual.away_observed_xg,
        )
    return RevealedEvaluation(
        prediction_id=prediction.prediction_id,
        match_id=prediction.match_id,
        revealed_at=reveal_time,
        outcome=outcome,
        home_goals=actual.home_goals,
        away_goals=actual.away_goals,
        scores=evaluate_outcome(prediction.probabilities, outcome),
        expected_goals=xg_error,
    )
