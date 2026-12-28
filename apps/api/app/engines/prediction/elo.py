"""Chronological dynamic Elo ratings with uncertainty and as-of snapshots."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime


def _require_aware(value: datetime, name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class EloConfig:
    base_rating: float = 1500.0
    initial_uncertainty: float = 250.0
    minimum_uncertainty: float = 45.0
    maximum_uncertainty: float = 350.0
    uncertainty_volatility_per_sqrt_day: float = 2.0
    uncertainty_match_retention: float = 0.92
    k_factor: float = 30.0
    rating_scale: float = 400.0
    home_advantage: float = 60.0
    regression_half_life_days: float = 730.0
    confederation_offsets: Mapping[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        positive = (
            self.initial_uncertainty,
            self.minimum_uncertainty,
            self.maximum_uncertainty,
            self.k_factor,
            self.rating_scale,
            self.regression_half_life_days,
        )
        if any(not math.isfinite(value) or value <= 0.0 for value in positive):
            raise ValueError("Elo scale, K, half-life, and uncertainty values must be positive")
        if not self.minimum_uncertainty <= self.initial_uncertainty <= self.maximum_uncertainty:
            raise ValueError("initial uncertainty must lie within configured bounds")
        if not 0.0 < self.uncertainty_match_retention <= 1.0:
            raise ValueError("uncertainty_match_retention must be in (0, 1]")
        if self.uncertainty_volatility_per_sqrt_day < 0.0:
            raise ValueError("uncertainty volatility cannot be negative")
        if not math.isfinite(self.home_advantage):
            raise ValueError("home advantage must be finite")
        if any(not math.isfinite(value) for value in self.confederation_offsets.values()):
            raise ValueError("confederation offsets must be finite")


@dataclass(frozen=True, slots=True)
class EloMatch:
    match_id: str
    home_team_id: str
    away_team_id: str
    played_at: datetime
    result_available_at: datetime
    home_goals: int
    away_goals: int
    importance: float = 1.0
    neutral_venue: bool = False
    home_confederation: str | None = None
    away_confederation: str | None = None

    def __post_init__(self) -> None:
        if not self.match_id or not self.home_team_id or not self.away_team_id:
            raise ValueError("match and team identifiers cannot be empty")
        if self.home_team_id == self.away_team_id:
            raise ValueError("a team cannot play itself")
        played_at = _require_aware(self.played_at, "played_at")
        result_available_at = _require_aware(self.result_available_at, "result_available_at")
        if result_available_at < played_at:
            raise ValueError("result cannot be available before the match was played")
        if self.home_goals < 0 or self.away_goals < 0:
            raise ValueError("goals cannot be negative")
        if not math.isfinite(self.importance) or self.importance <= 0.0:
            raise ValueError("importance must be finite and positive")


@dataclass(frozen=True, slots=True)
class RatingSnapshot:
    team_id: str
    rating: float
    uncertainty: float
    as_of: datetime
    source_effective_at: datetime | None
    last_played_at: datetime | None
    matches_played: int
    source_match_id: str | None


@dataclass(frozen=True, slots=True)
class EloMatchUpdate:
    match_id: str
    effective_at: datetime
    expected_home_score: float
    actual_home_score: float
    rating_delta: float
    margin_multiplier: float
    home_before: RatingSnapshot
    away_before: RatingSnapshot
    home_after: RatingSnapshot
    away_after: RatingSnapshot


@dataclass(frozen=True, slots=True)
class _StoredRating:
    rating: float
    uncertainty: float
    effective_at: datetime
    last_played_at: datetime
    matches_played: int
    source_match_id: str


class DynamicElo:
    """In-memory domain engine; persistence can store the returned snapshots.

    Updates become visible at ``result_available_at``, never merely at kickoff.
    Querying a later cutoff applies deterministic inactivity regression and
    uncertainty growth without mutating history.
    """

    def __init__(self, config: EloConfig | None = None) -> None:
        self.config = config or EloConfig()
        self._history: dict[str, list[_StoredRating]] = {}
        self._match_ids: set[str] = set()

    def history(self, team_id: str) -> tuple[RatingSnapshot, ...]:
        return tuple(
            RatingSnapshot(
                team_id=team_id,
                rating=item.rating,
                uncertainty=item.uncertainty,
                as_of=item.effective_at,
                source_effective_at=item.effective_at,
                last_played_at=item.last_played_at,
                matches_played=item.matches_played,
                source_match_id=item.source_match_id,
            )
            for item in self._history.get(team_id, ())
        )

    def rating_at(self, team_id: str, as_of: datetime) -> RatingSnapshot:
        cutoff = _require_aware(as_of, "as_of")
        eligible = [item for item in self._history.get(team_id, ()) if item.effective_at <= cutoff]
        if not eligible:
            return RatingSnapshot(
                team_id=team_id,
                rating=self.config.base_rating,
                uncertainty=self.config.initial_uncertainty,
                as_of=cutoff,
                source_effective_at=None,
                last_played_at=None,
                matches_played=0,
                source_match_id=None,
            )
        stored = eligible[-1]
        elapsed_days = max(0.0, (cutoff - stored.last_played_at).total_seconds() / 86_400.0)
        regression = 0.5 ** (elapsed_days / self.config.regression_half_life_days)
        rating = self.config.base_rating + (stored.rating - self.config.base_rating) * regression
        uncertainty = min(
            self.config.maximum_uncertainty,
            math.sqrt(
                stored.uncertainty**2
                + self.config.uncertainty_volatility_per_sqrt_day**2 * elapsed_days
            ),
        )
        return RatingSnapshot(
            team_id=team_id,
            rating=rating,
            uncertainty=uncertainty,
            as_of=cutoff,
            source_effective_at=stored.effective_at,
            last_played_at=stored.last_played_at,
            matches_played=stored.matches_played,
            source_match_id=stored.source_match_id,
        )

    def expected_home_score(
        self,
        home: RatingSnapshot,
        away: RatingSnapshot,
        *,
        neutral_venue: bool = False,
        home_confederation: str | None = None,
        away_confederation: str | None = None,
    ) -> float:
        home_offset = self.config.confederation_offsets.get(home_confederation or "", 0.0)
        away_offset = self.config.confederation_offsets.get(away_confederation or "", 0.0)
        venue_offset = 0.0 if neutral_venue else self.config.home_advantage
        difference = home.rating + home_offset + venue_offset - away.rating - away_offset
        return 1.0 / (1.0 + math.pow(10.0, -difference / self.config.rating_scale))

    def update(self, match: EloMatch) -> EloMatchUpdate:
        if match.match_id in self._match_ids:
            raise ValueError(f"match {match.match_id!r} has already been applied")
        played_at = _require_aware(match.played_at, "played_at")
        effective_at = _require_aware(match.result_available_at, "result_available_at")
        self._validate_chronology(match.home_team_id, played_at, effective_at)
        self._validate_chronology(match.away_team_id, played_at, effective_at)

        # Only ratings whose results were available by this match's result time can be used.
        # Projection to played_at avoids treating a delayed result as extra inactivity.
        home_before = self.rating_at(match.home_team_id, played_at)
        away_before = self.rating_at(match.away_team_id, played_at)
        expected = self.expected_home_score(
            home_before,
            away_before,
            neutral_venue=match.neutral_venue,
            home_confederation=match.home_confederation,
            away_confederation=match.away_confederation,
        )
        actual = 1.0 if match.home_goals > match.away_goals else 0.0
        if match.home_goals == match.away_goals:
            actual = 0.5
        goal_margin = abs(match.home_goals - match.away_goals)
        margin_multiplier = 1.0
        if goal_margin > 1:
            rating_gap = abs(home_before.rating - away_before.rating)
            margin_multiplier = math.log1p(goal_margin) * 2.2 / (2.2 + rating_gap * 0.001)
        delta = self.config.k_factor * match.importance * margin_multiplier * (actual - expected)

        home_after = self._store_update(match.home_team_id, home_before, delta, match)
        away_after = self._store_update(match.away_team_id, away_before, -delta, match)
        self._match_ids.add(match.match_id)
        return EloMatchUpdate(
            match_id=match.match_id,
            effective_at=effective_at,
            expected_home_score=expected,
            actual_home_score=actual,
            rating_delta=delta,
            margin_multiplier=margin_multiplier,
            home_before=home_before,
            away_before=away_before,
            home_after=home_after,
            away_after=away_after,
        )

    def _validate_chronology(
        self, team_id: str, played_at: datetime, effective_at: datetime
    ) -> None:
        history = self._history.get(team_id, ())
        if not history:
            return
        latest = history[-1]
        if effective_at <= latest.effective_at:
            raise ValueError("rating updates for each team must have increasing availability times")
        if played_at <= latest.last_played_at:
            raise ValueError("rating updates for each team must have increasing played times")

    def _store_update(
        self,
        team_id: str,
        before: RatingSnapshot,
        delta: float,
        match: EloMatch,
    ) -> RatingSnapshot:
        uncertainty = max(
            self.config.minimum_uncertainty,
            before.uncertainty * self.config.uncertainty_match_retention,
        )
        effective_at = _require_aware(match.result_available_at, "result_available_at")
        played_at = _require_aware(match.played_at, "played_at")
        stored = _StoredRating(
            rating=before.rating + delta,
            uncertainty=uncertainty,
            effective_at=effective_at,
            last_played_at=played_at,
            matches_played=before.matches_played + 1,
            source_match_id=match.match_id,
        )
        self._history.setdefault(team_id, []).append(stored)
        return RatingSnapshot(
            team_id=team_id,
            rating=stored.rating,
            uncertainty=stored.uncertainty,
            as_of=effective_at,
            source_effective_at=effective_at,
            last_played_at=played_at,
            matches_played=stored.matches_played,
            source_match_id=match.match_id,
        )
