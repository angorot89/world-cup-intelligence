from __future__ import annotations

import math

import pytest

from app.engines.prediction.poisson import (
    DixonColesModel,
    IndependentPoissonModel,
    OutcomeProbabilities,
    build_score_matrix,
    dixon_coles_tau,
    poisson_probabilities,
)


def test_poisson_recurrence_matches_closed_form() -> None:
    probabilities = poisson_probabilities(1.7, 8)
    for goals, probability in enumerate(probabilities):
        expected = math.exp(-1.7) * 1.7**goals / math.factorial(goals)
        assert probability == pytest.approx(expected, abs=1e-15)


def test_independent_matrix_is_normalized_and_reports_tail() -> None:
    matrix = IndependentPoissonModel(max_goals=5).predict(1.4, 0.9)
    home_cdf = sum(poisson_probabilities(1.4, 5))
    away_cdf = sum(poisson_probabilities(0.9, 5))

    assert sum(map(sum, matrix.probabilities)) == pytest.approx(1.0, abs=1e-14)
    assert matrix.captured_mass == pytest.approx(home_cdf * away_cdf)
    assert matrix.truncation_mass == pytest.approx(1.0 - home_cdf * away_cdf)


def test_symmetric_rates_have_symmetric_outcomes() -> None:
    outcomes = build_score_matrix(1.25, 1.25, max_goals=14).outcomes()
    assert outcomes.home_win == pytest.approx(outcomes.away_win, abs=1e-14)
    assert outcomes.home_win + outcomes.draw + outcomes.away_win == pytest.approx(1.0)


@pytest.mark.parametrize("score", [(0, 0), (0, 1), (1, 0), (1, 1), (2, 1)])
def test_dixon_coles_applies_only_low_score_tau(score: tuple[int, int]) -> None:
    home_goals, away_goals = score
    home_rate = 1.35
    away_rate = 0.95
    rho = -0.09
    independent = build_score_matrix(home_rate, away_rate, max_goals=12)
    corrected = DixonColesModel(rho=rho, max_goals=12).predict(home_rate, away_rate)

    ratio = corrected.exact_score(home_goals, away_goals) / independent.exact_score(
        home_goals, away_goals
    )
    assert ratio == pytest.approx(
        dixon_coles_tau(home_goals, away_goals, home_rate, away_rate, rho),
        rel=1e-12,
    )


def test_dixon_coles_negative_rho_increases_low_draw_mass() -> None:
    independent = build_score_matrix(1.2, 1.0, max_goals=12)
    corrected = build_score_matrix(1.2, 1.0, max_goals=12, rho=-0.1)
    assert corrected.exact_score(0, 0) > independent.exact_score(0, 0)
    assert corrected.exact_score(1, 1) > independent.exact_score(1, 1)
    assert corrected.exact_score(0, 1) < independent.exact_score(0, 1)


def test_summary_markets_share_the_normalized_matrix() -> None:
    matrix = build_score_matrix(1.6, 0.7, max_goals=18)
    summary = matrix.summary()
    totals = matrix.totals(2.5)

    assert summary.home_expected_goals == pytest.approx(1.6, abs=1e-12)
    assert summary.away_expected_goals == pytest.approx(0.7, abs=1e-12)
    assert summary.both_teams_to_score == pytest.approx(
        (1.0 - math.exp(-1.6)) * (1.0 - math.exp(-0.7)), abs=1e-12
    )
    assert summary.home_clean_sheet == pytest.approx(math.exp(-0.7), abs=1e-12)
    assert summary.away_clean_sheet == pytest.approx(math.exp(-1.6), abs=1e-12)
    assert totals.over + totals.push + totals.under == pytest.approx(1.0)
    assert totals.push == 0.0


def test_integer_totals_line_reports_push() -> None:
    totals = build_score_matrix(1.1, 1.1).totals(2.0)
    assert totals.push > 0.0
    assert totals.over + totals.push + totals.under == pytest.approx(1.0)


def test_zero_rates_are_a_certain_nil_nil_draw() -> None:
    matrix = build_score_matrix(0.0, 0.0)
    assert matrix.exact_score(0, 0) == 1.0
    assert matrix.outcomes() == OutcomeProbabilities(home_win=0.0, draw=1.0, away_win=0.0)
    assert matrix.expected_goals() == (0.0, 0.0)


def test_rounded_percentages_total_exactly_one_hundred() -> None:
    probabilities = OutcomeProbabilities(home_win=1 / 3, draw=1 / 3, away_win=1 / 3)
    rounded = probabilities.rounded_percentages(decimals=1)
    assert rounded == (33.4, 33.3, 33.3)
    assert sum(rounded) == 100.0


@pytest.mark.parametrize(
    ("home_rate", "away_rate", "rho"),
    [(-0.1, 1.0, None), (1.0, math.inf, None), (3.0, 3.0, 0.5), (1.0, 1.0, 1.0)],
)
def test_invalid_score_model_inputs_fail(
    home_rate: float, away_rate: float, rho: float | None
) -> None:
    with pytest.raises(ValueError):
        build_score_matrix(home_rate, away_rate, rho=rho)
