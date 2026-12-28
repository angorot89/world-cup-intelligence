from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from app.core.errors import AppError
from app.models.competition import Match, OfficialResult, Team, Tournament
from app.models.intelligence import MatchPrediction, SimulationEvent, SimulationRun
from app.repositories.product import MatchCatalogRecord, MatchSourceRecord, ProductRepository
from app.schemas.product import (
    AggregatePrediction,
    BacktestCandidate,
    BacktestCandidateList,
    BracketMatchRead,
    BracketSlotRead,
    Coordinate,
    CoverageGap,
    GroupStandingRead,
    HeadToHeadMatch,
    HeadToHeadRead,
    MatchAvailability,
    MatchDetail,
    MatchFactEvidence,
    MatchLineups,
    MatchList,
    MatchScore,
    MatchSources,
    MatchSummary,
    PredictionList,
    PredictionRead,
    ProbabilityTriple,
    ProviderList,
    ProviderRead,
    ScorelineProbability,
    SimulationEventRead,
    SimulationPlayerState,
    SimulationRead,
    SimulationStatisticsRead,
    SourceHealthList,
    SourceHealthRead,
    SourceReference,
    TeamAdvancementRead,
    TeamSummary,
    TournamentBracket,
    TournamentGroupRead,
    TournamentGroups,
    TournamentList,
    TournamentProbabilities,
    TournamentState,
    TournamentSummary,
)


def not_found(resource: str) -> AppError:
    return AppError(
        status_code=status.HTTP_404_NOT_FOUND,
        code=f"{resource}_not_found",
        title=f"{resource.replace('_', ' ').title()} not found",
        detail=f"The requested {resource.replace('_', ' ')} does not exist",
    )


def prerequisites_missing(detail: str, *, missing: list[str]) -> AppError:
    return AppError(
        status_code=status.HTTP_409_CONFLICT,
        code="model_prerequisites_missing",
        title="Model prerequisites missing",
        detail=detail,
        metadata={"missing": missing},
    )


def team_read(team: Team | None) -> TeamSummary | None:
    if team is None:
        return None
    return TeamSummary.model_validate(team)


def tournament_read(tournament: Tournament) -> TournamentSummary:
    return TournamentSummary.model_validate(tournament)


def score_read(result: OfficialResult | None) -> MatchScore | None:
    return MatchScore.model_validate(result) if result is not None else None


def source_read(record: MatchSourceRecord) -> SourceReference:
    return SourceReference(
        observation_id=record.observation.id,
        provider_key=record.provider.key,
        provider_name=record.provider.display_name,
        source_name=record.source.display_name,
        fact_type=record.observation.fact_type,
        published_at=record.observation.published_at,
        first_observed_at=record.observation.first_observed_at,
        fetched_at=record.fetch.fetched_at,
        confidence=record.observation.confidence,
        attribution=record.provider.attribution or record.source.required_attribution,
        raw_sha256=record.raw.sha256,
    )


def _participants(
    match: Match, teams: dict[uuid.UUID, Team]
) -> tuple[Team | None, Team | None, str | None, str | None]:
    by_side = {participant.side: participant for participant in match.participants}
    participant_a = by_side.get("A")
    participant_b = by_side.get("B")
    team_a = teams.get(participant_a.team_id) if participant_a and participant_a.team_id else None
    team_b = teams.get(participant_b.team_id) if participant_b and participant_b.team_id else None
    return (
        team_a,
        team_b,
        participant_a.source_slot if participant_a else None,
        participant_b.source_slot if participant_b else None,
    )


def match_summary(
    record: MatchCatalogRecord,
    teams: dict[uuid.UUID, Team],
    result: OfficialResult | None,
) -> MatchSummary:
    team_a, team_b, source_a, source_b = _participants(record.match, teams)
    return MatchSummary(
        id=record.match.id,
        tournament_id=record.match.tournament_id,
        stage_id=record.match.stage_id,
        group_id=record.match.group_id,
        kickoff_at=record.match.kickoff_at,
        status=record.match.status,
        round_label=record.match.round_label,
        neutral_venue=record.match.neutral_venue,
        team_a=team_read(team_a),
        team_b=team_read(team_b),
        source_slot_a=source_a,
        source_slot_b=source_b,
        score=score_read(result),
    )


