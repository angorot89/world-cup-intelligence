from __future__ import annotations

import random
from dataclasses import dataclass

from app.engines.tournament.models import (
    BracketPlan,
    BracketSlot,
    FixedTeamSlot,
    GroupRankSlot,
    LoserSlot,
    MatchResult,
    MatchSampler,
    QualificationResult,
    QualifiedThirdSlot,
    TournamentValidationError,
    WinnerSlot,
)


@dataclass(frozen=True, slots=True)
class BracketSimulation:
    results: dict[str, MatchResult]
    round_participants: dict[str, frozenset[str]]
    champion: str
    runner_up: str
    third_place: str | None


def _resolve_slot(
    slot: BracketSlot,
    qualification: QualificationResult,
    results: dict[str, MatchResult],
) -> str:
    if isinstance(slot, FixedTeamSlot):
        return slot.team_id
    if isinstance(slot, GroupRankSlot):
        try:
            standings = qualification.group_standings[slot.group_id]
            return standings[slot.rank - 1].team_id
        except (KeyError, IndexError) as exc:
            raise TournamentValidationError(
                f"cannot resolve group slot {slot.group_id}:{slot.rank}"
            ) from exc
    if isinstance(slot, QualifiedThirdSlot):
        if slot.group_id not in qualification.qualified_third_groups:
            raise TournamentValidationError(
                f"group {slot.group_id} did not provide a qualified third-place team"
            )
        standings = qualification.group_standings[slot.group_id]
        return standings[2].team_id
    if isinstance(slot, WinnerSlot):
        try:
            return results[slot.fixture_id].winner(require_decisive=True)  # type: ignore[return-value]
        except KeyError as exc:
            raise TournamentValidationError(
                f"fixture {slot.fixture_id} is referenced before it is resolved"
            ) from exc
    if isinstance(slot, LoserSlot):
        try:
            return results[slot.fixture_id].loser()
        except KeyError as exc:
            raise TournamentValidationError(
                f"fixture {slot.fixture_id} is referenced before it is resolved"
            ) from exc
    raise TournamentValidationError("unsupported bracket slot")


def simulate_bracket(
    plan: BracketPlan,
    qualification: QualificationResult,
    official_results: dict[str, MatchResult],
    sampler: MatchSampler,
    rng: random.Random,
) -> BracketSimulation:
    results: dict[str, MatchResult] = {}
    mutable_rounds: dict[str, set[str]] = {}
    champion: str | None = None
    runner_up: str | None = None
    third_place: str | None = None
    for fixture in plan.fixtures:
        team_a = _resolve_slot(fixture.team_a_slot, qualification, results)
        team_b = _resolve_slot(fixture.team_b_slot, qualification, results)
        if team_a == team_b:
            raise TournamentValidationError(f"fixture {fixture.fixture_id} resolves one team twice")
        mutable_rounds.setdefault(fixture.round_id, set()).update((team_a, team_b))
        result = official_results.get(fixture.fixture_id)
        if result is not None:
            if not result.official:
                raise TournamentValidationError("locked knockout results must be official")
            if result.team_a != team_a or result.team_b != team_b:
                raise TournamentValidationError(
                    f"official result participants do not match fixture {fixture.fixture_id}"
                )
        else:
            result = sampler.sample(
                team_a,
                team_b,
                knockout=True,
                random_seed=rng.getrandbits(64),
            )
        winner = result.winner(require_decisive=True)
        results[fixture.fixture_id] = result
        if fixture.championship:
            champion = winner
            runner_up = result.loser()
        if fixture.third_place:
            third_place = winner
    if champion is None or runner_up is None:
        raise TournamentValidationError("championship fixture was not resolved")
    return BracketSimulation(
        results=results,
        round_participants={key: frozenset(value) for key, value in mutable_rounds.items()},
        champion=champion,
        runner_up=runner_up,
        third_place=third_place,
    )
