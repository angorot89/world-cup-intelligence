from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol


class TournamentValidationError(ValueError):
    """Raised when tournament configuration or sampled output violates its contract."""


class TieBreaker(StrEnum):
    POINTS = "points"
    GOAL_DIFFERENCE = "goal_difference"
    GOALS_FOR = "goals_for"
    HEAD_TO_HEAD_POINTS = "head_to_head_points"
    HEAD_TO_HEAD_GOAL_DIFFERENCE = "head_to_head_goal_difference"
    HEAD_TO_HEAD_GOALS_FOR = "head_to_head_goals_for"
    FAIR_PLAY = "fair_play"
    LOTS = "lots"


@dataclass(frozen=True, slots=True)
class MatchResult:
    team_a: str
    team_b: str
    goals_a_90: int
    goals_b_90: int
    extra_time_goals_a: int | None = None
    extra_time_goals_b: int | None = None
    penalties_a: int | None = None
    penalties_b: int | None = None
    fair_play_a: int = 0
    fair_play_b: int = 0
    official: bool = False

    def __post_init__(self) -> None:
        if not self.team_a or not self.team_b or self.team_a == self.team_b:
            raise TournamentValidationError("a match requires two distinct team identifiers")
        numeric_scores = (
            self.goals_a_90,
            self.goals_b_90,
            self.extra_time_goals_a,
            self.extra_time_goals_b,
            self.penalties_a,
            self.penalties_b,
        )
        if any(value is not None and value < 0 for value in numeric_scores):
            raise TournamentValidationError("match scores cannot be negative")
        if (self.extra_time_goals_a is None) != (self.extra_time_goals_b is None):
            raise TournamentValidationError("extra-time scores must be supplied together")
        if (self.penalties_a is None) != (self.penalties_b is None):
            raise TournamentValidationError("penalty scores must be supplied together")
        if self.penalties_a is not None and self.extra_time_goals_a is None:
            raise TournamentValidationError("penalties require an extra-time score")

    @property
    def total_goals_a(self) -> int:
        return self.goals_a_90 + (self.extra_time_goals_a or 0)

    @property
    def total_goals_b(self) -> int:
        return self.goals_b_90 + (self.extra_time_goals_b or 0)

    def winner(self, *, require_decisive: bool = False) -> str | None:
        if self.total_goals_a > self.total_goals_b:
            return self.team_a
        if self.total_goals_b > self.total_goals_a:
            return self.team_b
        if self.penalties_a is not None and self.penalties_b is not None:
            if self.penalties_a > self.penalties_b:
                return self.team_a
            if self.penalties_b > self.penalties_a:
                return self.team_b
        if require_decisive:
            raise TournamentValidationError("a knockout result must identify a winner")
        return None

    def loser(self) -> str:
        winner = self.winner(require_decisive=True)
        return self.team_b if winner == self.team_a else self.team_a


@dataclass(frozen=True, slots=True)
class GroupDefinition:
    group_id: str
    teams: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.group_id:
            raise TournamentValidationError("group_id cannot be empty")
        if len(set(self.teams)) != len(self.teams):
            raise TournamentValidationError(f"group {self.group_id} contains duplicate teams")


DEFAULT_GROUP_TIEBREAKERS = (
    TieBreaker.POINTS,
    TieBreaker.GOAL_DIFFERENCE,
    TieBreaker.GOALS_FOR,
    TieBreaker.HEAD_TO_HEAD_POINTS,
    TieBreaker.HEAD_TO_HEAD_GOAL_DIFFERENCE,
    TieBreaker.HEAD_TO_HEAD_GOALS_FOR,
    TieBreaker.FAIR_PLAY,
    TieBreaker.LOTS,
)

DEFAULT_THIRD_PLACE_TIEBREAKERS = (
    TieBreaker.POINTS,
    TieBreaker.GOAL_DIFFERENCE,
    TieBreaker.GOALS_FOR,
    TieBreaker.FAIR_PLAY,
    TieBreaker.LOTS,
)