class ProductQueryService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repository = ProductRepository(session)

    async def tournaments(self, *, page: int, page_size: int) -> TournamentList:
        rows, total = await self.repository.list_tournaments(page=page, page_size=page_size)
        return TournamentList(
            items=[tournament_read(row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def current_tournament(self) -> TournamentSummary:
        tournament = await self.repository.get_current_tournament()
        if tournament is None:
            raise prerequisites_missing(
                "No source-backed tournament has been ingested",
                missing=["tournament"],
            )
        return tournament_read(tournament)

    async def tournament(self, tournament_id: uuid.UUID) -> TournamentSummary:
        tournament = await self.repository.get_tournament(tournament_id)
        if tournament is None:
            raise not_found("tournament")
        return tournament_read(tournament)

    async def matches(
        self,
        *,
        page: int,
        page_size: int,
        tournament_id: uuid.UUID | None = None,
        match_status: str | None = None,
        team_id: uuid.UUID | None = None,
        search: str | None = None,
        stage: str | None = None,
        confidence: str | None = None,
        scope: str | None = None,
        before: datetime | None = None,
        after: datetime | None = None,
        include_results: bool = True,
    ) -> MatchList:
        if scope == "historical" and before is None:
            before = datetime.now(UTC)
        if scope == "current" and tournament_id is None:
            current = await self.repository.get_current_tournament()
            tournament_id = current.id if current is not None else None
        records, total = await self.repository.list_matches(
            page=page,
            page_size=page_size,
            tournament_id=tournament_id,
            status=match_status,
            team_id=team_id,
            search=search,
            stage=stage,
            confidence=confidence,
            before=before,
            after=after,
        )
        team_ids = {
            participant.team_id
            for record in records
            for participant in record.match.participants
            if participant.team_id is not None
        }
        teams = await self.repository.teams_by_ids(team_ids)
        results = (
            await self.repository.official_results_for_matches(
                {record.match.id for record in records}
            )
            if include_results
            else {}
        )
        return MatchList(
            items=[
                match_summary(record, teams, results.get(record.match.id))
                for record in records
            ],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def match(self, match_id: uuid.UUID) -> MatchDetail:
        record = await self.repository.get_match(match_id)
        if record is None:
            raise not_found("match")
        team_ids = {
            participant.team_id
            for participant in record.match.participants
            if participant.team_id is not None
        }
        teams = await self.repository.teams_by_ids(team_ids)
        result = (
            await self.repository.official_results_for_matches({match_id})
        ).get(match_id)
        summary = match_summary(record, teams, result)
        return MatchDetail(
            **summary.model_dump(),
            tournament=tournament_read(record.tournament),
            stage_code=record.stage.code,
            stage_name=record.stage.name,
            group_code=record.group.code if record.group else None,
            venue_name=record.venue.name if record.venue else None,
            venue_city=record.venue.city if record.venue else None,
        )

    async def sources(self, match_id: uuid.UUID) -> MatchSources:
        if await self.repository.get_match(match_id) is None:
            raise not_found("match")
        records = await self.repository.match_sources(match_id)
        items = [source_read(record) for record in records]
        return MatchSources(match_id=match_id, items=items, total=len(items))

    @staticmethod
    def _fact_evidence(record: MatchSourceRecord) -> MatchFactEvidence:
        return MatchFactEvidence(
            observation_id=record.observation.id,
            fact_type=record.observation.fact_type,
            data_class=record.observation.data_class,
            payload=record.observation.payload,
            source=source_read(record),
            is_synthetic=record.observation.is_synthetic,
        )

    async def lineups(self, match_id: uuid.UUID) -> MatchLineups:
        if await self.repository.get_match(match_id) is None:
            raise not_found("match")
        records = await self.repository.match_sources(match_id, fact_terms=("lineup",))
        items = [self._fact_evidence(record) for record in records]
        gaps = (
            []
            if items
            else [
                CoverageGap(
                    code="lineup_data_unavailable",
                    detail="No source-backed lineup observation is available for this match",
                    required_fact_types=["match.lineup", "match.confirmed_lineup"],
                )
            ]
        )
        return MatchLineups(
            match_id=match_id,
            items=items,
            total=len(items),
            coverage_gaps=gaps,
        )

    async def availability(self, match_id: uuid.UUID) -> MatchAvailability:
        if await self.repository.get_match(match_id) is None:
            raise not_found("match")
        records = await self.repository.match_sources(
            match_id, fact_terms=("availability", "injury", "suspension")
        )
        items = [self._fact_evidence(record) for record in records]
        gaps = (
            []
            if items
            else [
                CoverageGap(
                    code="availability_data_unavailable",
                    detail=(
                        "No source-backed player availability observation is available "
                        "for this match"
                    ),
                    required_fact_types=[
                        "match.player_availability",
                        "player.injury",
                        "player.suspension",
                    ],
                )
            ]
        )
        return MatchAvailability(
            match_id=match_id,
            items=items,
            total=len(items),
            coverage_gaps=gaps,
        )

    async def head_to_head(self, match_id: uuid.UUID, *, limit: int) -> HeadToHeadRead:
        record = await self.repository.get_match(match_id)
        if record is None:
            raise not_found("match")
        participant_ids = {
            participant.team_id
            for participant in record.match.participants
            if participant.team_id is not None
        }
        teams = await self.repository.teams_by_ids(participant_ids)
        team_a, team_b, _, _ = _participants(record.match, teams)
        cutoff_at = record.match.kickoff_at
        if team_a is None or team_b is None:
            return HeadToHeadRead(
                match_id=match_id,
                team_a_id=team_a.id if team_a else None,
                team_b_id=team_b.id if team_b else None,
                cutoff_at=cutoff_at,
                items=[],
                total=0,
                coverage_gaps=[
                    CoverageGap(
                        code="participants_unresolved",
                        detail=(
                            "Both canonical match participants must be resolved before "
                            "head-to-head history can be selected"
                        ),
                    )
                ],
            )
        history, total = await self.repository.historical_head_to_head(
            team_a_id=team_a.id,
            team_b_id=team_b.id,
            cutoff_at=cutoff_at,
            limit=limit,
        )
        items = [HeadToHeadMatch.model_validate(item) for item in history]
        gaps = (
            []
            if items
            else [
                CoverageGap(
                    code="head_to_head_data_unavailable",
                    detail=(
                        "No mapped source-backed meetings available before this match's "
                        "prediction cutoff"
                    ),
                    required_fact_types=["match.historical_result"],
                )
            ]
        )
        return HeadToHeadRead(
            match_id=match_id,
            team_a_id=team_a.id,
            team_b_id=team_b.id,
            cutoff_at=cutoff_at,
            items=items,
            total=total,
            coverage_gaps=gaps,
        )

    async def prediction_read(self, prediction: MatchPrediction) -> PredictionRead:
        publication = await self.repository.latest_publication(prediction.id)
        scorelines = [
            ScorelineProbability.model_validate(item)
            for item in prediction.scoreline_distribution
        ]
        return PredictionRead(
            id=prediction.id,
            match_id=prediction.match_id,
            data_snapshot_id=prediction.data_snapshot_id,
            feature_snapshot_id=prediction.feature_snapshot_id,
            model_version_id=prediction.model_version_id,
            leakage_validation_id=prediction.leakage_validation_id,
            cutoff_at=prediction.cutoff_at,
            knowledge_mode=prediction.knowledge_mode,
            seed=prediction.seed,
            probabilities=ProbabilityTriple(
                win_a=prediction.win_a,
                draw=prediction.draw,
                win_b=prediction.win_b,
            ),
            qualify_a=prediction.qualify_a,
            qualify_b=prediction.qualify_b,
            expected_goals_a=prediction.expected_goals_a,
            expected_goals_b=prediction.expected_goals_b,
            both_teams_score=prediction.both_teams_score,
            over_2_5=prediction.over_2_5,
            clean_sheet_a=prediction.clean_sheet_a,
            clean_sheet_b=prediction.clean_sheet_b,
            scoreline_distribution=scorelines,
            component_outputs=prediction.component_outputs,
            confidence=prediction.confidence,
            data_completeness=prediction.data_completeness,
            model_disagreement=prediction.model_disagreement,
            coverage_gaps=prediction.coverage_gaps,
            explanation=prediction.explanation,
            configuration_sha256=prediction.configuration_sha256,
            code_revision=prediction.code_revision,
            locked_at=prediction.locked_at,
            created_at=prediction.created_at,
            publication_revision=publication.revision if publication else None,
            published_at=publication.published_at if publication else None,
        )

    async def latest_prediction(self, match_id: uuid.UUID) -> PredictionRead:
        if await self.repository.get_match(match_id) is None:
            raise not_found("match")
        prediction = await self.repository.latest_prediction(match_id)
        if prediction is None:
            raise prerequisites_missing(
                "No immutable prediction is available for this match",
                missing=["feature_snapshot", "validated_model", "leakage_validation"],
            )
        return await self.prediction_read(prediction)

    async def prediction_history(
        self, match_id: uuid.UUID, *, page: int, page_size: int
    ) -> PredictionList:
        if await self.repository.get_match(match_id) is None:
            raise not_found("match")
        predictions, total = await self.repository.list_predictions(
            match_id, page=page, page_size=page_size
        )
        return PredictionList(
            items=[await self.prediction_read(item) for item in predictions],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def groups(self, tournament_id: uuid.UUID) -> TournamentGroups:
        if await self.repository.get_tournament(tournament_id) is None:
            raise not_found("tournament")
        groups = await self.repository.list_groups(tournament_id)
        memberships = await self.repository.memberships_for_groups(
            {group.id for group in groups}
        )
        standings = await self.repository.latest_standings_for_groups(
            {group.id for group in groups}
        )
        team_ids = {
            membership.team_id for membership in memberships
        } | {standing.team_id for standing in standings}
        teams = await self.repository.teams_by_ids(team_ids)
        memberships_by_group: dict[uuid.UUID, list[Team]] = {}
        for membership in memberships:
            team = teams.get(membership.team_id)
            if team is not None:
                memberships_by_group.setdefault(membership.group_id, []).append(team)
        standings_by_group: dict[uuid.UUID, list[GroupStandingRead]] = {}
        for standing in standings:
            team = teams.get(standing.team_id)
            if team is None:
                continue
            standings_by_group.setdefault(standing.group_id, []).append(
                GroupStandingRead(
                    team=TeamSummary.model_validate(team),
                    position=standing.position,
                    played=standing.played,
                    won=standing.won,
                    drawn=standing.drawn,
                    lost=standing.lost,
                    goals_for=standing.goals_for,
                    goals_against=standing.goals_against,
                    goal_difference=standing.goals_for - standing.goals_against,
                    points=standing.points,
                    as_of=standing.as_of,
                    tiebreak_detail=standing.tiebreak_detail,
                )
            )
        items = [
            TournamentGroupRead(
                id=group.id,
                code=group.code,
                name=group.name,
                teams=[
                    TeamSummary.model_validate(team)
                    for team in sorted(
                        memberships_by_group.get(group.id, []), key=lambda item: item.name
                    )
                ],
                standings=sorted(
                    standings_by_group.get(group.id, []), key=lambda item: item.position
                ),
            )
            for group in groups
        ]
        return TournamentGroups(tournament_id=tournament_id, items=items, total=len(items))

    async def bracket(self, tournament_id: uuid.UUID) -> TournamentBracket:
        matches, _ = await self.repository.list_matches(
            page=1, page_size=200, tournament_id=tournament_id
        )
        slots = await self.repository.knockout_slots(tournament_id)
        match_lookup = {record.match.id: record for record in matches}
        resolved_ids = {slot.resolved_team_id for slot in slots if slot.resolved_team_id}
        teams = await self.repository.teams_by_ids(resolved_ids)
        results = await self.repository.official_results_for_matches(set(match_lookup))
        slots_by_match: dict[uuid.UUID, list[BracketSlotRead]] = {}
        for slot in slots:
            slots_by_match.setdefault(slot.match_id, []).append(
                BracketSlotRead(
                    side=slot.side,
                    source_slot=slot.source_slot,
                    resolved_team=team_read(
                        teams.get(slot.resolved_team_id) if slot.resolved_team_id else None
                    ),
                    resolved_at=slot.resolved_at,
                )
            )
        rounds: dict[str, list[BracketMatchRead]] = {}
        for match_id, match_slots in slots_by_match.items():
            record = match_lookup.get(match_id)
            if record is None:
                continue
            participant_ids = {
                participant.team_id
                for participant in record.match.participants
                if participant.team_id is not None
            }
            participant_teams = await self.repository.teams_by_ids(participant_ids)
            label = record.match.round_label or record.stage.name
            rounds.setdefault(label, []).append(
                BracketMatchRead(
                    match=match_summary(record, participant_teams, results.get(match_id)),
                    slots=sorted(match_slots, key=lambda item: item.side),
                )
            )
        return TournamentBracket(tournament_id=tournament_id, rounds=rounds)

    async def state(self, tournament_id: uuid.UUID) -> TournamentState:
        tournament = await self.repository.get_tournament(tournament_id)
        if tournament is None:
            raise not_found("tournament")
        matches = await self.matches(
            page=1, page_size=200, tournament_id=tournament_id, include_results=True
        )
        groups = await self.groups(tournament_id)
        bracket = await self.bracket(tournament_id)
        return TournamentState(
            tournament=tournament_read(tournament),
            matches=matches.items,
            groups=groups.items,
            bracket=bracket,
            completed_matches=sum(item.score is not None for item in matches.items),
            total_matches=matches.total,
            as_of=datetime.now(UTC),
        )

    async def tournament_probabilities(
        self, tournament_id: uuid.UUID
    ) -> TournamentProbabilities:
        found = await self.repository.latest_tournament_summary(tournament_id)
        if found is None:
            raise prerequisites_missing(
                "No completed tournament simulation is available",
                missing=["tournament_simulation"],
            )
        summary, run = found
        probabilities = await self.repository.advancement_probabilities(summary.id)
        teams = await self.repository.teams_by_ids({item.team_id for item in probabilities})
        items = [
            TeamAdvancementRead(
                team=TeamSummary.model_validate(teams[item.team_id]),
                round_of_32=item.round_of_32,
                round_of_16=item.round_of_16,
                quarterfinal=item.quarterfinal,
                semifinal=item.semifinal,
                final=item.final,
                third_place=item.third_place,
                champion=item.champion,
                group_position_probabilities=item.group_position_probabilities,
            )
            for item in probabilities
            if item.team_id in teams
        ]
        return TournamentProbabilities(
            tournament_id=tournament_id,
            simulation_id=run.id,
            seed=run.seed,
            iterations=run.iterations,
            state_snapshot_sha256=summary.state_snapshot_sha256,
            created_at=summary.created_at,
            teams=items,
        )

    @staticmethod
    def _coordinate(value: dict[str, float] | None) -> Coordinate | None:
        return Coordinate.model_validate(value) if value is not None else None

    @staticmethod
    def _player_state(value: dict[str, Any]) -> SimulationPlayerState:
        position_value = value.get("position")
        if not isinstance(position_value, dict):
            raise ValueError("persisted player state has no structured position")
        shirt_number = value.get("shirt_number", value.get("shirtNumber"))
        if isinstance(shirt_number, bool) or not isinstance(shirt_number, int):
            raise ValueError("persisted player state has no integer shirt number")
        return SimulationPlayerState(
            player_id=str(value.get("player_id", value.get("playerId"))),
            team_id=str(value.get("team_id", value.get("teamId"))),
            shirt_number=shirt_number,
            role=str(value["role"]),
            position=Coordinate.model_validate(position_value),
            fatigue=float(value["fatigue"]),
            yellow_cards=int(value.get("yellow_cards", value.get("yellowCards", 0))),
        )

    def event_read(self, event: SimulationEvent) -> SimulationEventRead:
        return SimulationEventRead(
            id=event.id,
            sequence=event.sequence,
            event_key=event.event_key,
            match_second=event.match_second,
            event_type=event.event_type,
            acting_team_key=event.acting_team_key,
            acting_player_key=event.acting_player_key,
            secondary_player_key=event.secondary_player_key,
            start=self._coordinate(event.start_coordinates),
            end=self._coordinate(event.end_coordinates),
            ball_start=self._coordinate(event.ball_start_coordinates),
            ball_end=self._coordinate(event.ball_end_coordinates),
            duration_ms=event.duration_ms,
            outcome=event.outcome,
            xg=event.xg,
            score_a=event.score_a,
            score_b=event.score_b,
            commentary_token=event.commentary_token,
            importance=event.importance,
            player_states=[self._player_state(item) for item in event.player_states],
        )

    async def simulation_read(self, simulation: SimulationRun) -> SimulationRead:
        events = await self.repository.simulation_events(simulation.id)
        statistics = await self.repository.simulation_statistics(simulation.id)
        prediction = (
            await self.repository.get_prediction(simulation.prediction_id)
            if simulation.prediction_id
            else None
        )
        aggregate = (
            AggregatePrediction(
                prediction_id=prediction.id,
                probabilities=ProbabilityTriple(
                    win_a=prediction.win_a,
                    draw=prediction.draw,
                    win_b=prediction.win_b,
                ),
                expected_goals_a=prediction.expected_goals_a,
                expected_goals_b=prediction.expected_goals_b,
                confidence=prediction.confidence,
            )
            if prediction
            else None
        )
        result = simulation.result or {}
        score_a_value = result.get("score_a", result.get("scoreA"))
        score_b_value = result.get("score_b", result.get("scoreB"))
        if events:
            score_a_value = events[-1].score_a
            score_b_value = events[-1].score_b
        return SimulationRead(
            id=simulation.id,
            match_id=simulation.match_id,
            tournament_id=simulation.tournament_id,
            prediction_id=simulation.prediction_id,
            run_type=simulation.run_type,
            mode=simulation.mode,
            seed=simulation.seed,
            iterations=simulation.iterations,
            engine_version=simulation.engine_version,
            status=simulation.status,
            score_a=int(score_a_value) if score_a_value is not None else None,
            score_b=int(score_b_value) if score_b_value is not None else None,
            events=[self.event_read(event) for event in events],
            statistics=[
                SimulationStatisticsRead(
                    team_key=item.team_key, statistics=item.statistics
                )
                for item in statistics
            ],
            aggregate_prediction=aggregate,
            result=simulation.result,
            error_detail=simulation.error_detail,
            created_at=simulation.created_at,
            started_at=simulation.started_at,
            completed_at=simulation.completed_at,
        )

    async def simulation(self, simulation_id: uuid.UUID) -> SimulationRead:
        simulation = await self.repository.get_simulation(simulation_id)
        if simulation is None:
            raise not_found("simulation")
        return await self.simulation_read(simulation)

    async def latest_tournament_simulation(
        self, tournament_id: uuid.UUID
    ) -> SimulationRead:
        simulation = await self.repository.latest_tournament_simulation(tournament_id)
        if simulation is None:
            raise prerequisites_missing(
                "No tournament simulation has been requested",
                missing=["tournament_simulation"],
            )
        return await self.simulation_read(simulation)

    async def backtest_candidates(
        self, *, page: int, page_size: int
    ) -> BacktestCandidateList:
        records, total = await self.repository.list_matches(
            page=page, page_size=page_size, before=datetime.now(UTC)
        )
        team_ids = {
            participant.team_id
            for record in records
            for participant in record.match.participants
            if participant.team_id is not None
        }
        teams = await self.repository.teams_by_ids(team_ids)
        items: list[BacktestCandidate] = []
        for record in records:
            team_a, team_b, _, _ = _participants(record.match, teams)
            items.append(
                BacktestCandidate(
                    id=record.match.id,
                    tournament_id=record.match.tournament_id,
                    kickoff_at=record.match.kickoff_at,
                    round_label=record.match.round_label,
                    team_a=team_read(team_a),
                    team_b=team_read(team_b),
                    prediction_available=(
                        await self.repository.latest_prediction(record.match.id)
                    )
                    is not None,
                )
            )
        return BacktestCandidateList(
            items=items, total=total, page=page, page_size=page_size
        )

    async def providers(self, *, page: int, page_size: int) -> ProviderList:
        records, total = await self.repository.providers(page=page, page_size=page_size)
        return ProviderList(
            items=[
                ProviderRead(
                    id=record.provider.id,
                    key=record.provider.key,
                    display_name=record.provider.display_name,
                    kind=record.provider.kind,
                    priority=record.provider.priority,
                    environment_scope=record.provider.environment_scope,
                    enabled=record.provider.enabled,
                    capabilities=record.provider.capabilities,
                    license_name=record.provider.license_name,
                    license_url=record.provider.license_url,
                    attribution=record.provider.attribution,
                    adapter_version=record.provider.adapter_version,
                    admin_disabled_at=record.provider.admin_disabled_at,
                    admin_disabled_reason=record.provider.admin_disabled_reason,
                    latest_health_status=record.health.status if record.health else None,
                    latest_health_checked_at=(record.health.checked_at if record.health else None),
                )
                for record in records
            ],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def source_health(
        self, *, page: int, page_size: int, provider_id: uuid.UUID | None
    ) -> SourceHealthList:
        rows, total = await self.repository.list_source_health(
            page=page, page_size=page_size, provider_id=provider_id
        )
        return SourceHealthList(
            items=[SourceHealthRead.model_validate(item) for item in rows],
            total=total,
            page=page,
            page_size=page_size,
        )
