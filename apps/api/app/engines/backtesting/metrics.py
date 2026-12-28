"""Proper scoring rules, xG error, and reliability calibration metrics."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

from app.engines.prediction.poisson import OutcomeProbabilities


class MatchOutcome(StrEnum):
    HOME_WIN = "home-win"
    DRAW = "draw"
    AWAY_WIN = "away-win"

    @property
    def class_index(self) -> int:
        return {
            MatchOutcome.HOME_WIN: 0,
            MatchOutcome.DRAW: 1,
            MatchOutcome.AWAY_WIN: 2,
        }[self]


def outcome_from_score(home_goals: int, away_goals: int) -> MatchOutcome:
    if home_goals < 0 or away_goals < 0:
        raise ValueError("goals cannot be negative")
    if home_goals > away_goals:
        return MatchOutcome.HOME_WIN
    if home_goals < away_goals:
        return MatchOutcome.AWAY_WIN
    return MatchOutcome.DRAW


def multiclass_brier_score(
    probabilities: OutcomeProbabilities,
    outcome: MatchOutcome,
) -> float:
    """Unscaled three-class Brier score (zero best, two worst)."""

    return sum(
        (probability - (1.0 if index == outcome.class_index else 0.0)) ** 2
        for index, probability in enumerate(probabilities.as_tuple())
    )


def logarithmic_loss(
    probabilities: OutcomeProbabilities,
    outcome: MatchOutcome,
    *,
    epsilon: float = 1e-15,
) -> float:
    if not math.isfinite(epsilon) or not 0.0 < epsilon < 0.5:
        raise ValueError("epsilon must be finite and in (0, 0.5)")
    probability = probabilities.as_tuple()[outcome.class_index]
    return -math.log(max(epsilon, min(1.0 - epsilon, probability)))


def ranked_probability_score(
    probabilities: OutcomeProbabilities,
    outcome: MatchOutcome,
) -> float:
    """RPS for the explicit home-win, draw, away-win ordering, scaled to [0, 1]."""

    predicted = probabilities.as_tuple()
    observed = tuple(1.0 if index == outcome.class_index else 0.0 for index in range(3))
    cumulative_prediction = 0.0
    cumulative_observation = 0.0
    total = 0.0
    for index in range(2):
        cumulative_prediction += predicted[index]
        cumulative_observation += observed[index]
        total += (cumulative_prediction - cumulative_observation) ** 2
    return total / 2.0


@dataclass(frozen=True, slots=True)
class ExpectedGoalsError:
    home_absolute_error: float
    away_absolute_error: float
    mean_absolute_error: float
    root_mean_squared_error: float


def expected_goals_error(
    predicted_home_xg: float,
    predicted_away_xg: float,
    observed_home_xg: float,
    observed_away_xg: float,
) -> ExpectedGoalsError:
    values = (predicted_home_xg, predicted_away_xg, observed_home_xg, observed_away_xg)
    if any(not math.isfinite(value) or value < 0.0 for value in values):
        raise ValueError("expected-goals values must be finite and non-negative")
    home_error = abs(predicted_home_xg - observed_home_xg)
    away_error = abs(predicted_away_xg - observed_away_xg)
    return ExpectedGoalsError(
        home_absolute_error=home_error,
        away_absolute_error=away_error,
        mean_absolute_error=(home_error + away_error) / 2.0,
        root_mean_squared_error=math.sqrt((home_error**2 + away_error**2) / 2.0),
    )


@dataclass(frozen=True, slots=True)
class EvaluationScores:
    brier: float
    log_loss: float
    ranked_probability: float


def evaluate_outcome(
    probabilities: OutcomeProbabilities,
    outcome: MatchOutcome,
) -> EvaluationScores:
    return EvaluationScores(
        brier=multiclass_brier_score(probabilities, outcome),
        log_loss=logarithmic_loss(probabilities, outcome),
        ranked_probability=ranked_probability_score(probabilities, outcome),
    )


@dataclass(frozen=True, slots=True)
class CalibrationObservation:
    predicted_probability: float
    occurred: bool

    def __post_init__(self) -> None:
        if (
            not math.isfinite(self.predicted_probability)
            or not 0.0 <= self.predicted_probability <= 1.0
        ):
            raise ValueError("predicted probability must be in [0, 1]")


@dataclass(frozen=True, slots=True)
class CalibrationBucket:
    lower_bound: float
    upper_bound: float
    count: int
    mean_predicted: float | None
    observed_frequency: float | None
    absolute_gap: float | None


def calibration_buckets(
    observations: tuple[CalibrationObservation, ...],
    *,
    bins: int = 10,
) -> tuple[CalibrationBucket, ...]:
    if bins < 2 or bins > 100:
        raise ValueError("bins must be between two and 100")
    grouped: list[list[CalibrationObservation]] = [[] for _ in range(bins)]
    for observation in observations:
        index = min(int(observation.predicted_probability * bins), bins - 1)
        grouped[index].append(observation)

    result: list[CalibrationBucket] = []
    for index, bucket in enumerate(grouped):
        lower = index / bins
        upper = (index + 1) / bins
        if not bucket:
            result.append(
                CalibrationBucket(
                    lower_bound=lower,
                    upper_bound=upper,
                    count=0,
                    mean_predicted=None,
                    observed_frequency=None,
                    absolute_gap=None,
                )
            )
            continue
        mean_predicted = sum(item.predicted_probability for item in bucket) / len(bucket)
        observed_frequency = sum(item.occurred for item in bucket) / len(bucket)
        result.append(
            CalibrationBucket(
                lower_bound=lower,
                upper_bound=upper,
                count=len(bucket),
                mean_predicted=mean_predicted,
                observed_frequency=observed_frequency,
                absolute_gap=abs(mean_predicted - observed_frequency),
            )
        )
    return tuple(result)


def expected_calibration_error(buckets: tuple[CalibrationBucket, ...]) -> float:
    total = sum(bucket.count for bucket in buckets)
    if total == 0:
        raise ValueError("at least one calibration observation is required")
    return sum(bucket.count * (bucket.absolute_gap or 0.0) for bucket in buckets) / total


@dataclass(frozen=True, slots=True)
class MulticlassObservation:
    probabilities: OutcomeProbabilities
    outcome: MatchOutcome


def one_vs_rest_calibration(
    observations: tuple[MulticlassObservation, ...],
    *,
    bins: int = 10,
) -> dict[MatchOutcome, tuple[CalibrationBucket, ...]]:
    return {
        outcome: calibration_buckets(
            tuple(
                CalibrationObservation(
                    predicted_probability=observation.probabilities.as_tuple()[outcome.class_index],
                    occurred=observation.outcome is outcome,
                )
                for observation in observations
            ),
            bins=bins,
        )
        for outcome in MatchOutcome
    }