@dataclass(frozen=True, slots=True)
class TournamentRules:
    group_count: int = 12
    teams_per_group: int = 4
    automatic_qualifiers_per_group: int = 2
    best_third_place_count: int = 8
    win_points: int = 3
    draw_points: int = 1
    loss_points: int = 0
    group_tiebreakers: tuple[TieBreaker, ...] = DEFAULT_GROUP_TIEBREAKERS
    third_place_tiebreakers: tuple[TieBreaker, ...] = DEFAULT_THIRD_PLACE_TIEBREAKERS

    @property
    def team_count(self) -> int:
        return self.group_count * self.teams_per_group

    @property
    def qualifier_count(self) -> int:
        return self.group_count * self.automatic_qualifiers_per_group + self.best_third_place_count

    def __post_init__(self) -> None:
        if self.group_count < 1 or self.teams_per_group < 2:
            raise TournamentValidationError("group dimensions must be positive")
        if not 0 < self.automatic_qualifiers_per_group < self.teams_per_group:
            raise TournamentValidationError("automatic qualifier count is invalid")
        if not 0 <= self.best_third_place_count <= self.group_count:
            raise TournamentValidationError("best-third qualifier count is invalid")
        if TieBreaker.LOTS not in self.group_tiebreakers:
            raise TournamentValidationError("group tiebreakers require a terminal lots rule")
        if TieBreaker.LOTS not in self.third_place_tiebreakers:
            raise TournamentValidationError("third-place tiebreakers require lots")


@dataclass(frozen=True, slots=True)
class GroupStanding:
    group_id: str
    team_id: str
    rank: int
    played: int
    wins: int
    draws: int
    losses: int
    goals_for: int
    goals_against: int
    goal_difference: int
    points: int
    fair_play: int


@dataclass(frozen=True, slots=True)
class QualificationResult:
    group_standings: Mapping[str, tuple[GroupStanding, ...]]
    automatic_qualifiers: tuple[str, ...]
    qualified_thirds: tuple[str, ...]
    qualified_third_groups: frozenset[str]

    @property
    def all_qualifiers(self) -> tuple[str, ...]:
        return self.automatic_qualifiers + self.qualified_thirds


@dataclass(frozen=True, slots=True)
class GroupRankSlot:
    group_id: str
    rank: int


@dataclass(frozen=True, slots=True)
class QualifiedThirdSlot:
    group_id: str


@dataclass(frozen=True, slots=True)
class WinnerSlot:
    fixture_id: str


@dataclass(frozen=True, slots=True)
class LoserSlot:
    fixture_id: str


@dataclass(frozen=True, slots=True)
class FixedTeamSlot:
    team_id: str


type BracketSlot = GroupRankSlot | QualifiedThirdSlot | WinnerSlot | LoserSlot | FixedTeamSlot


@dataclass(frozen=True, slots=True)
class KnockoutFixture:
    fixture_id: str
    round_id: str
    team_a_slot: BracketSlot
    team_b_slot: BracketSlot
    championship: bool = False
    third_place: bool = False

    def __post_init__(self) -> None:
        if not self.fixture_id or not self.round_id:
            raise TournamentValidationError("knockout fixture and round identifiers are required")
        if self.championship and self.third_place:
            raise TournamentValidationError("a fixture cannot be both final and third-place match")


@dataclass(frozen=True, slots=True)
class BracketPlan:
    fixtures: tuple[KnockoutFixture, ...]

    def __post_init__(self) -> None:
        fixture_ids = [fixture.fixture_id for fixture in self.fixtures]
        if len(set(fixture_ids)) != len(fixture_ids):
            raise TournamentValidationError("knockout fixture identifiers must be unique")
        if sum(fixture.championship for fixture in self.fixtures) != 1:
            raise TournamentValidationError("a bracket requires exactly one championship fixture")


@dataclass(frozen=True, slots=True)
class TournamentState:
    groups: tuple[GroupDefinition, ...]
    bracket: BracketPlan
    official_group_results: tuple[MatchResult, ...] = ()
    official_knockout_results: Mapping[str, MatchResult] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SingleTournamentSimulation:
    seed: int
    group_results: Mapping[str, tuple[MatchResult, ...]]
    qualification: QualificationResult
    knockout_results: Mapping[str, MatchResult]
    round_participants: Mapping[str, frozenset[str]]
    champion: str
    runner_up: str
    third_place: str | None


@dataclass(frozen=True, slots=True)
class TeamAdvancementProbability:
    team_id: str
    group_position_probabilities: tuple[float, ...]
    round_probabilities: Mapping[str, float]
    championship_probability: float
    runner_up_probability: float
    third_place_probability: float


@dataclass(frozen=True, slots=True)
class TournamentSimulationSummary:
    seed: int
    simulation_count: int
    teams: Mapping[str, TeamAdvancementProbability]


class MatchSampler(Protocol):
    def sample(
        self,
        team_a: str,
        team_b: str,
        *,
        knockout: bool,
        random_seed: int,
    ) -> MatchResult: ...
