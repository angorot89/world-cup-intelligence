from __future__ import annotations

import hashlib
import itertools
import random
from collections import Counter

from app.engines.tournament.bracket import simulate_bracket
from app.engines.tournament.models import (
    MatchResult,
    MatchSampler,
    SingleTournamentSimulation,
    TeamAdvancementProbability,
    TournamentRules,
    TournamentSimulationSummary,
    TournamentState,
    TournamentValidationError,
)
from app.engines.tournament.standings import qualify_groups


def _derived_seed(seed: int, *parts: object) -> int:
    payload = ":".join((str(seed), *(str(part) for part in parts))).encode()
    return int.from_bytes(hashlib.blake2b(payload, digest_size=8).digest(), "big")


class TournamentEngine:
    def __init__(
        self,
        state: TournamentState,
        sampler: MatchSampler,
        rules: TournamentRules | None = None,
    ) -> None:
        self.state = state
        self.sampler = sampler
        self.rules = rules or TournamentRules()
        self._validate_state()
        self._official_group_lookup = self._build_official_group_lookup()

    def _validate_state(self) -> None:
        if len(self.state.groups) != self.rules.group_count:
            raise TournamentValidationError(
                f"expected {self.rules.group_count} groups, received {len(self.state.groups)}"
            )
        group_ids = [group.group_id for group in self.state.groups]
        if len(set(group_ids)) != len(group_ids):
            raise TournamentValidationError("group identifiers must be unique")
        all_teams = [team for group in self.state.groups for team in group.teams]
        if any(len(group.teams) != self.rules.teams_per_group for group in self.state.groups):
            raise TournamentValidationError(
                f"each group must contain {self.rules.teams_per_group} teams"
            )
        if len(all_teams) != self.rules.team_count or len(set(all_teams)) != len(all_teams):
            raise TournamentValidationError(
                f"tournament must contain {self.rules.team_count} unique teams"
            )
        if self.rules.qualifier_count != 32:
            raise TournamentValidationError(
                "the configured 48-team tournament must resolve 32 knockout qualifiers"
            )
        if any(not result.official for result in self.state.official_group_results):
            raise TournamentValidationError("locked group results must be official")
        if any(not result.official for result in self.state.official_knockout_results.values()):
            raise TournamentValidationError("locked knockout results must be official")

    def _build_official_group_lookup(self) -> dict[tuple[str, frozenset[str]], MatchResult]:
        lookup: dict[tuple[str, frozenset[str]], MatchResult] = {}
        team_to_group = {
            team: group.group_id for group in self.state.groups for team in group.teams
        }
        for result in self.state.official_group_results:
            group_a = team_to_group.get(result.team_a)
            group_b = team_to_group.get(result.team_b)
            if group_a is None or group_a != group_b:
                raise TournamentValidationError("official group result has invalid participants")
            key = (group_a, frozenset((result.team_a, result.team_b)))
            if key in lookup:
                raise TournamentValidationError("duplicate official group result")
            lookup[key] = result
        return lookup

    def simulate_once(self, seed: int) -> SingleTournamentSimulation:
        rng = random.Random(seed)
        group_results: dict[str, tuple[MatchResult, ...]] = {}
        for group in self.state.groups:
            results: list[MatchResult] = []
            for team_a, team_b in itertools.combinations(group.teams, 2):
                official = self._official_group_lookup.get(
                    (group.group_id, frozenset((team_a, team_b)))
                )
                if official is not None:
                    result = official
                else:
                    result = self.sampler.sample(
                        team_a,
                        team_b,
                        knockout=False,
                        random_seed=rng.getrandbits(64),
                    )
                if result.team_a not in {team_a, team_b} or {
                    result.team_a,
                    result.team_b,
                } != {team_a, team_b}:
                    raise TournamentValidationError("sampler returned the wrong group participants")
                results.append(result)
            group_results[group.group_id] = tuple(results)

        qualification = qualify_groups(self.state.groups, group_results, self.rules, rng)
        bracket = simulate_bracket(
            self.state.bracket,
            qualification,
            dict(self.state.official_knockout_results),
            self.sampler,
            rng,
        )
        return SingleTournamentSimulation(
            seed=seed,
            group_results=group_results,
            qualification=qualification,
            knockout_results=bracket.results,
            round_participants=bracket.round_participants,
            champion=bracket.champion,
            runner_up=bracket.runner_up,
            third_place=bracket.third_place,
        )

    def simulate_many(self, simulation_count: int, seed: int) -> TournamentSimulationSummary:
        if simulation_count < 1:
            raise TournamentValidationError("simulation_count must be positive")
        all_teams = tuple(sorted(team for group in self.state.groups for team in group.teams))
        position_counts: dict[str, Counter[int]] = {team: Counter() for team in all_teams}
        round_counts: dict[str, Counter[str]] = {team: Counter() for team in all_teams}
        champion_counts: Counter[str] = Counter()
        runner_up_counts: Counter[str] = Counter()
        third_counts: Counter[str] = Counter()
        known_rounds: set[str] = set()

        for run_index in range(simulation_count):
            simulation = self.simulate_once(_derived_seed(seed, run_index))
            for standings in simulation.qualification.group_standings.values():
                for standing in standings:
                    position_counts[standing.team_id][standing.rank] += 1
            for round_id, participants in simulation.round_participants.items():
                known_rounds.add(round_id)
                for team in participants:
                    round_counts[team][round_id] += 1
            champion_counts[simulation.champion] += 1
            runner_up_counts[simulation.runner_up] += 1
            if simulation.third_place is not None:
                third_counts[simulation.third_place] += 1

        denominator = float(simulation_count)
        teams = {
            team: TeamAdvancementProbability(
                team_id=team,
                group_position_probabilities=tuple(
                    position_counts[team][position] / denominator
                    for position in range(1, self.rules.teams_per_group + 1)
                ),
                round_probabilities={
                    round_id: round_counts[team][round_id] / denominator
                    for round_id in sorted(known_rounds)
                },
                championship_probability=champion_counts[team] / denominator,
                runner_up_probability=runner_up_counts[team] / denominator,
                third_place_probability=third_counts[team] / denominator,
            )
            for team in all_teams
        }
        return TournamentSimulationSummary(
            seed=seed,
            simulation_count=simulation_count,
            teams=teams,
        )
