from __future__ import annotations

import pytest

from app.engines.prediction.ensemble import (
    CompletenessInput,
    ComponentOutput,
    ConfidenceLevel,
    assess_confidence,
    blend_components,
)
from app.engines.prediction.monte_carlo import simulate_score_matrix, wilson_interval
from app.engines.prediction.poisson import build_score_matrix


def test_weighted_ensemble_blends_every_score_cell() -> None:
    first = build_score_matrix(1.8, 0.7, max_goals=10)
    second = build_score_matrix(1.1, 1.2, max_goals=10, rho=-0.05)
    components = (
        ComponentOutput("poisson", "1", first, 3.0),
        ComponentOutput("dixon-coles", "2", second, 1.0),
    )
    prediction = blend_components(
        components,
        CompletenessInput(required_available=4, required_total=4),
        normalized_rating_uncertainty=0.2,
        calibration_support=0.9,
    )

    assert prediction.score_matrix.exact_score(2, 0) == pytest.approx(
        0.75 * first.exact_score(2, 0) + 0.25 * second.exact_score(2, 0)
    )
    assert sum(prediction.outcomes.as_tuple()) == pytest.approx(1.0)
    assert 0.0 <= prediction.component_disagreement <= 1.0


def test_identical_components_have_zero_disagreement() -> None:
    matrix = build_score_matrix(1.3, 0.9)
    result = blend_components(
        (
            ComponentOutput("a", "1", matrix, 1.0),
            ComponentOutput("b", "1", matrix, 2.0),
        ),
        CompletenessInput(required_available=2, required_total=2),
        normalized_rating_uncertainty=0.0,
        calibration_support=1.0,
    )
    assert result.component_disagreement == pytest.approx(0.0, abs=1e-16)
    assert result.confidence.level is ConfidenceLevel.HIGH


def test_low_confidence_explains_data_and_model_limits() -> None:
    completeness = CompletenessInput(
        required_available=1,
        required_total=4,
        stale_inputs=2,
        conflicting_inputs=1,
        missing_fields=("lineup", "ranking"),
    )
    confidence = assess_confidence(
        completeness,
        component_disagreement=0.4,
        normalized_rating_uncertainty=0.8,
        calibration_support=0.1,
    )

    assert confidence.level is ConfidenceLevel.LOW
    assert any("missing" in reason for reason in confidence.reasons)
    assert any("disagree" in reason for reason in confidence.reasons)
    assert any("calibration" in reason for reason in confidence.reasons)


def test_ensemble_rejects_incompatible_caps_and_duplicate_components() -> None:
    completeness = CompletenessInput(required_available=1, required_total=1)
    small = build_score_matrix(1.0, 1.0, max_goals=4)
    large = build_score_matrix(1.0, 1.0, max_goals=5)
    with pytest.raises(ValueError, match="goal cap"):
        blend_components(
            (ComponentOutput("a", "1", small, 1.0), ComponentOutput("b", "1", large, 1.0)),
            completeness,
            normalized_rating_uncertainty=0.2,
            calibration_support=0.8,
        )
    with pytest.raises(ValueError, match="unique"):
        blend_components(
            (ComponentOutput("a", "1", small, 1.0), ComponentOutput("a", "1", small, 1.0)),
            completeness,
            normalized_rating_uncertainty=0.2,
            calibration_support=0.8,
        )


def test_bulk_monte_carlo_is_reproducible_and_batch_invariant() -> None:
    matrix = build_score_matrix(1.55, 0.85)
    first = simulate_score_matrix(matrix, simulations=20_000, seed=8128, batch_size=20_000)
    second = simulate_score_matrix(matrix, simulations=20_000, seed=8128, batch_size=997)

    assert first == second
    assert sum(count for _, _, count in first.score_counts) == 20_000


def test_different_seed_produces_another_valid_sample() -> None:
    matrix = build_score_matrix(1.55, 0.85)
    first = simulate_score_matrix(matrix, simulations=5_000, seed=1)
    second = simulate_score_matrix(matrix, simulations=5_000, seed=2)

    assert first.score_counts != second.score_counts
    assert (
        sum(estimate.probability for estimate in (second.home_win, second.draw, second.away_win))
        == 1.0
    )


def test_monte_carlo_converges_to_authoritative_distribution() -> None:
    matrix = build_score_matrix(1.45, 0.95)
    expected = matrix.outcomes()
    result = simulate_score_matrix(matrix, simulations=80_000, seed=2026)

    assert result.home_win.probability == pytest.approx(expected.home_win, abs=0.008)
    assert result.draw.probability == pytest.approx(expected.draw, abs=0.008)
    assert result.away_win.probability == pytest.approx(expected.away_win, abs=0.008)
    assert result.sampled_home_goals == pytest.approx(matrix.expected_goals()[0], abs=0.015)
    assert result.sampled_away_goals == pytest.approx(matrix.expected_goals()[1], abs=0.015)


def test_knockout_draw_resolution_and_confidence_intervals() -> None:
    matrix = build_score_matrix(1.2, 1.2)
    result = simulate_score_matrix(
        matrix,
        simulations=30_000,
        seed=99,
        knockout_home_probability_if_draw=0.6,
    )
    assert result.home_qualifies is not None
    assert result.away_qualifies is not None
    assert result.home_qualifies.probability + result.away_qualifies.probability == 1.0
    assert result.home_qualifies.confidence_lower <= result.home_qualifies.probability
    assert result.home_qualifies.confidence_upper >= result.home_qualifies.probability


def test_certain_draw_knockout_resolution_obeys_edge_probability() -> None:
    matrix = build_score_matrix(0.0, 0.0)
    result = simulate_score_matrix(
        matrix,
        simulations=1_000,
        seed=7,
        knockout_home_probability_if_draw=1.0,
    )
    assert result.draw.probability == 1.0
    assert result.home_qualifies is not None
    assert result.away_qualifies is not None
    assert result.home_qualifies.probability == 1.0
    assert result.away_qualifies.probability == 0.0


def test_wilson_interval_known_case_and_validation() -> None:
    lower, upper = wilson_interval(50, 100)
    assert lower == pytest.approx(0.4038, abs=0.0001)
    assert upper == pytest.approx(0.5962, abs=0.0001)
    with pytest.raises(ValueError):
        wilson_interval(2, 1)
