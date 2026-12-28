"""Deterministic bulk Monte Carlo sampling from an authoritative score matrix."""

from __future__ import annotations

import hashlib
import math
import random
from collections import Counter
from dataclasses import dataclass
from statistics import NormalDist

from .poisson import ScoreMatrix

ENGINE_VERSION = "bulk-score-matrix-v1"


@dataclass(frozen=True, slots=True)
class ProbabilityEstimate:
    successes: int
    trials: int
    probability: float
    confidence_lower: float
    confidence_upper: float


@dataclass(frozen=True, slots=True)
class MonteCarloResult:
    engine_version: str
    seed: int
    simulations: int
    confidence_level: float
    home_win: ProbabilityEstimate
    draw: ProbabilityEstimate
    away_win: ProbabilityEstimate
    home_qualifies: ProbabilityEstimate | None
    away_qualifies: ProbabilityEstimate | None
    sampled_home_goals: float
    sampled_away_goals: float
    score_counts: tuple[tuple[int, int, int], ...]


def wilson_interval(
    successes: int, trials: int, confidence_level: float = 0.95
) -> tuple[float, float]:
    """Wilson score interval with a standard-normal critical value."""

    if trials <= 0:
        raise ValueError("trials must be positive")
    if successes < 0 or successes > trials:
        raise ValueError("successes must be between zero and trials")
    if not math.isfinite(confidence_level) or not 0.0 < confidence_level < 1.0:
        raise ValueError("confidence_level must be in (0, 1)")
    z = NormalDist().inv_cdf(0.5 + confidence_level / 2.0)
    proportion = successes / trials
    denominator = 1.0 + z * z / trials
    centre = (proportion + z * z / (2.0 * trials)) / denominator
    half_width = (
        z
        * math.sqrt(proportion * (1.0 - proportion) / trials + z * z / (4.0 * trials**2))
        / denominator
    )
    return (max(0.0, centre - half_width), min(1.0, centre + half_width))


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


def simulate_score_matrix(
    score_matrix: ScoreMatrix,
    *,
    simulations: int,
    seed: int,
    knockout_home_probability_if_draw: float | None = None,
    confidence_level: float = 0.95,
    batch_size: int = 100_000,
) -> MonteCarloResult:
    """Sample scorelines in bulk with isolated deterministic random substreams.

    ``random.Random.choices`` performs a bulk categorical draw, avoiding a Python
    loop per score cell.  Batches bound memory without changing the random stream.
    A separate derived stream resolves knockout draws, so batch-size changes do not
    affect either set of results.
    """

    if simulations <= 0:
        raise ValueError("simulations must be positive")
    if simulations > 100_000_000:
        raise ValueError("simulations exceeds the safety limit")
    if seed < 0:
        raise ValueError("seed must be non-negative")
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")
    if knockout_home_probability_if_draw is not None and (
        not math.isfinite(knockout_home_probability_if_draw)
        or not 0.0 <= knockout_home_probability_if_draw <= 1.0
    ):
        raise ValueError("knockout draw-resolution probability must be in [0, 1]")

    dimension = len(score_matrix.probabilities)
    weights = tuple(value for row in score_matrix.probabilities for value in row)
    population = range(len(weights))
    score_rng = random.Random(seed)
    counts: Counter[int] = Counter()
    remaining = simulations
    while remaining:
        current_batch = min(batch_size, remaining)
        counts.update(score_rng.choices(population, weights=weights, k=current_batch))
        remaining -= current_batch

    home_wins = 0
    draws = 0
    away_wins = 0
    total_home_goals = 0
    total_away_goals = 0
    score_counts: list[tuple[int, int, int]] = []
    for score_index in sorted(counts):
        home_goals, away_goals = divmod(score_index, dimension)
        count = counts[score_index]
        score_counts.append((home_goals, away_goals, count))
        total_home_goals += home_goals * count
        total_away_goals += away_goals * count
        if home_goals > away_goals:
            home_wins += count
        elif home_goals == away_goals:
            draws += count
        else:
            away_wins += count

    home_qualifies: ProbabilityEstimate | None = None
    away_qualifies: ProbabilityEstimate | None = None
    if knockout_home_probability_if_draw is not None:
        qualification_rng = random.Random(_substream_seed(seed, "knockout"))
        home_from_draws = sum(
            value < knockout_home_probability_if_draw
            for value in (qualification_rng.random() for _ in range(draws))
        )
        home_qualification_count = home_wins + home_from_draws
        home_qualifies = _estimate(home_qualification_count, simulations, confidence_level)
        away_qualifies = _estimate(
            simulations - home_qualification_count, simulations, confidence_level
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
        score_counts=tuple(score_counts),
    )
