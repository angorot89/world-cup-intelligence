"""Vectorized NumPy Monte Carlo for high-precision match simulation."""

from __future__ import annotations

import hashlib
import math

import numpy as np

from app.engines.prediction.monte_carlo import (
    MonteCarloResult,
    ProbabilityEstimate,
    wilson_interval,
)
from app.engines.prediction.poisson import ScoreMatrix

ENGINE_VERSION = "bulk-score-matrix-numpy-v1"


def _estimate(successes: int, trials: int, confidence_level: float) -> ProbabilityEstimate:
    lower, upper = wilson_interval(successes, trials, confidence_level)
    return ProbabilityEstimate(
        successes=successes,
        trials=trials,
        probability=successes / trials,
        confidence_lower=lower,
        confidence_upper=upper,
    )


def _substream_seed(root_seed: int, name: str) -> int:
    digest = hashlib.sha256(f"{ENGINE_VERSION}:{root_seed}:{name}".encode()).digest()
    return int.from_bytes(digest[:16], byteorder="big", signed=False)


def simulate_score_matrix_numpy(
    score_matrix: ScoreMatrix,
    *,
    simulations: int,
    seed: int,
    knockout_home_probability_if_draw: float | None = None,
    confidence_level: float = 0.95,
) -> MonteCarloResult:
    """Draw score-counts in one multinomial operation with isolated RNG streams."""

    if simulations <= 0:
        raise ValueError("simulations must be positive")
    if simulations > 1_000_000_000:
        raise ValueError("simulations exceeds the vectorized safety limit")
    if seed < 0:
        raise ValueError("seed must be non-negative")
    if not math.isfinite(confidence_level) or not 0.0 < confidence_level < 1.0:
        raise ValueError("confidence_level must be in (0, 1)")
    if knockout_home_probability_if_draw is not None and (
        not math.isfinite(knockout_home_probability_if_draw)
        or not 0.0 <= knockout_home_probability_if_draw <= 1.0
    ):
        raise ValueError("knockout draw-resolution probability must be in [0, 1]")

    dimension = len(score_matrix.probabilities)
    weights = np.asarray(score_matrix.probabilities, dtype=np.float64).reshape(-1)
    weights = weights / weights.sum(dtype=np.float64)
    score_rng = np.random.Generator(np.random.PCG64DXSM(seed))
    counts = score_rng.multinomial(simulations, weights)
    indexes = np.arange(counts.size, dtype=np.int64)
    home_goals = indexes // dimension
    away_goals = indexes % dimension

    home_wins = int(counts[home_goals > away_goals].sum(dtype=np.int64))
    draws = int(counts[home_goals == away_goals].sum(dtype=np.int64))
    away_wins = simulations - home_wins - draws
    total_home_goals = int(np.dot(home_goals, counts))
    total_away_goals = int(np.dot(away_goals, counts))
    nonzero = np.flatnonzero(counts)
    score_counts = tuple(
        (int(home_goals[index]), int(away_goals[index]), int(counts[index]))
        for index in nonzero
    )

    home_qualifies: ProbabilityEstimate | None = None
    away_qualifies: ProbabilityEstimate | None = None
    if knockout_home_probability_if_draw is not None:
        qualification_rng = np.random.Generator(
            np.random.PCG64DXSM(_substream_seed(seed, "knockout"))
        )
        home_from_draws = int(
            qualification_rng.binomial(draws, knockout_home_probability_if_draw)
        )
        home_qualification_count = home_wins + home_from_draws
        home_qualifies = _estimate(home_qualification_count, simulations, confidence_level)
        away_qualifies = _estimate(
            simulations - home_qualification_count,
            simulations,
            confidence_level,
        )

    return MonteCarloResult(
        engine_version=ENGINE_VERSION,
        seed=seed,
        simulations=simulations,
        confidence_level=confidence_level,
        home_win=_estimate(home_wins, simulations, confidence_level),
        draw=_estimate(draws, simulations, confidence_level),
        away_win=_estimate(away_wins, simulations, confidence_level),
        home_qualifies=home_qualifies,
        away_qualifies=away_qualifies,
        sampled_home_goals=total_home_goals / simulations,
        sampled_away_goals=total_away_goals / simulations,
        score_counts=score_counts,
    )
