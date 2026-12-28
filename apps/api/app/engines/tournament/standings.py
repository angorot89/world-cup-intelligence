from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass

from app.engines.tournament.models import (
    GroupDefinition,
    GroupStanding,
    MatchResult,
    QualificationResult,
    TieBreaker,
    TournamentRules,
    TournamentValidationError,
)


@dataclass(slots=True)
class _TeamRecord:
    played: int = 0
    wins: int = 0
    draws: int = 0
    losses: int = 0
    goals_for: int = 0
    goals_against: int = 0
    points: int = 0
    fair_play: int = 0

    @property
    def goal_difference(self) -> int:
        return self.goals_for - self.goals_against


def _accumulate(
    team_ids: tuple[str, ...],
    results: tuple[MatchResult, ...],
    rules: TournamentRules,
) -> dict[str, _TeamRecord]:
    records = {team_id: _TeamRecord() for team_id in team_ids}
    for result in results:
        if result.team_a not in records or result.team_b not in records:
            raise TournamentValidationError("group result references a team outside its group")
        a = records[result.team_a]
        b = records[result.team_b]
        a.played += 1
        b.played += 1
        a.goals_for += result.goals_a_90
        a.goals_against += result.goals_b_90
        b.goals_for += result.goals_b_90
        b.goals_against += result.goals_a_90
        a.fair_play += result.fair_play_a
        b.fair_play += result.fair_play_b
        if result.goals_a_90 > result.goals_b_90:
            a.wins += 1
            b.losses += 1
            a.points += rules.win_points
            b.points += rules.loss_points
        elif result.goals_b_90 > result.goals_a_90:
            b.wins += 1
            a.losses += 1
            b.points += rules.win_points
            a.points += rules.loss_points
        else:
            a.draws += 1
            b.draws += 1
            a.points += rules.draw_points
            b.points += rules.draw_points
    return records


def _criterion_values(
    criterion: TieBreaker,
    cohort: tuple[str, ...],
    global_records: dict[str, _TeamRecord],
    results: tuple[MatchResult, ...],
    rules: TournamentRules,
    lots: dict[str, float],
) -> dict[str, int | float]:
    if criterion == TieBreaker.POINTS:
        return {team: global_records[team].points for team in cohort}
    if criterion == TieBreaker.GOAL_DIFFERENCE:
        return {team: global_records[team].goal_difference for team in cohort}
    if criterion == TieBreaker.GOALS_FOR:
        return {team: global_records[team].goals_for for team in cohort}
    if criterion == TieBreaker.FAIR_PLAY:
        return {team: global_records[team].fair_play for team in cohort}
    if criterion == TieBreaker.LOTS:
        return {team: lots[team] for team in cohort}
    mini_results = tuple(
        result for result in results if result.team_a in cohort and result.team_b in cohort
    )
    mini_records = _accumulate(cohort, mini_results, rules)
    if criterion == TieBreaker.HEAD_TO_HEAD_POINTS:
        return {team: mini_records[team].points for team in cohort}
    if criterion == TieBreaker.HEAD_TO_HEAD_GOAL_DIFFERENCE:
        return {team: mini_records[team].goal_difference for team in cohort}
    if criterion == TieBreaker.HEAD_TO_HEAD_GOALS_FOR:
        return {team: mini_records[team].goals_for for team in cohort}
    raise TournamentValidationError(f"unsupported tiebreak criterion: {criterion}")


def _rank_teams(
    team_ids: tuple[str, ...],
    records: dict[str, _TeamRecord],
    results: tuple[MatchResult, ...],
    criteria: tuple[TieBreaker, ...],
    rules: TournamentRules,
    rng: random.Random,
) -> tuple[str, ...]:
    lots = {team: rng.random() for team in sorted(team_ids)}
    cohorts: list[tuple[str, ...]] = [tuple(sorted(team_ids))]
    for criterion in criteria:
        next_cohorts: list[tuple[str, ...]] = []
        for cohort in cohorts:
            if len(cohort) == 1:
                next_cohorts.append(cohort)
                continue
            values = _criterion_values(criterion, cohort, records, results, rules, lots)
            buckets: dict[int | float, list[str]] = {}
            for team in cohort:
                buckets.setdefault(values[team], []).append(team)
            for value in sorted(buckets, reverse=True):
                next_cohorts.append(tuple(sorted(buckets[value])))
        cohorts = next_cohorts
    return tuple(team for cohort in cohorts for team in cohort)


def rank_group(
    group: GroupDefinition,
    results: tuple[MatchResult, ...],
    rules: TournamentRules,
    rng: random.Random,
) -> tuple[GroupStanding, ...]:
    records = _accumulate(group.teams, results, rules)
    order = _rank_teams(
        group.teams,
        records,
        results,
        rules.group_tiebreakers,
        rules,
        rng,
    )
    return tuple(
        GroupStanding(
            group_id=group.group_id,
            team_id=team_id,
            rank=rank,
            played=records[team_id].played,
            wins=records[team_id].wins,
            draws=records[team_id].draws,
            losses=records[team_id].losses,
            goals_for=records[team_id].goals_for,
            goals_against=records[team_id].goals_against,
            goal_difference=records[team_id].goal_difference,
            points=records[team_id].points,
            fair_play=records[team_id].fair_play,
        )
        for rank, team_id in enumerate(order, start=1)
    )


def _rank_thirds(
    thirds: tuple[GroupStanding, ...],
    criteria: tuple[TieBreaker, ...],
    rng: random.Random,
) -> tuple[GroupStanding, ...]:
    lots = {standing.team_id: rng.random() for standing in sorted(thirds, key=lambda s: s.team_id)}
    getters: dict[TieBreaker, Callable[[GroupStanding], int | float]] = {
        TieBreaker.POINTS: lambda standing: standing.points,
        TieBreaker.GOAL_DIFFERENCE: lambda standing: standing.goal_difference,
        TieBreaker.GOALS_FOR: lambda standing: standing.goals_for,
        TieBreaker.FAIR_PLAY: lambda standing: standing.fair_play,
        TieBreaker.LOTS: lambda standing: lots[standing.team_id],
    }
    unsupported = set(criteria) - set(getters)
    if unsupported:
        raise TournamentValidationError(
            f"third-place ranking cannot use: {', '.join(sorted(unsupported))}"
        )
    return tuple(
        sorted(
            thirds,
            key=lambda standing: tuple(getters[item](standing) for item in criteria),
            reverse=True,
        )
    )


def qualify_groups(
    groups: tuple[GroupDefinition, ...],
    results_by_group: dict[str, tuple[MatchResult, ...]],
    rules: TournamentRules,
    rng: random.Random,
) -> QualificationResult:
    standings = {
        group.group_id: rank_group(group, results_by_group[group.group_id], rules, rng)
        for group in groups
    }
    automatic = tuple(
        standing.team_id
        for group in groups
        for standing in standings[group.group_id][: rules.automatic_qualifiers_per_group]
    )
    third_rank = rules.automatic_qualifiers_per_group
    thirds = tuple(standings[group.group_id][third_rank] for group in groups)
    ranked_thirds = _rank_thirds(thirds, rules.third_place_tiebreakers, rng)
    qualified_third_standings = ranked_thirds[: rules.best_third_place_count]
    return QualificationResult(
        group_standings=standings,
        automatic_qualifiers=automatic,
        qualified_thirds=tuple(item.team_id for item in qualified_third_standings),
        qualified_third_groups=frozenset(item.group_id for item in qualified_third_standings),
    )
