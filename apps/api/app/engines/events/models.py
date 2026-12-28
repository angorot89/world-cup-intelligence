from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum


class EventEngineValidationError(ValueError):
    """Raised when detailed-match input or generated replay state is invalid."""


class Period(StrEnum):
    FIRST_HALF = "first_half"
    SECOND_HALF = "second_half"
    EXTRA_TIME_FIRST = "extra_time_first"
    EXTRA_TIME_SECOND = "extra_time_second"
    PENALTIES = "penalties"


class EventType(StrEnum):
    PERIOD_START = "period_start"
    PERIOD_END = "period_end"
    KICKOFF = "kickoff"
    PASS = "pass"
    TURNOVER = "turnover"
    FOUL = "foul"
    YELLOW_CARD = "yellow_card"
    RED_CARD = "red_card"
    FREE_KICK = "free_kick"
    CORNER = "corner"
    SHOT = "shot"
    SAVE = "save"
    GOAL = "goal"
    SUBSTITUTION = "substitution"
    TACTICAL_CHANGE = "tactical_change"
    ADDED_TIME = "added_time"
    PENALTY_SHOOTOUT = "penalty_shootout"
    FULL_TIME = "full_time"


class TacticalMode(StrEnum):
    BALANCED = "balanced"
    ATTACKING = "attacking"
    DEFENSIVE = "defensive"
    COMPACT = "compact"


@dataclass(frozen=True, slots=True)
class Point:
    x: float
    y: float


@dataclass(frozen=True, slots=True)
class FormationSlot:
    role: str
    x: float
    y: float


@dataclass(frozen=True, slots=True)
class PlayerProfile:
    player_id: str
    shirt_number: int
    role: str
    pass_skill: float
    shot_weight: float
    foul_tendency: float
    penalty_conversion: float
    stamina: float

    def __post_init__(self) -> None:
        if not self.player_id or not self.role:
            raise EventEngineValidationError("player identifiers and roles are required")
        if not 1 <= self.shirt_number <= 99:
            raise EventEngineValidationError("shirt numbers must be between 1 and 99")
        probabilities = (
            self.pass_skill,
            self.foul_tendency,
            self.penalty_conversion,
            self.stamina,
        )
        if any(not 0 <= value <= 1 for value in probabilities):
            raise EventEngineValidationError("player probabilities must be in [0, 1]")
        if self.shot_weight < 0 or not math.isfinite(self.shot_weight):
            raise EventEngineValidationError("shot weights must be finite and nonnegative")


@dataclass(frozen=True, slots=True)
class TeamProfile:
    team_id: str
    starters: tuple[PlayerProfile, ...]
    bench: tuple[PlayerProfile, ...]
    formation: tuple[FormationSlot, ...]
    expected_goals_regulation: float
    expected_shots_regulation: int
    expected_goals_extra_time: float
    expected_shots_extra_time: int
    max_shot_xg: float
    possession_strength: float
    pass_accuracy_base: float
    foul_probability: float
    yellow_probability_per_foul: float
    red_probability_per_foul: float
    corner_probability: float
    non_goal_on_target_probability: float
    blocked_shot_corner_probability: float
    penalty_save_probability: float

    def __post_init__(self) -> None:
        if not self.team_id:
            raise EventEngineValidationError("team_id is required")
        if len(self.starters) != 11 or len(self.formation) != 11:
            raise EventEngineValidationError("teams require eleven starters and formation slots")
        player_ids = [player.player_id for player in (*self.starters, *self.bench)]
        if len(set(player_ids)) != len(player_ids):
            raise EventEngineValidationError("player identifiers must be unique within a team")
        if sum(player.role == "GK" for player in self.starters) != 1:
            raise EventEngineValidationError("each starting team requires exactly one goalkeeper")
        if sum(slot.role == "GK" for slot in self.formation) != 1:
            raise EventEngineValidationError("each formation requires exactly one goalkeeper slot")
        if self.possession_strength <= 0 or not math.isfinite(self.possession_strength):
            raise EventEngineValidationError("possession strength must be positive")
        probability_values = (
            self.pass_accuracy_base,
            self.foul_probability,
            self.yellow_probability_per_foul,
            self.red_probability_per_foul,
            self.corner_probability,
            self.non_goal_on_target_probability,
            self.blocked_shot_corner_probability,
            self.penalty_save_probability,
        )
        if any(not 0 <= value <= 1 for value in probability_values):
            raise EventEngineValidationError("team probabilities must be in [0, 1]")
        if not 0 < self.max_shot_xg < 1:
            raise EventEngineValidationError("max_shot_xg must be in (0, 1)")
        self._validate_shot_target(
            self.expected_goals_regulation,
            self.expected_shots_regulation,
            "regulation",
        )
        self._validate_shot_target(
            self.expected_goals_extra_time,
            self.expected_shots_extra_time,
            "extra time",
        )

    def _validate_shot_target(self, target: float, shots: int, label: str) -> None:
        if not math.isfinite(target) or target < 0 or shots < 0:
            raise EventEngineValidationError(f"{label} shot targets must be nonnegative")
        if (shots == 0) != (target == 0):
            raise EventEngineValidationError(f"{label} xG and shot count must both be zero")
        if target > shots * self.max_shot_xg + 1e-12:
            raise EventEngineValidationError(f"{label} xG exceeds the supplied shot ceiling")


