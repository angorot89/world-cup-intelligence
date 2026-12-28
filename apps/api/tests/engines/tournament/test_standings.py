import random

from app.engines.tournament import (
    GroupDefinition,
    MatchResult,
    TieBreaker,
    TournamentRules,
    rank_group,
)


def test_points_goal_difference_and_head_to_head_ordering() -> None:
    group = GroupDefinition("X", ("alpha", "bravo", "charlie", "delta"))
    results = (
        MatchResult("alpha", "bravo", 1, 0),
        MatchResult("alpha", "charlie", 0, 1),
        MatchResult("alpha", "delta", 1, 0),
        MatchResult("bravo", "charlie", 1, 0),
        MatchResult("bravo", "delta", 1, 0),
        MatchResult("charlie", "delta", 0, 0),
    )
    rules = TournamentRules(
        group_count=1,
        teams_per_group=4,
        automatic_qualifiers_per_group=2,
        best_third_place_count=0,
        group_tiebreakers=(
            TieBreaker.POINTS,
            TieBreaker.GOAL_DIFFERENCE,
            TieBreaker.GOALS_FOR,
            TieBreaker.HEAD_TO_HEAD_POINTS,
            TieBreaker.LOTS,
        ),
    )
    standings = rank_group(group, results, rules, random.Random(12))
    assert [standing.team_id for standing in standings] == [
        "alpha",
        "bravo",
        "charlie",
        "delta",
    ]
    assert standings[0].points == standings[1].points == 6
    assert standings[2].points == 4
    assert standings[0].goal_difference == 1


def test_fair_play_precedes_seeded_lots() -> None:
    group = GroupDefinition("X", ("a", "b", "c", "d"))
    results = (
        MatchResult("a", "b", 0, 0, fair_play_a=0, fair_play_b=-2),
        MatchResult("a", "c", 0, 0),
        MatchResult("a", "d", 0, 0),
        MatchResult("b", "c", 0, 0),
        MatchResult("b", "d", 0, 0),
        MatchResult("c", "d", 0, 0),
    )
    rules = TournamentRules(
        group_count=1,
        teams_per_group=4,
        automatic_qualifiers_per_group=2,
        best_third_place_count=0,
        group_tiebreakers=(TieBreaker.POINTS, TieBreaker.FAIR_PLAY, TieBreaker.LOTS),
    )
    standings = rank_group(group, results, rules, random.Random(1))
    assert standings[-1].team_id == "b"
