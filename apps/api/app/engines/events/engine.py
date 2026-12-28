from __future__ import annotations

import random
import uuid
from dataclasses import dataclass, field

from app.engines.events.invariants import validate_replay
from app.engines.events.models import (
    DetailedMatchConfig,
    DetailedSimulation,
    EventEngineValidationError,
    EventType,
    Period,
    PlayerProfile,
    PlayerState,
    Point,
    ReplayEvent,
    TacticalMode,
    TeamProfile,
    TeamStatistics,
)


def _clamp(value: float, lower: float, upper: float) -> float:
    return min(upper, max(lower, value))


@dataclass(slots=True)
class _MutableStatistics:
    possession_seconds: int = 0
    passes_attempted: int = 0
    passes_completed: int = 0
    shots: int = 0
    shots_on_target: int = 0
    expected_goals: float = 0.0
    goals: int = 0
    fouls: int = 0
    yellow_cards: int = 0
    red_cards: int = 0
    corners: int = 0
    substitutions: int = 0


@dataclass(slots=True)
class _RuntimePlayer:
    profile: PlayerProfile
    base_position: Point
    position: Point
    slot_index: int
    fatigue: float = 0.0
    yellow_cards: int = 0


@dataclass(slots=True)
class _RuntimeTeam:
    profile: TeamProfile
    active: list[_RuntimePlayer]
    bench: list[PlayerProfile]
    statistics: _MutableStatistics = field(default_factory=_MutableStatistics)
    tactic: TacticalMode = TacticalMode.BALANCED


@dataclass(frozen=True, slots=True)
class _PlannedShot:
    scheduled_second: int
    team_id: str
    xg: float


class DetailedEventEngine:
    """Seeded semi-Markov replay generator driven by supplied match and player targets."""

    def simulate(self, config: DetailedMatchConfig) -> DetailedSimulation:
        return _SimulationBuilder(config).run()


