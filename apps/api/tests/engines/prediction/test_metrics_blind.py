from __future__ import annotations

import math
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.engines.backtesting.blind import (
    ActualMatchOutcome,
    lock_blind_prediction,
    reveal_and_evaluate,
)
from app.engines.backtesting.cutoff import (
    FeatureRecord,
    InputEvidence,
    KnowledgeMode,
    materialize_cutoff_features,
)
from app.engines.backtesting.leakage import LeakageValidator
from app.engines.backtesting.metrics import (
    CalibrationObservation,
    MatchOutcome,
    MulticlassObservation,
    calibration_buckets,
    expected_calibration_error,
    expected_goals_error,
    logarithmic_loss,
    multiclass_brier_score,
    one_vs_rest_calibration,
    outcome_from_score,
    ranked_probability_score,
)
from app.engines.prediction.poisson import OutcomeProbabilities

CUTOFF = datetime(2018, 6, 14, 12, tzinfo=UTC)
PROBABILITIES = OutcomeProbabilities(home_win=0.5, draw=0.3, away_win=0.2)


def valid_validation():  # type: ignore[no-untyped-def]
    evidence = InputEvidence(
        evidence_id="ranking-1",
        source_event_at=CUTOFF - timedelta(days=2),
        published_at=CUTOFF - timedelta(days=1),
        first_observed_at=CUTOFF - timedelta(hours=20),
        ingested_at=CUTOFF - timedelta(hours=19),
        publication_time_reliable=True,
        publication_evidence_id="raw-1",
    )
    record = FeatureRecord(
        record_id="feature-1",
        entity_id="team-1",
        feature_name="ranking",
        feature_version="1",
        value=4,
        evidence=evidence,
        valid_from=CUTOFF - timedelta(days=10),
    )
    snapshot = materialize_cutoff_features(
        (record,), cutoff=CUTOFF, knowledge_mode=KnowledgeMode.AS_KNOWN
    )
    return snapshot, LeakageValidator().validate(snapshot)


def test_known_proper_scoring_rule_values() -> None:
    assert multiclass_brier_score(PROBABILITIES, MatchOutcome.HOME_WIN) == pytest.approx(0.38)
    assert logarithmic_loss(PROBABILITIES, MatchOutcome.HOME_WIN) == pytest.approx(-math.log(0.5))
    assert ranked_probability_score(PROBABILITIES, MatchOutcome.HOME_WIN) == pytest.approx(0.145)


def test_perfect_forecast_scores_zero_and_log_loss_is_bounded() -> None:
    perfect = OutcomeProbabilities(home_win=1.0, draw=0.0, away_win=0.0)
    assert multiclass_brier_score(perfect, MatchOutcome.HOME_WIN) == 0.0
    assert ranked_probability_score(perfect, MatchOutcome.HOME_WIN) == 0.0
    assert logarithmic_loss(perfect, MatchOutcome.HOME_WIN) > 0.0
    assert math.isfinite(logarithmic_loss(perfect, MatchOutcome.AWAY_WIN))


@pytest.mark.parametrize(
    ("home_goals", "away_goals", "expected"),
    [(2, 1, MatchOutcome.HOME_WIN), (1, 1, MatchOutcome.DRAW), (0, 3, MatchOutcome.AWAY_WIN)],
)
def test_outcome_mapping(home_goals: int, away_goals: int, expected: MatchOutcome) -> None:
    assert outcome_from_score(home_goals, away_goals) is expected


def test_expected_goals_error_reports_mae_and_rmse() -> None:
    error = expected_goals_error(1.5, 0.8, 2.0, 0.6)
    assert error.home_absolute_error == 0.5
    assert error.away_absolute_error == pytest.approx(0.2)
    assert error.mean_absolute_error == pytest.approx(0.35)
    assert error.root_mean_squared_error == pytest.approx(math.sqrt((0.25 + 0.04) / 2))


def test_calibration_buckets_and_weighted_ece() -> None:
    buckets = calibration_buckets(
        (
            CalibrationObservation(0.1, False),
            CalibrationObservation(0.4, True),
            CalibrationObservation(0.8, True),
            CalibrationObservation(1.0, True),
        ),
        bins=2,
    )
    assert buckets[0].count == 2
    assert buckets[0].mean_predicted == pytest.approx(0.25)
    assert buckets[0].observed_frequency == 0.5
    assert buckets[1].count == 2
    assert expected_calibration_error(buckets) == pytest.approx((0.25 * 2 + 0.1 * 2) / 4)


