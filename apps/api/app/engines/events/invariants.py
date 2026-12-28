from __future__ import annotations

from collections import Counter, defaultdict

from app.engines.events.models import (
    DetailedMatchConfig,
    DetailedSimulation,
    EventEngineValidationError,
    EventType,
)


def validate_replay(simulation: DetailedSimulation, config: DetailedMatchConfig) -> None:
    events = simulation.events
    if not events or events[-1].event_type != EventType.FULL_TIME:
        raise EventEngineValidationError("a replay must terminate with full time")
    if events[0].event_type != EventType.PERIOD_START:
        raise EventEngineValidationError("a replay must begin with a period start")
    goal_counts: Counter[str] = Counter()
    shot_counts: Counter[str] = Counter()
    shot_xg: dict[str, float] = defaultdict(float)
    previous_second = -1
    previous_score = (0, 0)
    red_players: set[str] = set()
    for sequence, event in enumerate(events):
        if event.sequence != sequence:
            raise EventEngineValidationError("event sequence is not contiguous")
        if event.event_id != f"{simulation.simulation_id}:{sequence:05d}":
            raise EventEngineValidationError("event identifier is not deterministic")
        if event.simulation_id != simulation.simulation_id:
            raise EventEngineValidationError("event simulation identifier mismatch")
        if event.match_second < previous_second or event.duration_seconds < 0:
            raise EventEngineValidationError("match clock moved backwards")
        previous_second = event.match_second
        score = (event.score_a_after, event.score_b_after)
        if score[0] < previous_score[0] or score[1] < previous_score[1]:
            raise EventEngineValidationError("score cannot decrease")
        previous_score = score
        coordinates = (event.start, event.end, event.ball_start, event.ball_end)
        if any(
            not 0 <= point.x <= config.rules.pitch_length
            or not 0 <= point.y <= config.rules.pitch_width
            for point in coordinates
        ):
            raise EventEngineValidationError("event coordinate escaped the pitch")
        active_ids = [state.player_id for state in event.player_states]
        if len(active_ids) != len(set(active_ids)):
            raise EventEngineValidationError("active player state contains duplicates")
        for team in (config.team_a, config.team_b):
            states = [state for state in event.player_states if state.team_id == team.team_id]
            if len(states) > 11:
                raise EventEngineValidationError(
                    "a team cannot have more than eleven active players"
                )
        if red_players.intersection(active_ids):
            raise EventEngineValidationError("a dismissed player returned to the pitch")
        if event.event_type == EventType.RED_CARD and event.acting_player_id:
            red_players.add(event.acting_player_id)
        if event.event_type == EventType.SHOT and event.acting_team_id:
            if event.xg is None or not 0 <= event.xg <= 1:
                raise EventEngineValidationError("shots require valid xG")
            shot_counts[event.acting_team_id] += 1
            shot_xg[event.acting_team_id] += event.xg
        elif event.xg is not None:
            raise EventEngineValidationError("only shots may carry xG")
        if event.event_type == EventType.GOAL and event.acting_team_id:
            goal_counts[event.acting_team_id] += 1

    if previous_score != (simulation.score_a, simulation.score_b):
        raise EventEngineValidationError("final event score does not match replay result")
    for team_id, statistics in simulation.statistics.items():
        if statistics.shots != shot_counts[team_id]:
            raise EventEngineValidationError("shot event count does not match statistics")
        if abs(statistics.expected_goals - shot_xg[team_id]) > 1e-8:
            raise EventEngineValidationError("shot xG does not match statistics")
        if statistics.goals != goal_counts[team_id]:
            raise EventEngineValidationError("goal event count does not match statistics")
        allowed_substitutions = config.rules.max_substitutions
        if simulation.penalties_a is not None or any(
            event.period.value.startswith("extra_time") for event in events
        ):
            allowed_substitutions += config.rules.extra_time_additional_substitutions
        if statistics.substitutions > allowed_substitutions:
            raise EventEngineValidationError("substitution limit exceeded")
    if simulation.penalties_a is not None and (
        simulation.penalties_b is None or simulation.penalties_a == simulation.penalties_b
    ):
        raise EventEngineValidationError("a shootout must be decisive")
    if len(events[0].player_states) != 22:
        raise EventEngineValidationError("the initial formation must contain 22 players")