class _SimulationBuilder:
    def __init__(self, config: DetailedMatchConfig) -> None:
        self.config = config
        self.rules = config.rules
        self.rng = random.Random(config.seed)
        self.simulation_id = str(
            uuid.uuid5(uuid.NAMESPACE_URL, f"world-cup-replay:{config.match_id}:{config.seed}")
        )
        self.teams = {
            config.team_a.team_id: self._build_runtime_team(config.team_a, mirror=False),
            config.team_b.team_id: self._build_runtime_team(config.team_b, mirror=True),
        }
        self.team_a_id = config.team_a.team_id
        self.team_b_id = config.team_b.team_id
        self.score = {self.team_a_id: 0, self.team_b_id: 0}
        total_strength = config.team_a.possession_strength + config.team_b.possession_strength
        self.possession_team_id = (
            self.team_a_id
            if self.rng.random() < config.team_a.possession_strength / total_strength
            else self.team_b_id
        )
        self.ball = Point(self.rules.pitch_length / 2, self.rules.pitch_width / 2)
        self.clock = 0
        self.current_period = Period.FIRST_HALF
        self.events: list[ReplayEvent] = []
        self.in_extra_time = False
        self.penalties_a: int | None = None
        self.penalties_b: int | None = None

    def _build_runtime_team(self, profile: TeamProfile, *, mirror: bool) -> _RuntimeTeam:
        active: list[_RuntimePlayer] = []
        unused_players = list(profile.starters)
        for slot_index, slot in enumerate(profile.formation):
            matching_index = next(
                (index for index, player in enumerate(unused_players) if player.role == slot.role),
                0,
            )
            player = unused_players.pop(matching_index)
            base = Point(
                self.rules.pitch_length - slot.x if mirror else slot.x,
                slot.y,
            )
            active.append(
                _RuntimePlayer(
                    profile=player,
                    base_position=base,
                    position=base,
                    slot_index=slot_index,
                )
            )
        return _RuntimeTeam(profile=profile, active=active, bench=list(profile.bench))

    def _other_team_id(self, team_id: str) -> str:
        return self.team_b_id if team_id == self.team_a_id else self.team_a_id

    def _direction(self, team_id: str) -> float:
        return 1.0 if team_id == self.team_a_id else -1.0

    def _states(self) -> tuple[PlayerState, ...]:
        return tuple(
            PlayerState(
                player_id=player.profile.player_id,
                team_id=team_id,
                shirt_number=player.profile.shirt_number,
                role=player.profile.role,
                position=player.position,
                fatigue=round(player.fatigue, 6),
                yellow_cards=player.yellow_cards,
            )
            for team_id in (self.team_a_id, self.team_b_id)
            for player in sorted(
                self.teams[team_id].active,
                key=lambda runtime: (runtime.slot_index, runtime.profile.player_id),
            )
        )

    def _move_shape(
        self,
        ball_end: Point,
        acting_player_id: str | None,
        event_end: Point,
        duration: int,
    ) -> None:
        for team_id, team in self.teams.items():
            direction = self._direction(team_id)
            ball_bias = (ball_end.x / self.rules.pitch_length - 0.5) * 12
            tactic_bias = {
                TacticalMode.BALANCED: 0.0,
                TacticalMode.ATTACKING: 5.0 * direction,
                TacticalMode.DEFENSIVE: -4.0 * direction,
                TacticalMode.COMPACT: -2.0 * direction,
            }[team.tactic]
            for player in team.active:
                stamina = max(player.profile.stamina, 0.2)
                player.fatigue = _clamp(player.fatigue + duration / (7_200 * stamina), 0.0, 1.0)
                x = player.base_position.x + ball_bias + tactic_bias
                y = player.base_position.y + (ball_end.y - self.rules.pitch_width / 2) * 0.18
                if team.tactic == TacticalMode.COMPACT:
                    y = self.rules.pitch_width / 2 + (y - self.rules.pitch_width / 2) * 0.72
                player.position = Point(
                    _clamp(x, 0, self.rules.pitch_length),
                    _clamp(y, 0, self.rules.pitch_width),
                )
                if player.profile.player_id == acting_player_id:
                    player.position = event_end

    def _append(
        self,
        event_type: EventType,
        *,
        team_id: str | None = None,
        acting_player_id: str | None = None,
        secondary_player_id: str | None = None,
        start: Point | None = None,
        end: Point | None = None,
        duration: int = 0,
        outcome: str,
        xg: float | None = None,
        importance: int = 1,
        metadata: dict[str, str | int | float | bool] | None = None,
    ) -> ReplayEvent:
        start_point = start or self.ball
        end_point = end or start_point
        duration = max(0, duration)
        event_second = self.clock
        self.ball = end_point
        if duration:
            self.teams[self.possession_team_id].statistics.possession_seconds += duration
        self._move_shape(end_point, acting_player_id, end_point, duration)
        self.clock += duration
        sequence = len(self.events)
        event = ReplayEvent(
            event_id=f"{self.simulation_id}:{sequence:05d}",
            simulation_id=self.simulation_id,
            sequence=sequence,
            match_second=event_second,
            period=self.current_period,
            event_type=event_type,
            acting_team_id=team_id,
            acting_player_id=acting_player_id,
            secondary_player_id=secondary_player_id,
            start=start_point,
            end=end_point,
            ball_start=start_point,
            ball_end=end_point,
            duration_seconds=duration,
            outcome=outcome,
            xg=xg,
            score_a_after=self.score[self.team_a_id],
            score_b_after=self.score[self.team_b_id],
            commentary_token=f"event.{event_type.value}.{outcome}",
            importance=importance,
            player_states=self._states(),
            metadata=metadata or {},
        )
        self.events.append(event)
        return event

    def _weighted_player(
        self,
        team: _RuntimeTeam,
        *,
        shot: bool = False,
        exclude: str | None = None,
        include_goalkeeper: bool = False,
    ) -> _RuntimePlayer:
        candidates = [
            player
            for player in team.active
            if player.profile.player_id != exclude
            and (include_goalkeeper or player.profile.role != "GK")
        ]
        if not candidates:
            candidates = list(team.active)
        if shot:
            weights = [max(player.profile.shot_weight, 0.001) for player in candidates]
        else:
            weights = [max(player.profile.pass_skill, 0.001) for player in candidates]
        return self.rng.choices(candidates, weights=weights, k=1)[0]

    def _goalkeeper(self, team: _RuntimeTeam) -> _RuntimePlayer:
        return next(player for player in team.active if player.profile.role == "GK")

    def _progressive_point(self, team_id: str, *, large: bool) -> Point:
        direction = self._direction(team_id)
        distance = self.rng.uniform(10, 23) if large else self.rng.uniform(4, 13)
        return Point(
            _clamp(self.ball.x + direction * distance, 0, self.rules.pitch_length),
            _clamp(self.ball.y + self.rng.uniform(-11, 11), 0, self.rules.pitch_width),
        )

    def _pass(self, max_duration: int, *, force_complete: bool = False) -> None:
        team = self.teams[self.possession_team_id]
        passer = self._weighted_player(team)
        receiver = self._weighted_player(team, exclude=passer.profile.player_id)
        progressive = self.rng.random() < 0.35
        destination = self._progressive_point(team.profile.team_id, large=progressive)
        duration = min(max_duration, self.rng.randint(4, 10))
        accuracy = (
            team.profile.pass_accuracy_base
            * passer.profile.pass_skill
            * (1 - 0.25 * passer.fatigue)
        )
        if team.tactic == TacticalMode.ATTACKING:
            accuracy *= 0.94
        completed = force_complete or self.rng.random() < _clamp(accuracy, 0.05, 0.99)
        team.statistics.passes_attempted += 1
        if completed:
            team.statistics.passes_completed += 1
            self._append(
                EventType.PASS,
                team_id=team.profile.team_id,
                acting_player_id=passer.profile.player_id,
                secondary_player_id=receiver.profile.player_id,
                end=destination,
                duration=duration,
                outcome="complete",
                importance=2 if progressive else 1,
                metadata={"progressive": progressive},
            )
            return
        self._append(
            EventType.TURNOVER,
            team_id=team.profile.team_id,
            acting_player_id=passer.profile.player_id,
            secondary_player_id=receiver.profile.player_id,
            end=destination,
            duration=duration,
            outcome="intercepted",
            importance=2,
        )
        self.possession_team_id = self._other_team_id(self.possession_team_id)

    def _foul(self, max_duration: int) -> None:
        attacking_id = self.possession_team_id
        defending_id = self._other_team_id(attacking_id)
        defending = self.teams[defending_id]
        attacker = self._weighted_player(self.teams[attacking_id], include_goalkeeper=True)
        defender = self.rng.choices(
            [player for player in defending.active if player.profile.role != "GK"],
            weights=[
                max(player.profile.foul_tendency, 0.001)
                for player in defending.active
                if player.profile.role != "GK"
            ],
            k=1,
        )[0]
        duration = min(max_duration, self.rng.randint(8, 18))
        defending.statistics.fouls += 1
        self._append(
            EventType.FOUL,
            team_id=defending_id,
            acting_player_id=defender.profile.player_id,
            secondary_player_id=attacker.profile.player_id,
            duration=duration,
            outcome="committed",
            importance=2,
        )
        direct_red = (
            len(defending.active) > 8
            and self.rng.random() < defending.profile.red_probability_per_foul
        )
        yellow = self.rng.random() < defending.profile.yellow_probability_per_foul
        if direct_red:
            self._dismiss(defending_id, defender, outcome="direct")
        elif yellow:
            defender.yellow_cards += 1
            defending.statistics.yellow_cards += 1
            self._append(
                EventType.YELLOW_CARD,
                team_id=defending_id,
                acting_player_id=defender.profile.player_id,
                outcome="shown",
                importance=3,
            )
            if defender.yellow_cards >= 2 and len(defending.active) > 8:
                self._dismiss(defending_id, defender, outcome="second_yellow")
        self._append(
            EventType.FREE_KICK,
            team_id=attacking_id,
            acting_player_id=attacker.profile.player_id,
            duration=min(4, max_duration),
            outcome="awarded",
            importance=2,
        )

    def _dismiss(self, team_id: str, player: _RuntimePlayer, *, outcome: str) -> None:
        team = self.teams[team_id]
        if player not in team.active or len(team.active) <= 8:
            return
        team.active.remove(player)
        team.statistics.red_cards += 1
        team.tactic = TacticalMode.COMPACT
        self._append(
            EventType.RED_CARD,
            team_id=team_id,
            acting_player_id=player.profile.player_id,
            outcome=outcome,
            importance=5,
        )
        self._append(
            EventType.TACTICAL_CHANGE,
            team_id=team_id,
            outcome=TacticalMode.COMPACT.value,
            importance=4,
            metadata={"reason": "red_card"},
        )

    def _corner(self, max_duration: int) -> None:
        team = self.teams[self.possession_team_id]
        taker = self._weighted_player(team)
        corner = Point(
            self.rules.pitch_length if self._direction(team.profile.team_id) > 0 else 0,
            0 if self.rng.random() < 0.5 else self.rules.pitch_width,
        )
        team.statistics.corners += 1
        self._append(
            EventType.CORNER,
            team_id=team.profile.team_id,
            acting_player_id=taker.profile.player_id,
            end=corner,
            duration=min(max_duration, self.rng.randint(8, 16)),
            outcome="awarded",
            importance=2,
        )

    def _transition(self, max_duration: int) -> None:
        if max_duration <= 0:
            return
        defending = self.teams[self._other_team_id(self.possession_team_id)]
        if self.rng.random() < defending.profile.foul_probability:
            self._foul(max_duration)
        elif self.rng.random() < self.teams[self.possession_team_id].profile.corner_probability:
            self._corner(max_duration)
        else:
            self._pass(max_duration)

    def _shot_location(self, team_id: str, xg: float) -> Point:
        distance = 5 + (1 - xg) * 28
        x = self.rules.pitch_length - distance if team_id == self.team_a_id else distance
        return Point(
            _clamp(x, 0, self.rules.pitch_length),
            _clamp(
                self.rules.pitch_width / 2 + self.rng.uniform(-18, 18),
                0,
                self.rules.pitch_width,
            ),
        )

    def _execute_shot(self, team_id: str, xg: float) -> None:
        self.possession_team_id = team_id
        team = self.teams[team_id]
        defending = self.teams[self._other_team_id(team_id)]
        if self.rng.random() < 0.7:
            self._pass(6, force_complete=True)
        shooter = self._weighted_player(team, shot=True)
        goalkeeper = self._goalkeeper(defending)
        location = self._shot_location(team_id, xg)
        target = Point(
            self.rules.pitch_length if team_id == self.team_a_id else 0,
            self.rules.pitch_width / 2 + self.rng.uniform(-3.5, 3.5),
        )
        team.statistics.shots += 1
        team.statistics.expected_goals += xg
        goal = self.rng.random() < xg
        if goal:
            team.statistics.shots_on_target += 1
            team.statistics.goals += 1
            self.score[team_id] += 1
            self._append(
                EventType.SHOT,
                team_id=team_id,
                acting_player_id=shooter.profile.player_id,
                secondary_player_id=goalkeeper.profile.player_id,
                start=location,
                end=target,
                duration=self.rng.randint(2, 4),
                outcome="goal",
                xg=xg,
                importance=5,
            )
            self._append(
                EventType.GOAL,
                team_id=team_id,
                acting_player_id=shooter.profile.player_id,
                secondary_player_id=goalkeeper.profile.player_id,
                start=target,
                end=target,
                outcome="scored",
                importance=5,
            )
            self.possession_team_id = self._other_team_id(team_id)
            self.ball = Point(self.rules.pitch_length / 2, self.rules.pitch_width / 2)
            return
        on_target = self.rng.random() < team.profile.non_goal_on_target_probability
        if on_target:
            team.statistics.shots_on_target += 1
            self._append(
                EventType.SHOT,
                team_id=team_id,
                acting_player_id=shooter.profile.player_id,
                secondary_player_id=goalkeeper.profile.player_id,
                start=location,
                end=target,
                duration=self.rng.randint(2, 4),
                outcome="saved",
                xg=xg,
                importance=4,
            )
            self._append(
                EventType.SAVE,
                team_id=defending.profile.team_id,
                acting_player_id=goalkeeper.profile.player_id,
                secondary_player_id=shooter.profile.player_id,
                start=target,
                end=target,
                duration=2,
                outcome="held",
                importance=4,
            )
            self.possession_team_id = defending.profile.team_id
            return
        blocked_for_corner = self.rng.random() < team.profile.blocked_shot_corner_probability
        self._append(
            EventType.SHOT,
            team_id=team_id,
            acting_player_id=shooter.profile.player_id,
            secondary_player_id=goalkeeper.profile.player_id,
            start=location,
            end=target,
            duration=self.rng.randint(2, 4),
            outcome="blocked" if blocked_for_corner else "off_target",
            xg=xg,
            importance=3,
        )
        if blocked_for_corner:
            self._corner(8)
        else:
            self.possession_team_id = defending.profile.team_id

    def _maybe_tactical_change(self) -> None:
        if self.clock < 3_600:
            return
        for team_id, team in self.teams.items():
            own_score = self.score[team_id]
            opponent_score = self.score[self._other_team_id(team_id)]
            if len(team.active) < 11:
                desired = TacticalMode.COMPACT
            elif own_score < opponent_score:
                desired = TacticalMode.ATTACKING
            elif own_score > opponent_score and self.clock >= 4_500:
                desired = TacticalMode.DEFENSIVE
            else:
                desired = TacticalMode.BALANCED
            if desired != team.tactic:
                team.tactic = desired
                self._append(
                    EventType.TACTICAL_CHANGE,
                    team_id=team_id,
                    outcome=desired.value,
                    importance=3,
                    metadata={"reason": "score_state"},
                )

    def _maybe_substitution(self) -> None:
        if self.clock < self.rules.substitution_earliest_second:
            return
        allowance = self.rules.max_substitutions + (
            self.rules.extra_time_additional_substitutions if self.in_extra_time else 0
        )
        for team_id, team in self.teams.items():
            if not team.bench or team.statistics.substitutions >= allowance:
                continue
            next_window = self.rules.substitution_earliest_second + (
                team.statistics.substitutions * 600
            )
            if self.clock < next_window:
                continue
            outgoing = max(
                (player for player in team.active if player.profile.role != "GK"),
                key=lambda player: (player.fatigue, player.profile.player_id),
            )
            compatible_index = next(
                (
                    index
                    for index, player in enumerate(team.bench)
                    if player.role == outgoing.profile.role
                ),
                0,
            )
            incoming_profile = team.bench.pop(compatible_index)
            incoming = _RuntimePlayer(
                profile=incoming_profile,
                base_position=outgoing.base_position,
                position=outgoing.position,
                slot_index=outgoing.slot_index,
            )
            team.active[team.active.index(outgoing)] = incoming
            team.statistics.substitutions += 1
            self._append(
                EventType.SUBSTITUTION,
                team_id=team_id,
                acting_player_id=outgoing.profile.player_id,
                secondary_player_id=incoming.profile.player_id,
                duration=20,
                outcome="completed",
                importance=2,
            )

    def _shot_values(self, profile: TeamProfile, *, extra_time: bool) -> list[float]:
        count = (
            profile.expected_shots_extra_time if extra_time else profile.expected_shots_regulation
        )
        target = (
            profile.expected_goals_extra_time if extra_time else profile.expected_goals_regulation
        )
        if count == 0:
            return []
        for _ in range(100):
            weights = [self.rng.uniform(0.8, 1.2) for _ in range(count)]
            scale = target / sum(weights)
            values = [weight * scale for weight in weights]
            if max(values) <= profile.max_shot_xg:
                values[-1] += target - sum(values)
                return values
        return [target / count for _ in range(count)]

    def _split_shots(self, values: list[float]) -> tuple[list[float], list[float]]:
        shuffled = list(values)
        self.rng.shuffle(shuffled)
        first_count = len(values) // 2
        if len(values) % 2:
            first_count += self.rng.randint(0, 1)
        return shuffled[:first_count], shuffled[first_count:]

    def _schedule_period_shots(
        self,
        start_second: int,
        duration: int,
        shots: dict[str, list[float]],
    ) -> list[_PlannedShot]:
        plans: list[_PlannedShot] = []
        for team_id, values in shots.items():
            for xg in values:
                plans.append(
                    _PlannedShot(
                        scheduled_second=start_second
                        + self.rng.randint(45, max(45, duration - 45)),
                        team_id=team_id,
                        xg=xg,
                    )
                )
        return sorted(plans, key=lambda plan: (plan.scheduled_second, plan.team_id))

    def _simulate_period(
        self,
        period: Period,
        duration: int,
        shots: dict[str, list[float]],
    ) -> None:
        self.current_period = period
        period_start = self.clock
        self._append(EventType.PERIOD_START, outcome="started", importance=2)
        kickoff_team = self.possession_team_id
        kickoff_player = self._weighted_player(self.teams[kickoff_team], include_goalkeeper=True)
        self.ball = Point(self.rules.pitch_length / 2, self.rules.pitch_width / 2)
        self._append(
            EventType.KICKOFF,
            team_id=kickoff_team,
            acting_player_id=kickoff_player.profile.player_id,
            start=self.ball,
            end=self.ball,
            duration=2,
            outcome="taken",
            importance=2,
        )
        plans = self._schedule_period_shots(period_start, duration, shots)
        plan_index = 0
        regulation_end = period_start + duration
        starting_stoppages = {
            team_id: (
                team.statistics.fouls,
                team.statistics.yellow_cards + team.statistics.red_cards,
                team.statistics.substitutions,
                team.statistics.corners,
            )
            for team_id, team in self.teams.items()
        }
        while self.clock < regulation_end:
            if plan_index < len(plans) and self.clock + 20 >= plans[plan_index].scheduled_second:
                plan = plans[plan_index]
                self._execute_shot(plan.team_id, plan.xg)
                plan_index += 1
                continue
            self._maybe_tactical_change()
            self._maybe_substitution()
            self._transition(min(20, regulation_end - self.clock))
        while plan_index < len(plans):
            plan = plans[plan_index]
            self._execute_shot(plan.team_id, plan.xg)
            plan_index += 1

        stoppage_units = 0
        for team_id, team in self.teams.items():
            before = starting_stoppages[team_id]
            stoppage_units += (team.statistics.fouls - before[0]) * 8
            stoppage_units += (
                team.statistics.yellow_cards + team.statistics.red_cards - before[1]
            ) * 15
            stoppage_units += (team.statistics.substitutions - before[2]) * 20
            stoppage_units += (team.statistics.corners - before[3]) * 5
        added_time = min(
            self.rules.max_added_time_seconds,
            self.rules.base_added_time_seconds + stoppage_units,
        )
        self._append(
            EventType.ADDED_TIME,
            outcome="announced",
            importance=2,
            metadata={"seconds": added_time},
        )
        added_end = self.clock + added_time
        while self.clock < added_end:
            self._maybe_tactical_change()
            self._maybe_substitution()
            self._transition(min(20, added_end - self.clock))
        self._append(EventType.PERIOD_END, outcome="ended", importance=2)

    def _penalty_takers(self, team: _RuntimeTeam) -> list[_RuntimePlayer]:
        return sorted(
            team.active,
            key=lambda player: (
                player.profile.penalty_conversion,
                player.profile.shot_weight,
                player.profile.player_id,
            ),
            reverse=True,
        )

    def _take_shootout_penalty(
        self,
        team_id: str,
        kick_index: int,
        scores: dict[str, int],
    ) -> None:
        team = self.teams[team_id]
        opponent = self.teams[self._other_team_id(team_id)]
        takers = self._penalty_takers(team)
        taker = takers[kick_index % len(takers)]
        goalkeeper = self._goalkeeper(opponent)
        probability = _clamp(
            taker.profile.penalty_conversion * (1 - opponent.profile.penalty_save_probability),
            0.01,
            0.99,
        )
        scored = self.rng.random() < probability
        if scored:
            scores[team_id] += 1
        spot = Point(
            self.rules.pitch_length - 11 if team_id == self.team_a_id else 11,
            self.rules.pitch_width / 2,
        )
        goal = Point(
            self.rules.pitch_length if team_id == self.team_a_id else 0,
            self.rules.pitch_width / 2,
        )
        self.possession_team_id = team_id
        self._append(
            EventType.PENALTY_SHOOTOUT,
            team_id=team_id,
            acting_player_id=taker.profile.player_id,
            secondary_player_id=goalkeeper.profile.player_id,
            start=spot,
            end=goal,
            duration=20,
            outcome="scored" if scored else "saved",
            importance=5,
            metadata={
                "kick": kick_index + 1,
                "conversionProbability": round(probability, 6),
                "teamShootoutScore": scores[team_id],
                "opponentShootoutScore": scores[self._other_team_id(team_id)],
            },
        )

    def _shootout(self) -> None:
        self.current_period = Period.PENALTIES
        scores = {self.team_a_id: 0, self.team_b_id: 0}
        kicks = {self.team_a_id: 0, self.team_b_id: 0}
        for round_index in range(5):
            self._take_shootout_penalty(self.team_a_id, round_index, scores)
            kicks[self.team_a_id] += 1
            remaining_b = 5 - kicks[self.team_b_id]
            if scores[self.team_a_id] > scores[self.team_b_id] + remaining_b:
                break
            self._take_shootout_penalty(self.team_b_id, round_index, scores)
            kicks[self.team_b_id] += 1
            remaining_a = 5 - kicks[self.team_a_id]
            if scores[self.team_b_id] > scores[self.team_a_id] + remaining_a:
                break
        sudden_index = 5
        while scores[self.team_a_id] == scores[self.team_b_id]:
            self._take_shootout_penalty(self.team_a_id, sudden_index, scores)
            self._take_shootout_penalty(self.team_b_id, sudden_index, scores)
            sudden_index += 1
            if sudden_index > 100:
                raise EventEngineValidationError("shootout failed to resolve after 100 rounds")
        self.penalties_a = scores[self.team_a_id]
        self.penalties_b = scores[self.team_b_id]

    def _public_statistics(self) -> dict[str, TeamStatistics]:
        return {
            team_id: TeamStatistics(
                team_id=team_id,
                possession_seconds=team.statistics.possession_seconds,
                passes_attempted=team.statistics.passes_attempted,
                passes_completed=team.statistics.passes_completed,
                shots=team.statistics.shots,
                shots_on_target=team.statistics.shots_on_target,
                expected_goals=team.statistics.expected_goals,
                goals=team.statistics.goals,
                fouls=team.statistics.fouls,
                yellow_cards=team.statistics.yellow_cards,
                red_cards=team.statistics.red_cards,
                corners=team.statistics.corners,
                substitutions=team.statistics.substitutions,
            )
            for team_id, team in self.teams.items()
        }

    def run(self) -> DetailedSimulation:
        regulation_a = self._split_shots(self._shot_values(self.config.team_a, extra_time=False))
        regulation_b = self._split_shots(self._shot_values(self.config.team_b, extra_time=False))
        self._simulate_period(
            Period.FIRST_HALF,
            self.rules.regulation_half_seconds,
            {self.team_a_id: regulation_a[0], self.team_b_id: regulation_b[0]},
        )
        self.possession_team_id = self._other_team_id(self.possession_team_id)
        self._simulate_period(
            Period.SECOND_HALF,
            self.rules.regulation_half_seconds,
            {self.team_a_id: regulation_a[1], self.team_b_id: regulation_b[1]},
        )

        if self.config.knockout and self.score[self.team_a_id] == self.score[self.team_b_id]:
            self.in_extra_time = True
            extra_a = self._split_shots(self._shot_values(self.config.team_a, extra_time=True))
            extra_b = self._split_shots(self._shot_values(self.config.team_b, extra_time=True))
            self._simulate_period(
                Period.EXTRA_TIME_FIRST,
                self.rules.extra_time_half_seconds,
                {self.team_a_id: extra_a[0], self.team_b_id: extra_b[0]},
            )
            self._simulate_period(
                Period.EXTRA_TIME_SECOND,
                self.rules.extra_time_half_seconds,
                {self.team_a_id: extra_a[1], self.team_b_id: extra_b[1]},
            )
            if self.score[self.team_a_id] == self.score[self.team_b_id]:
                self._shootout()

        self._append(EventType.FULL_TIME, outcome="complete", importance=5)
        simulation = DetailedSimulation(
            simulation_id=self.simulation_id,
            match_id=self.config.match_id,
            seed=self.config.seed,
            team_a_id=self.team_a_id,
            team_b_id=self.team_b_id,
            score_a=self.score[self.team_a_id],
            score_b=self.score[self.team_b_id],
            penalties_a=self.penalties_a,
            penalties_b=self.penalties_b,
            events=tuple(self.events),
            statistics=self._public_statistics(),
            final_player_states=self._states(),
        )
        validate_replay(simulation, self.config)
        return simulation
