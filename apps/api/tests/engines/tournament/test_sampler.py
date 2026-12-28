from app.engines.tournament import GoalExpectation, MatchupKey, PoissonMatchSampler


def test_poisson_sampler_is_seeded_and_knockout_draw_is_resolved() -> None:
    sampler = PoissonMatchSampler(
        {MatchupKey("one", "two"): GoalExpectation(0, 0, 0, 0)},
        {"one": 0.76, "two": 0.74},
    )
    first = sampler.sample("one", "two", knockout=True, random_seed=88)
    second = sampler.sample("one", "two", knockout=True, random_seed=88)
    assert first == second
    assert first.goals_a_90 == first.goals_b_90 == 0
    assert first.extra_time_goals_a == first.extra_time_goals_b == 0
    assert first.penalties_a != first.penalties_b
    assert first.winner(require_decisive=True) in {"one", "two"}


def test_poisson_sampler_reverses_supplied_orientation() -> None:
    sampler = PoissonMatchSampler(
        {MatchupKey("one", "two"): GoalExpectation(2.2, 0.1)},
        {"one": 0.75, "two": 0.75},
    )
    result = sampler.sample("two", "one", knockout=False, random_seed=4)
    assert result.team_a == "two"
    assert result.team_b == "one"
