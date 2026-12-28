"""Poisson score models and internally consistent match probabilities.

The normalized score matrix is the single source for every probability exposed by
this module.  ``captured_mass`` records the unnormalised probability retained by
the configured goal cap so callers can make the truncation trade-off explicit.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


def _finite_non_negative(value: float, name: str) -> None:
    if not math.isfinite(value) or value < 0.0:
        raise ValueError(f"{name} must be finite and non-negative")


@dataclass(frozen=True, slots=True)
class OutcomeProbabilities:
    """Ordered full-time probabilities (home win, draw, away win)."""

    home_win: float
    draw: float
    away_win: float

    def __post_init__(self) -> None:
        values = (self.home_win, self.draw, self.away_win)
        if any(not math.isfinite(value) or value < 0.0 for value in values):
            raise ValueError("outcome probabilities must be finite and non-negative")
        if not math.isclose(sum(values), 1.0, rel_tol=0.0, abs_tol=1e-10):
            raise ValueError("outcome probabilities must sum to one")

    def as_tuple(self) -> tuple[float, float, float]:
        return (self.home_win, self.draw, self.away_win)

    def rounded_percentages(self, decimals: int = 1) -> tuple[float, float, float]:
        """Round with largest remainders while retaining an exact 100% total."""

        if decimals < 0 or decimals > 6:
            raise ValueError("decimals must be between zero and six")
        scale = 10**decimals
        target_units = 100 * scale
        exact = tuple(value * target_units for value in self.as_tuple())
        units = [math.floor(value) for value in exact]
        missing = target_units - sum(units)
        order = sorted(
            range(3), key=lambda index: (exact[index] - units[index], -index), reverse=True
        )
        for index in order[:missing]:
            units[index] += 1
        return (units[0] / scale, units[1] / scale, units[2] / scale)


@dataclass(frozen=True, slots=True)
class TotalsProbabilities:
    line: float
    over: float
    push: float
    under: float

    def __post_init__(self) -> None:
        if not math.isclose(self.over + self.push + self.under, 1.0, abs_tol=1e-10):
            raise ValueError("totals probabilities must sum to one")


@dataclass(frozen=True, slots=True)
class MatchProbabilitySummary:
    outcomes: OutcomeProbabilities
    home_expected_goals: float
    away_expected_goals: float
    both_teams_to_score: float
    home_clean_sheet: float
    away_clean_sheet: float


@dataclass(frozen=True, slots=True)
class ScoreMatrix:
    """A normalized square score distribution indexed ``[home][away]``."""

    probabilities: tuple[tuple[float, ...], ...]
    home_rate: float
    away_rate: float
    captured_mass: float
    model: str
    rho: float | None = None

    def __post_init__(self) -> None:
        if not self.probabilities:
            raise ValueError("score matrix cannot be empty")
        width = len(self.probabilities)
        if any(len(row) != width for row in self.probabilities):
            raise ValueError("score matrix must be square")
        values = tuple(value for row in self.probabilities for value in row)
        if any(not math.isfinite(value) or value < 0.0 for value in values):
            raise ValueError("score probabilities must be finite and non-negative")
        if not math.isclose(sum(values), 1.0, rel_tol=0.0, abs_tol=1e-10):
            raise ValueError("score matrix must be normalized")
        _finite_non_negative(self.home_rate, "home_rate")
        _finite_non_negative(self.away_rate, "away_rate")
        if not 0.0 < self.captured_mass <= 1.0 + 1e-12:
            raise ValueError("captured_mass must be in (0, 1]")

    @property
    def max_goals(self) -> int:
        return len(self.probabilities) - 1

    @property
    def truncation_mass(self) -> float:
        return max(0.0, 1.0 - self.captured_mass)

    def exact_score(self, home_goals: int, away_goals: int) -> float:
        if home_goals < 0 or away_goals < 0:
            raise ValueError("goals cannot be negative")
        if home_goals > self.max_goals or away_goals > self.max_goals:
            return 0.0
        return self.probabilities[home_goals][away_goals]

    def outcomes(self) -> OutcomeProbabilities:
        home_win = 0.0
        draw = 0.0
        away_win = 0.0
        for home_goals, row in enumerate(self.probabilities):
            for away_goals, probability in enumerate(row):
                if home_goals > away_goals:
                    home_win += probability
                elif home_goals == away_goals:
                    draw += probability
                else:
                    away_win += probability
        # Assign floating-point residue deterministically to the draw.
        draw += 1.0 - (home_win + draw + away_win)
        return OutcomeProbabilities(home_win=home_win, draw=draw, away_win=away_win)

    def expected_goals(self) -> tuple[float, float]:
        home = 0.0
        away = 0.0
        for home_goals, row in enumerate(self.probabilities):
            for away_goals, probability in enumerate(row):
                home += home_goals * probability
                away += away_goals * probability
        return (home, away)

    def both_teams_to_score(self) -> float:
        return sum(
            probability
            for home_goals, row in enumerate(self.probabilities)
            for away_goals, probability in enumerate(row)
            if home_goals > 0 and away_goals > 0
        )

    def clean_sheets(self) -> tuple[float, float]:
        home_clean_sheet = sum(row[0] for row in self.probabilities)
        away_clean_sheet = sum(self.probabilities[0])
        return (home_clean_sheet, away_clean_sheet)

    def totals(self, line: float) -> TotalsProbabilities:
        if not math.isfinite(line) or line < 0.0:
            raise ValueError("totals line must be finite and non-negative")
        over = 0.0
        push = 0.0
        under = 0.0
        for home_goals, row in enumerate(self.probabilities):
            for away_goals, probability in enumerate(row):
                total = home_goals + away_goals
                if total > line:
                    over += probability
                elif total < line:
                    under += probability
                else:
                    push += probability
        under += 1.0 - (over + push + under)
        return TotalsProbabilities(line=line, over=over, push=push, under=under)

    def summary(self) -> MatchProbabilitySummary:
        home_xg, away_xg = self.expected_goals()
        home_clean_sheet, away_clean_sheet = self.clean_sheets()
        return MatchProbabilitySummary(
            outcomes=self.outcomes(),
            home_expected_goals=home_xg,
            away_expected_goals=away_xg,
            both_teams_to_score=self.both_teams_to_score(),
            home_clean_sheet=home_clean_sheet,
            away_clean_sheet=away_clean_sheet,
        )


def poisson_probabilities(rate: float, max_goals: int) -> tuple[float, ...]:
    """Return probabilities from zero through ``max_goals`` without SciPy."""

    _finite_non_negative(rate, "rate")
    if max_goals < 1 or max_goals > 100:
        raise ValueError("max_goals must be between one and 100")
    probabilities = [math.exp(-rate)]
    for goals in range(1, max_goals + 1):
        probabilities.append(probabilities[-1] * rate / goals)
    return tuple(probabilities)


def dixon_coles_tau(
    home_goals: int, away_goals: int, home_rate: float, away_rate: float, rho: float
) -> float:
    """Dixon-Coles dependence adjustment for the four low-score cells."""

    if home_goals == 0 and away_goals == 0:
        return 1.0 - (home_rate * away_rate * rho)
    if home_goals == 0 and away_goals == 1:
        return 1.0 + (home_rate * rho)
    if home_goals == 1 and away_goals == 0:
        return 1.0 + (away_rate * rho)
    if home_goals == 1 and away_goals == 1:
        return 1.0 - rho
    return 1.0


def build_score_matrix(
    home_rate: float,
    away_rate: float,
    *,
    max_goals: int = 12,
    rho: float | None = None,
) -> ScoreMatrix:
    """Build an independent-Poisson or Dixon-Coles corrected distribution."""

    _finite_non_negative(home_rate, "home_rate")
    _finite_non_negative(away_rate, "away_rate")
    if rho is not None and (not math.isfinite(rho) or not -1.0 < rho < 1.0):
        raise ValueError("rho must be finite and strictly between -1 and 1")
    home_probabilities = poisson_probabilities(home_rate, max_goals)
    away_probabilities = poisson_probabilities(away_rate, max_goals)
    raw_rows: list[list[float]] = []
    for home_goals, home_probability in enumerate(home_probabilities):
        row: list[float] = []
        for away_goals, away_probability in enumerate(away_probabilities):
            correction = (
                1.0
                if rho is None
                else dixon_coles_tau(home_goals, away_goals, home_rate, away_rate, rho)
            )
            if correction < 0.0:
                raise ValueError("rho produces a negative Dixon-Coles cell probability")
            row.append(home_probability * away_probability * correction)
        raw_rows.append(row)

    captured_mass = sum(sum(row) for row in raw_rows)
    if captured_mass <= 0.0 or not math.isfinite(captured_mass):
        raise ValueError("score distribution has no finite probability mass")
    normalized = tuple(
        tuple(probability / captured_mass for probability in row) for row in raw_rows
    )
    return ScoreMatrix(
        probabilities=normalized,
        home_rate=home_rate,
        away_rate=away_rate,
        captured_mass=min(captured_mass, 1.0),
        model="dixon-coles" if rho is not None else "independent-poisson",
        rho=rho,
    )


@dataclass(frozen=True, slots=True)
class IndependentPoissonModel:
    max_goals: int = 12

    def predict(self, home_expected_goals: float, away_expected_goals: float) -> ScoreMatrix:
        return build_score_matrix(
            home_expected_goals,
            away_expected_goals,
            max_goals=self.max_goals,
        )


@dataclass(frozen=True, slots=True)
class DixonColesModel:
    rho: float = -0.08
    max_goals: int = 12

    def predict(self, home_expected_goals: float, away_expected_goals: float) -> ScoreMatrix:
        return build_score_matrix(
            home_expected_goals,
            away_expected_goals,
            max_goals=self.max_goals,
            rho=self.rho,
        )
