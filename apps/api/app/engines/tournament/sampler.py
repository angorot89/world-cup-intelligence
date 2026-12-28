from __future__ import annotations

import math
import random
from collections.abc import Mapping
from dataclasses import dataclass

from app.engines.tournament.models import MatchResult, TournamentValidationError


@dataclass(frozen=True, slots=True)
class MatchupKey:
    team_a: str
    team_b: str


@dataclass(frozen=True, slots=True)
class GoalExpectation:
    regulation_xg_a: float
    regulation_xg_b: float
    extra_time_xg_a: float = 0.0
    extra_time_xg_b: float = 0.0

    def __post_init__(self) -> None:
        values = (
            self.regulation_xg_a,
            self.regulation_xg_b,
            self.extra_time_xg_a,
            self.extra_time_xg_b,
        )
        if any(not math.isfinite(value) or value < 0 for value in values):
            raise TournamentValidationError("goal expectations must be finite and nonnegative")


def _poisson(rng: random.Random, expected: float) -> int:
    if expected == 0:
        return 0
    threshold = math.exp(-expected)
    product = 1.0
    count = 0
    while product > threshold:
        count += 1
        product *= rng.random()
    return count - 1


class PoissonMatchSampler:
    """Samples only from caller-supplied statistical expectations."""

    def __init__(
        self,
        expectations: Mapping[MatchupKey, GoalExpectation],
        penalty_conversion: Mapping[str, float],
    ) -> None:
        self.expectations = expectations
        self.penalty_conversion = penalty_conversion
        if any(not 0 < value < 1 for value in penalty_conversion.values()):
            raise TournamentValidationError("penalty conversion probabilities must be in (0, 1)")

    def _expectation(self, team_a: str, team_b: str) -> GoalExpectation:
        direct = self.expectations.get(MatchupKey(team_a, team_b))
        if direct is not None:
            return direct
        reverse = self.expectations.get(MatchupKey(team_b, team_a))
        if reverse is None:
            raise TournamentValidationError(f"missing prediction for {team_a} versus {team_b}")
        return GoalExpectation(
            regulation_xg_a=reverse.regulation_xg_b,
            regulation_xg_b=reverse.regulation_xg_a,
            extra_time_xg_a=reverse.extra_time_xg_b,
            extra_time_xg_b=reverse.extra_time_xg_a,
        )

    def _shootout(self, team_a: str, team_b: str, rng: random.Random) -> tuple[int, int]:
        try:
            probability_a = self.penalty_conversion[team_a]
            probability_b = self.penalty_conversion[team_b]
        except KeyError as exc:
            raise TournamentValidationError(
                f"missing shootout probability for {exc.args[0]}"
            ) from exc
        a = sum(rng.random() < probability_a for _ in range(5))
        b = sum(rng.random() < probability_b for _ in range(5))
        while a == b:
            scored_a = rng.random() < probability_a
            scored_b = rng.random() < probability_b
            a += scored_a
            b += scored_b
        return a, b

    def sample(
        self,
        team_a: str,
        team_b: str,
        *,
        knockout: bool,
        random_seed: int,
    ) -> MatchResult:
        rng = random.Random(random_seed)
        expectation = self._expectation(team_a, team_b)
        goals_a = _poisson(rng, expectation.regulation_xg_a)
        goals_b = _poisson(rng, expectation.regulation_xg_b)
        if not knockout or goals_a != goals_b:
            return MatchResult(team_a, team_b, goals_a, goals_b)
        extra_a = _poisson(rng, expectation.extra_time_xg_a)
        extra_b = _poisson(rng, expectation.extra_time_xg_b)
        penalties_a: int | None = None
        penalties_b: int | None = None
        if goals_a + extra_a == goals_b + extra_b:
            penalties_a, penalties_b = self._shootout(team_a, team_b, rng)
        return MatchResult(
            team_a,
            team_b,
            goals_a,
            goals_b,
            extra_time_goals_a=extra_a,
            extra_time_goals_b=extra_b,
            penalties_a=penalties_a,
            penalties_b=penalties_b,
        )