def test_one_vs_rest_calibration_keeps_classes_separate() -> None:
    calibration = one_vs_rest_calibration(
        (
            MulticlassObservation(PROBABILITIES, MatchOutcome.HOME_WIN),
            MulticlassObservation(
                OutcomeProbabilities(home_win=0.2, draw=0.6, away_win=0.2),
                MatchOutcome.DRAW,
            ),
        ),
        bins=5,
    )
    assert set(calibration) == set(MatchOutcome)
    assert sum(bucket.count for bucket in calibration[MatchOutcome.HOME_WIN]) == 2


def test_prediction_lock_is_result_free_and_reveal_is_explicit() -> None:
    snapshot, validation = valid_validation()
    locked = lock_blind_prediction(
        prediction_id="prediction-1",
        match_id="match-1",
        feature_snapshot_fingerprint=snapshot.fingerprint,
        cutoff=CUTOFF,
        knowledge_mode=KnowledgeMode.AS_KNOWN,
        locked_at=CUTOFF + timedelta(minutes=1),
        probabilities=PROBABILITIES,
        home_expected_goals=1.4,
        away_expected_goals=0.9,
        model_version="baseline-1",
        leakage_validation=validation,
    )
    assert not hasattr(locked, "home_goals")
    actual = ActualMatchOutcome(
        match_id="match-1",
        home_goals=2,
        away_goals=1,
        result_available_at=CUTOFF + timedelta(hours=3),
        home_observed_xg=1.8,
        away_observed_xg=0.7,
    )
    revealed = reveal_and_evaluate(locked, actual, revealed_at=CUTOFF + timedelta(hours=3))

    assert revealed.outcome is MatchOutcome.HOME_WIN
    assert revealed.scores.brier == pytest.approx(0.38)
    assert revealed.expected_goals is not None
    assert revealed.expected_goals.mean_absolute_error == pytest.approx(0.3)


def test_lock_requires_matching_passed_leakage_validation() -> None:
    snapshot, validation = valid_validation()
    failed = replace(validation, passed=False, pass_hash=None)
    arguments = {
        "prediction_id": "prediction-1",
        "match_id": "match-1",
        "feature_snapshot_fingerprint": snapshot.fingerprint,
        "cutoff": CUTOFF,
        "knowledge_mode": KnowledgeMode.AS_KNOWN,
        "locked_at": CUTOFF + timedelta(minutes=1),
        "probabilities": PROBABILITIES,
        "home_expected_goals": 1.4,
        "away_expected_goals": 0.9,
        "model_version": "baseline-1",
    }
    with pytest.raises(ValueError, match="leakage validation"):
        lock_blind_prediction(**arguments, leakage_validation=failed)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="different feature snapshot"):
        lock_blind_prediction(
            **{**arguments, "feature_snapshot_fingerprint": "wrong"},
            leakage_validation=validation,
        )  # type: ignore[arg-type]


def test_reveal_cannot_precede_result_availability_or_use_another_match() -> None:
    snapshot, validation = valid_validation()
    locked = lock_blind_prediction(
        prediction_id="prediction-1",
        match_id="match-1",
        feature_snapshot_fingerprint=snapshot.fingerprint,
        cutoff=CUTOFF,
        knowledge_mode=KnowledgeMode.AS_KNOWN,
        locked_at=CUTOFF + timedelta(minutes=1),
        probabilities=PROBABILITIES,
        home_expected_goals=1.4,
        away_expected_goals=0.9,
        model_version="baseline-1",
        leakage_validation=validation,
    )
    actual = ActualMatchOutcome(
        match_id="match-1",
        home_goals=1,
        away_goals=0,
        result_available_at=CUTOFF + timedelta(hours=3),
    )
    with pytest.raises(ValueError, match="result is available"):
        reveal_and_evaluate(locked, actual, revealed_at=CUTOFF + timedelta(hours=2))
    with pytest.raises(ValueError, match="different match"):
        reveal_and_evaluate(
            locked,
            replace(actual, match_id="other"),
            revealed_at=CUTOFF + timedelta(hours=3),
        )
