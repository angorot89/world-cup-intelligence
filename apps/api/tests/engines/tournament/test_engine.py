from dataclasses import replace

import pytest

from app.engines.tournament import MatchResult, TournamentEngine, TournamentValidationError
from tests.engines.tournament.conftest import SeededDecisiveSampler


def test_48_team_qualification_and_data_driven_bracket(tournament_state: object) -> None:
    sampler = SeededDecisiveSampler()
    simulation = TournamentEngine(tournament_state, sampler).simulate_once(91)  # type: ignore[arg-type]
    assert len(simulation.qualification.all_qualifiers) == 32
    assert simulation.qualification.qualified_third_groups == frozenset("ABCDEFGH")
    assert len(simulation.knockout_results) == 32
    assert simulation.champion in simulation.round_participants["final"]
    assert all(call[2] is True for call in sampler.calls)


def test_official_results_are_locked_and_never_resampled(tournament_state: object) -> None:
    first_fixture = tournament_state.bracket.fixtures[0]  # type: ignore[attr-defined]
    official = MatchResult("A1", "H3", 2, 0, official=True)
    state = replace(
        tournament_state,
        official_knockout_results={first_fixture.fixture_id: official},
    )
    sampler = SeededDecisiveSampler()
    simulation = TournamentEngine(state, sampler).simulate_once(7)
    assert simulation.knockout_results[first_fixture.fixture_id] is official
    assert all({call[0], call[1]} != {"A1", "H3"} for call in sampler.calls)
    assert all(result.official for result in simulation.group_results["A"])


def test_only_unplayed_group_match_is_sampled(tournament_state: object) -> None:
    remaining_results = tuple(
        result
        for result in tournament_state.official_group_results  # type: ignore[attr-defined]
        if {result.team_a, result.team_b} != {"A1", "A2"}
    )
    state = replace(tournament_state, official_group_results=remaining_results)
    sampler = SeededDecisiveSampler()
    simulation = TournamentEngine(state, sampler).simulate_once(19)
    group_calls = [call for call in sampler.calls if call[2] is False]
    assert len(group_calls) == 1
    assert {group_calls[0][0], group_calls[0][1]} == {"A1", "A2"}
    locked = [
        result
        for result in simulation.group_results["A"]
        if {result.team_a, result.team_b} == {"A1", "A3"}
    ]
    assert locked[0].official is True


def test_many_runs_are_reproducible_and_probabilities_normalize(
    tournament_state: object,
) -> None:
    first = TournamentEngine(tournament_state, SeededDecisiveSampler()).simulate_many(40, 123)  # type: ignore[arg-type]
    second = TournamentEngine(tournament_state, SeededDecisiveSampler()).simulate_many(40, 123)  # type: ignore[arg-type]
    assert first == second
    assert abs(sum(team.championship_probability for team in first.teams.values()) - 1) < 1e-12
    assert all(
        abs(sum(team.group_position_probabilities) - 1) < 1e-12 for team in first.teams.values()
    )
    assert all(
        0 <= value <= 1
        for team in first.teams.values()
        for value in team.round_probabilities.values()
    )


def test_invalid_or_duplicate_48_team_state_is_rejected(tournament_state: object) -> None:
    groups = list(tournament_state.groups)  # type: ignore[attr-defined]
    groups[1] = replace(groups[1], teams=(groups[0].teams[0], *groups[1].teams[1:]))
    invalid = replace(tournament_state, groups=tuple(groups))
    with pytest.raises(TournamentValidationError, match="48 unique teams"):
        TournamentEngine(invalid, SeededDecisiveSampler())