@dataclass(frozen=True, slots=True)
class EventEngineRules:
    pitch_length: float = 105.0
    pitch_width: float = 68.0
    regulation_half_seconds: int = 2_700
    extra_time_half_seconds: int = 900
    base_added_time_seconds: int = 60
    max_added_time_seconds: int = 600
    max_substitutions: int = 5
    extra_time_additional_substitutions: int = 1
    substitution_earliest_second: int = 3_300

    def __post_init__(self) -> None:
        if self.pitch_length <= 0 or self.pitch_width <= 0:
            raise EventEngineValidationError("pitch dimensions must be positive")
        if self.regulation_half_seconds <= 0 or self.extra_time_half_seconds <= 0:
            raise EventEngineValidationError("period lengths must be positive")
        if self.max_substitutions < 0 or self.extra_time_additional_substitutions < 0:
            raise EventEngineValidationError("substitution limits cannot be negative")


@dataclass(frozen=True, slots=True)
class DetailedMatchConfig:
    match_id: str
    team_a: TeamProfile
    team_b: TeamProfile
    seed: int
    knockout: bool
    rules: EventEngineRules = field(default_factory=EventEngineRules)

    def __post_init__(self) -> None:
        if not self.match_id:
            raise EventEngineValidationError("match_id is required")
        if self.team_a.team_id == self.team_b.team_id:
            raise EventEngineValidationError("a match requires two distinct teams")
        all_players = {
            player.player_id
            for team in (self.team_a, self.team_b)
            for player in (*team.starters, *team.bench)
        }
        expected_count = sum(
            len(team.starters) + len(team.bench) for team in (self.team_a, self.team_b)
        )
        if len(all_players) != expected_count:
            raise EventEngineValidationError("player identifiers must be unique across the match")
        for team in (self.team_a, self.team_b):
            for slot in team.formation:
                if (
                    not 0 <= slot.x <= self.rules.pitch_length
                    or not 0 <= slot.y <= self.rules.pitch_width
                ):
                    raise EventEngineValidationError("formation coordinates must stay on the pitch")


@dataclass(frozen=True, slots=True)
class PlayerState:
    player_id: str
    team_id: str
    shirt_number: int
    role: str
    position: Point
    fatigue: float
    yellow_cards: int


@dataclass(frozen=True, slots=True)
class ReplayEvent:
    event_id: str
    simulation_id: str
    sequence: int
    match_second: int
    period: Period
    event_type: EventType
    acting_team_id: str | None
    acting_player_id: str | None
    secondary_player_id: str | None
    start: Point
    end: Point
    ball_start: Point
    ball_end: Point
    duration_seconds: int
    outcome: str
    xg: float | None
    score_a_after: int
    score_b_after: int
    commentary_token: str
    importance: int
    player_states: tuple[PlayerState, ...]
    metadata: Mapping[str, str | int | float | bool] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class TeamStatistics:
    team_id: str
    possession_seconds: int
    passes_attempted: int
    passes_completed: int
    shots: int
    shots_on_target: int
    expected_goals: float
    goals: int
    fouls: int
    yellow_cards: int
    red_cards: int
    corners: int
    substitutions: int


@dataclass(frozen=True, slots=True)
class DetailedSimulation:
    simulation_id: str
    match_id: str
    seed: int
    team_a_id: str
    team_b_id: str
    score_a: int
    score_b: int
    penalties_a: int | None
    penalties_b: int | None
    events: tuple[ReplayEvent, ...]
    statistics: Mapping[str, TeamStatistics]
    final_player_states: tuple[PlayerState, ...]
