import math

from app.engines.prediction.monte_carlo_numpy import simulate_score_matrix_numpy
from app.engines.prediction.poisson import build_score_matrix


def test_numpy_monte_carlo_is_reproducible_and_normalized() -> None:
    matrix = build_score_matrix(1.55, 1.1, rho=-0.06)

    first = simulate_score_matrix_numpy(
        matrix,
        simulations=100_000,
        seed=846291,
        knockout_home_probability_if_draw=0.57,
    )
    second = simulate_score_matrix_numpy(
        matrix,
        simulations=100_000,
        seed=846291,
        knockout_home_probability_if_draw=0.57,
    )

    assert first == second
    assert first.engine_version == "bulk-score-matrix-numpy-v1"
    assert first.home_qualifies is not None
    assert first.away_qualifies is not None
    assert sum(count for _, _, count in first.score_counts) == 100_000
    assert math.isclose(
        first.home_win.probability + first.draw.probability + first.away_win.probability,
        1.0,
    )
    assert math.isclose(
        first.home_qualifies.probability + first.away_qualifies.probability,
        1.0,
    )


def test_numpy_monte_carlo_changes_with_seed() -> None:
    matrix = build_score_matrix(1.3, 1.2)

    first = simulate_score_matrix_numpy(matrix, simulations=10_000, seed=1)
    second = simulate_score_matrix_numpy(matrix, simulations=10_000, seed=2)

    assert first.score_counts != second.score_counts
