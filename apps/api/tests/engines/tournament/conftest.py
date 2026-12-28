from __future__ import annotations

import random
from dataclasses import dataclass, field

import pytest

from app.engines.tournament import (
    BracketPlan,
    GroupDefinition,
    GroupRankSlot,
    KnockoutFixture,
    LoserSlot,
    MatchResult,
    QualifiedThirdSlot,
    TournamentRules,
    TournamentState,
    WinnerSlot,
)

GROUP_IDS = tuple("ABCDEFGHIJKL")


@dataclass(slots=True)
class SeededDecisiveSampler:
    calls: list[tuple[str, str, bool, int]] = field(default_factory=list)

    def sample(
        self,
        team_a: str,
        team_b: str,
        *,
        knockout: bool,
        random_seed: int,
    ) -> MatchResult:
        self.calls.append((team_a, team_b, knockout, random_seed))
        rng = random.Random(random_seed)
        if knockout:
            return (
                MatchResult(team_a, team_b, 1, 0)
                if rng.random() < 0.5
                else MatchResult(team_a, team_b, 0, 1)
            )
        return MatchResult(team_a, team_b, rng.randrange(3), rng.randrange(3))


def group_definitions() -> tuple[GroupDefinition, ...]:
    return tuple(
        GroupDefinition(group_id, tuple(f"{group_id}{rank}" for rank in range(1, 5)))
        for group_id in GROUP_IDS
    )


def locked_group_results() -> tuple[MatchResult, ...]:
    results: list[MatchResult] = []
    for group_id in GROUP_IDS:
        teams = tuple(f"{group_id}{rank}" for rank in range(1, 5))
        fair_play = {team: (0 if group_id in GROUP_IDS[:8] else -10) for team in teams}
        for left_index, team_a in enumerate(teams):
            for team_b in teams[left_index + 1 :]:
                results.append(
                    MatchResult(
                        team_a,
                        team_b,
                        1,
                        0,
                        fair_play_a=fair_play[team_a] if team_a.endswith("3") else 0,
                        fair_play_b=fair_play[team_b] if team_b.endswith("3") else 0,
                        official=True,
                    )
                )
    return tuple(results)


def bracket_plan() -> BracketPlan:
    qualifier_slots = [
        GroupRankSlot(group_id, rank) for group_id in GROUP_IDS for rank in (1, 2)
    ] + [QualifiedThirdSlot(group_id) for group_id in GROUP_IDS[:8]]
    fixtures: list[KnockoutFixture] = []
    previous_round: list[str] = []
    for index in range(16):
        fixture_id = f"r32-{index + 1}"
        fixtures.append(
            KnockoutFixture(
                fixture_id,
                "round_of_32",
                qualifier_slots[index],
                qualifier_slots[-(index + 1)],
            )
        )
        previous_round.append(fixture_id)
    for round_id, fixture_prefix in (
        ("round_of_16", "r16"),
        ("quarterfinal", "qf"),
        ("semifinal", "sf"),
    ):
        current: list[str] = []
        for index in range(0, len(previous_round), 2):
            fixture_id = f"{fixture_prefix}-{index // 2 + 1}"
            fixtures.append(
                KnockoutFixture(
                    fixture_id,
                    round_id,
                    WinnerSlot(previous_round[index]),
                    WinnerSlot(previous_round[index + 1]),
                )
            )
            current.append(fixture_id)
        previous_round = current
    fixtures.append(
        KnockoutFixture(
            "third-place",
            "third_place",
            LoserSlot(previous_round[0]),
            LoserSlot(previous_round[1]),
            third_place=True,
        )
    )
    fixtures.append(
        KnockoutFixture(
            "final",
            "final",
            WinnerSlot(previous_round[0]),
            WinnerSlot(previous_round[1]),
            championship=True,
        )
    )
    return BracketPlan(tuple(fixtures))


@pytest.fixture
def tournament_rules() -> TournamentRules:
    return TournamentRules()


@pytest.fixture
def tournament_state() -> TournamentState:
    return TournamentState(
        groups=group_definitions(),
        bracket=bracket_plan(),
        official_group_results=locked_group_results(),
    )
