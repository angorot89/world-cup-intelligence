from dataclasses import replace

from app.engines.events import DetailedEventEngine, EventType, Period, TacticalMode
from tests.engines.events.conftest import team_profile


def test_same_seed_reproduces_the_complete_replay(match_config: object) -> None:
    engine = DetailedEventEngine()
    first = engine.simulate(match_config)  # type: ignore[arg-type]
    second = engine.simulate(match_config)  # type: ignore[arg-type]
    assert first == second
    changed = engine.simulate(replace(match_config, seed=2027))  # type: ignore[arg-type]
    assert first.events != changed.events


def test_replay_contract_clock_pitch_players_and_score_are_consistent(
    match_config: object,
) -> None:
    simulation = DetailedEventEngine().simulate(match_config)  # type: ignore[arg-type]
    assert len(simulation.events[0].player_states) == 22
    assert all(
        event.sequence == index and event.event_id == f"{simulation.simulation_id}:{index:05d}"
        for index, event in enumerate(simulation.events)
    )
    assert all(
        0 <= point.x <= 105 and 0 <= point.y <= 68
        for event in simulation.events
        for point in (event.start, event.end, event.ball_start, event.ball_end)
    )
    assert [event.match_second for event in simulation.events] == sorted(
        event.match_second for event in simulation.events
    )
    assert simulation.statistics[simulation.team_a_id].goals == simulation.score_a
    assert simulation.statistics[simulation.team_b_id].goals == simulation.score_b
    assert simulation.events[-1].event_type == EventType.FULL_TIME


def test_shot_count_and_xg_exactly_match_supplied_regulation_targets(
    match_config: object,
) -> None:
    simulation = DetailedEventEngine().simulate(match_config)  # type: ignore[arg-type]
    alpha = simulation.statistics["alpha"]
    bravo = simulation.statistics["bravo"]
    assert alpha.shots == 10
    assert bravo.shots == 10
    assert abs(alpha.expected_goals - 1.4) < 1e-10
    assert abs(bravo.expected_goals - 1.1) < 1e-10
    shot_events = [event for event in simulation.events if event.event_type == EventType.SHOT]
    assert len(shot_events) == 20
    assert all(event.xg is not None for event in shot_events)


def test_semimarkov_timeline_supports_core_match_events(match_config: object) -> None:
    simulation = DetailedEventEngine().simulate(match_config)  # type: ignore[arg-type]
    event_types = {event.event_type for event in simulation.events}
    assert {
        EventType.PASS,
        EventType.TURNOVER,
        EventType.FOUL,
        EventType.CORNER,
        EventType.SUBSTITUTION,
        EventType.ADDED_TIME,
        EventType.PERIOD_START,
        EventType.PERIOD_END,
    } <= event_types
    assert any(event.commentary_token.startswith("event.") for event in simulation.events)
    assert all(
        stats.substitutions <= match_config.rules.max_substitutions  # type: ignore[attr-defined]
        for stats in simulation.statistics.values()
    )


def test_red_card_removes_player_and_forces_compact_shape(match_config: object) -> None:
    aggressive = replace(
        match_config,
        team_a=team_profile(
            "alpha",
            foul_probability=1.0,
            red_probability_per_foul=1.0,
            yellow_probability_per_foul=0.0,
            corner_probability=0.0,
        ),
        team_b=team_profile(
            "bravo",
            foul_probability=1.0,
            red_probability_per_foul=1.0,
            yellow_probability_per_foul=0.0,
            corner_probability=0.0,
        ),
        seed=9,
    )
    simulation = DetailedEventEngine().simulate(aggressive)  # type: ignore[arg-type]
    red_events = [event for event in simulation.events if event.event_type == EventType.RED_CARD]
    assert red_events
    dismissed = {event.acting_player_id for event in red_events}
    final_active = {state.player_id for state in simulation.final_player_states}
    assert dismissed.isdisjoint(final_active)
    assert any(
        event.event_type == EventType.TACTICAL_CHANGE
        and event.outcome == TacticalMode.COMPACT.value
        for event in simulation.events
    )


def test_yellow_cards_are_consistent_with_team_statistics(match_config: object) -> None:
    card_heavy = replace(
        match_config,
        team_a=team_profile(
            "alpha",
            foul_probability=1.0,
            red_probability_per_foul=0.0,
            yellow_probability_per_foul=1.0,
            corner_probability=0.0,
        ),
        team_b=team_profile(
            "bravo",
            foul_probability=1.0,
            red_probability_per_foul=0.0,
            yellow_probability_per_foul=1.0,
            corner_probability=0.0,
        ),
        seed=14,
    )
    simulation = DetailedEventEngine().simulate(card_heavy)  # type: ignore[arg-type]
    yellow_events = [
        event for event in simulation.events if event.event_type == EventType.YELLOW_CARD
    ]
    assert yellow_events
    assert len(yellow_events) == sum(
        statistics.yellow_cards for statistics in simulation.statistics.values()
    )


def test_knockout_tie_runs_extra_time_and_decisive_shootout(match_config: object) -> None:
    scoreless = replace(
        match_config,
        team_a=team_profile(
            "alpha",
            expected_goals_regulation=0,
            expected_shots_regulation=0,
            expected_goals_extra_time=0,
            expected_shots_extra_time=0,
        ),
        team_b=team_profile(
            "bravo",
            expected_goals_regulation=0,
            expected_shots_regulation=0,
            expected_goals_extra_time=0,
            expected_shots_extra_time=0,
        ),
        knockout=True,
        seed=77,
    )
    simulation = DetailedEventEngine().simulate(scoreless)  # type: ignore[arg-type]
    periods = {event.period for event in simulation.events}
    assert Period.EXTRA_TIME_FIRST in periods
    assert Period.EXTRA_TIME_SECOND in periods
    assert Period.PENALTIES in periods
    assert simulation.score_a == simulation.score_b == 0
    assert simulation.penalties_a is not None
    assert simulation.penalties_b is not None
    assert simulation.penalties_a != simulation.penalties_b
    assert any(event.event_type == EventType.PENALTY_SHOOTOUT for event in simulation.events)
