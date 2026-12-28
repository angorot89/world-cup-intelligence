from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import cast

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.competition import (
    GroupMembership,
    Match,
    MatchParticipant,
    OfficialResult,
    Stage,
    Team,
    Tournament,
    TournamentGroup,
    Venue,
)
from app.models.intelligence import (
    ActualOutcomeComparison,
    BacktestRun,
    FeatureSnapshot,
    GroupStanding,
    HistoricalMatchResult,
    KnockoutSlot,
    MatchPrediction,
    ModelVersion,
    PredictionPublication,
    SimulationEvent,
    SimulationRun,
    SimulationTeamStatistics,
    TeamAdvancementProbability,
    TournamentSimulationSummary,
)
from app.models.provenance import (
    DataConflict,
    DataProvider,
    DataSnapshot,
    DataSource,
    LeakageValidation,
    Observation,
    RawSourceObject,
    ResolutionDecision,
    SourceFetch,
    SourceHealthCheck,
)


@dataclass(frozen=True, slots=True)
class MatchCatalogRecord:
    match: Match
    tournament: Tournament
    stage: Stage
    group: TournamentGroup | None
    venue: Venue | None


@dataclass(frozen=True, slots=True)
class MatchSourceRecord:
    observation: Observation
    provider: DataProvider
    source: DataSource
    fetch: SourceFetch
    raw: RawSourceObject


@dataclass(frozen=True, slots=True)
class ProviderHealthRecord:
    provider: DataProvider
    health: SourceHealthCheck | None


class ProductRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_tournaments(
        self, *, page: int, page_size: int
    ) -> tuple[list[Tournament], int]:
        total = int(await self.session.scalar(select(func.count()).select_from(Tournament)) or 0)
        rows = list(
            await self.session.scalars(
                select(Tournament)
                .order_by(Tournament.start_at.desc().nullslast(), Tournament.edition.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        return rows, total

    async def get_current_tournament(self) -> Tournament | None:
        active = await self.session.scalar(
            select(Tournament)
            .where(Tournament.status.in_(("in_progress", "active")))
            .order_by(Tournament.start_at.desc().nullslast())
            .limit(1)
        )
        if active is not None:
            return active
        return cast(
            Tournament | None,
            await self.session.scalar(
                select(Tournament)
                .order_by(Tournament.start_at.desc().nullslast(), Tournament.edition.desc())
                .limit(1)
            ),
        )

    async def get_tournament(self, tournament_id: uuid.UUID) -> Tournament | None:
        return await self.session.get(Tournament, tournament_id)

    @staticmethod
    def _match_catalog_query() -> Select[tuple[Match, Tournament, Stage, TournamentGroup, Venue]]:
        return (
            select(Match, Tournament, Stage, TournamentGroup, Venue)
            .join(Tournament, Tournament.id == Match.tournament_id)
            .join(Stage, Stage.id == Match.stage_id)
            .outerjoin(TournamentGroup, TournamentGroup.id == Match.group_id)
            .outerjoin(Venue, Venue.id == Match.venue_id)
            .options(selectinload(Match.participants))
        )

    async def list_matches(
        self,
        *,
        page: int,
        page_size: int,
        tournament_id: uuid.UUID | None = None,
        status: str | None = None,
        team_id: uuid.UUID | None = None,
        search: str | None = None,
        stage: str | None = None,
        confidence: str | None = None,
        before: datetime | None = None,
        after: datetime | None = None,
    ) -> tuple[list[MatchCatalogRecord], int]:
        ids = select(Match.id)
        if tournament_id is not None:
            ids = ids.where(Match.tournament_id == tournament_id)
        if status is not None:
            ids = ids.where(Match.status == status)
        if before is not None:
            ids = ids.where(Match.kickoff_at < before)
        if after is not None:
            ids = ids.where(Match.kickoff_at >= after)
        if team_id is not None:
            ids = ids.where(
                Match.id.in_(
                    select(MatchParticipant.match_id).where(
                        MatchParticipant.team_id == team_id
                    )
                )
            )
        if search is not None:
            pattern = f"%{search}%"
            matching_participants = (
                select(MatchParticipant.match_id)
                .join(Team, Team.id == MatchParticipant.team_id)
                .where(
                    or_(
                        Team.name.ilike(pattern),
                        Team.short_name.ilike(pattern),
                        Team.fifa_code.ilike(pattern),
                    )
                )
            )
            matching_stages = select(Stage.id).where(
                or_(Stage.name.ilike(pattern), Stage.code.ilike(pattern))
            )
            ids = ids.where(
                or_(
                    Match.id.in_(matching_participants),
                    Match.stage_id.in_(matching_stages),
                    Match.round_label.ilike(pattern),
                )
            )
        if stage is not None:
            ids = ids.where(
                Match.stage_id.in_(
                    select(Stage.id).where(
                        or_(Stage.code == stage, Stage.name == stage)
                    )
                )
            )
        if confidence is not None:
            ids = ids.where(
                Match.id.in_(
                    select(MatchPrediction.match_id).where(
                        MatchPrediction.confidence == confidence
                    )
                )
            )
        total = int(
            await self.session.scalar(select(func.count()).select_from(ids.subquery())) or 0
        )
        page_ids = ids.order_by(Match.kickoff_at, Match.id).offset(
            (page - 1) * page_size
        ).limit(page_size)
        rows = (
            await self.session.execute(
                self._match_catalog_query()
                .where(Match.id.in_(page_ids))
                .order_by(Match.kickoff_at, Match.id)
            )
        ).all()
        return [MatchCatalogRecord(*row) for row in rows], total

    async def get_match(self, match_id: uuid.UUID) -> MatchCatalogRecord | None:
        row = (
            await self.session.execute(
                self._match_catalog_query().where(Match.id == match_id)
            )
        ).one_or_none()
        return MatchCatalogRecord(*row) if row is not None else None

    async def teams_by_ids(self, team_ids: set[uuid.UUID]) -> dict[uuid.UUID, Team]:
        if not team_ids:
            return {}
        teams = list(await self.session.scalars(select(Team).where(Team.id.in_(team_ids))))
        return {team.id: team for team in teams}

    async def official_results_for_matches(
        self, match_ids: set[uuid.UUID]
    ) -> dict[uuid.UUID, OfficialResult]:
        if not match_ids:
            return {}
        results = list(
            await self.session.scalars(
                select(OfficialResult).where(OfficialResult.match_id.in_(match_ids))
            )
        )
        return {result.match_id: result for result in results}

    async def match_sources(
        self, match_id: uuid.UUID, *, fact_terms: tuple[str, ...] = ()
    ) -> list[MatchSourceRecord]:
        query = (
            select(Observation, DataProvider, DataSource, SourceFetch, RawSourceObject)
            .join(DataProvider, DataProvider.id == Observation.provider_id)
            .join(DataSource, DataSource.id == Observation.source_id)
            .join(SourceFetch, SourceFetch.id == Observation.source_fetch_id)
            .join(RawSourceObject, RawSourceObject.id == Observation.raw_object_id)
            .where(
                or_(
                    Observation.canonical_entity_id == match_id,
                    Observation.provider_entity_id == str(match_id),
                )
            )
        )
        if fact_terms:
            query = query.where(
                or_(
                    *(Observation.fact_type.ilike(f"%{term}%") for term in fact_terms)
                )
            )
        rows = (
            await self.session.execute(
                query.order_by(Observation.first_observed_at.desc(), Observation.id)
            )
        ).all()
        return [MatchSourceRecord(*row) for row in rows]

    async def historical_head_to_head(
        self,
        *,
        team_a_id: uuid.UUID,
        team_b_id: uuid.UUID,
        cutoff_at: datetime,
        limit: int,
    ) -> tuple[list[HistoricalMatchResult], int]:
        participants = or_(
            (
                (HistoricalMatchResult.team_a_id == team_a_id)
                & (HistoricalMatchResult.team_b_id == team_b_id)
            ),
            (
                (HistoricalMatchResult.team_a_id == team_b_id)
                & (HistoricalMatchResult.team_b_id == team_a_id)
            ),
        )
        criterion = (
            participants
            & (HistoricalMatchResult.played_at < cutoff_at)
            & (HistoricalMatchResult.result_available_at <= cutoff_at)
        )
        total = int(
            await self.session.scalar(
                select(func.count()).select_from(HistoricalMatchResult).where(criterion)
            )
            or 0
        )
        rows = list(
            await self.session.scalars(
                select(HistoricalMatchResult)
                .where(criterion)
                .order_by(HistoricalMatchResult.played_at.desc(), HistoricalMatchResult.id)
                .limit(limit)
            )
        )
        return rows, total

    async def get_prediction(self, prediction_id: uuid.UUID) -> MatchPrediction | None:
        return await self.session.get(MatchPrediction, prediction_id)

    async def prediction_by_configuration(
        self, *, match_id: uuid.UUID, configuration_sha256: str
    ) -> MatchPrediction | None:
        return cast(
            MatchPrediction | None,
            await self.session.scalar(
                select(MatchPrediction)
                .where(
                    MatchPrediction.match_id == match_id,
                    MatchPrediction.configuration_sha256 == configuration_sha256,
                )
                .order_by(MatchPrediction.created_at.asc())
                .limit(1)
            ),
        )

    async def latest_prediction(self, match_id: uuid.UUID) -> MatchPrediction | None:
        published = await self.session.scalar(
            select(MatchPrediction)
            .join(PredictionPublication, PredictionPublication.prediction_id == MatchPrediction.id)
            .where(MatchPrediction.match_id == match_id)
            .order_by(PredictionPublication.published_at.desc(), MatchPrediction.created_at.desc())
            .limit(1)
        )
        if published is not None:
            return published
        return cast(
            MatchPrediction | None,
            await self.session.scalar(
                select(MatchPrediction)
                .where(MatchPrediction.match_id == match_id)
                .order_by(MatchPrediction.created_at.desc())
                .limit(1)
            ),
        )

    async def list_predictions(
        self, match_id: uuid.UUID, *, page: int, page_size: int
    ) -> tuple[list[MatchPrediction], int]:
        criterion = MatchPrediction.match_id == match_id
        total = int(
            await self.session.scalar(
                select(func.count()).select_from(MatchPrediction).where(criterion)
            )
            or 0
        )
        predictions = list(
            await self.session.scalars(
                select(MatchPrediction)
                .where(criterion)
                .order_by(MatchPrediction.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        return predictions, total

    async def latest_publication(
        self, prediction_id: uuid.UUID
    ) -> PredictionPublication | None:
        return cast(
            PredictionPublication | None,
            await self.session.scalar(
                select(PredictionPublication)
                .where(PredictionPublication.prediction_id == prediction_id)
                .order_by(PredictionPublication.revision.desc())
                .limit(1)
            ),
        )

    async def get_feature_snapshot(self, snapshot_id: uuid.UUID) -> FeatureSnapshot | None:
        return await self.session.get(FeatureSnapshot, snapshot_id)

    async def get_data_snapshot(self, snapshot_id: uuid.UUID) -> DataSnapshot | None:
        return await self.session.get(DataSnapshot, snapshot_id)

    async def get_model_version(self, model_id: uuid.UUID) -> ModelVersion | None:
        return await self.session.get(ModelVersion, model_id)

    async def model_version_by_name(
        self, *, name: str, version: str
    ) -> ModelVersion | None:
        return cast(
            ModelVersion | None,
            await self.session.scalar(
                select(ModelVersion).where(
                    ModelVersion.name == name,
                    ModelVersion.version == version,
                )
            ),
        )

    async def list_model_versions(
        self, *, page: int, page_size: int
    ) -> tuple[list[ModelVersion], int]:
        total = int(
            await self.session.scalar(select(func.count()).select_from(ModelVersion)) or 0
        )
        rows = list(
            await self.session.scalars(
                select(ModelVersion)
                .order_by(ModelVersion.created_at.desc(), ModelVersion.name, ModelVersion.version)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        return rows, total

    async def get_leakage_validation_for_snapshot(
        self, snapshot_id: uuid.UUID
    ) -> LeakageValidation | None:
        return cast(
            LeakageValidation | None,
            await self.session.scalar(
                select(LeakageValidation)
                .where(LeakageValidation.snapshot_id == snapshot_id)
                .order_by(LeakageValidation.validated_at.desc())
                .limit(1)
            ),
        )

    async def list_groups(self, tournament_id: uuid.UUID) -> list[TournamentGroup]:
        return list(
            await self.session.scalars(
                select(TournamentGroup)
                .join(Stage, Stage.id == TournamentGroup.stage_id)
                .where(Stage.tournament_id == tournament_id)
                .order_by(Stage.sequence, TournamentGroup.code)
            )
        )

    async def memberships_for_groups(
        self, group_ids: set[uuid.UUID]
    ) -> list[GroupMembership]:
        if not group_ids:
            return []
        return list(
            await self.session.scalars(
                select(GroupMembership).where(GroupMembership.group_id.in_(group_ids))
            )
        )

    async def latest_standings_for_groups(
        self, group_ids: set[uuid.UUID]
    ) -> list[GroupStanding]:
        if not group_ids:
            return []
        rows = list(
            await self.session.scalars(
                select(GroupStanding)
                .where(GroupStanding.group_id.in_(group_ids))
                .order_by(GroupStanding.group_id, GroupStanding.as_of.desc())
            )
        )
        latest: dict[tuple[uuid.UUID, uuid.UUID], GroupStanding] = {}
        for standing in rows:
            latest.setdefault((standing.group_id, standing.team_id), standing)
        return list(latest.values())

    async def knockout_slots(self, tournament_id: uuid.UUID) -> list[KnockoutSlot]:
        return list(
            await self.session.scalars(
                select(KnockoutSlot)
                .join(Match, Match.id == KnockoutSlot.match_id)
                .where(Match.tournament_id == tournament_id)
                .order_by(Match.kickoff_at, KnockoutSlot.side)
            )
        )

    async def latest_tournament_summary(
        self, tournament_id: uuid.UUID
    ) -> tuple[TournamentSimulationSummary, SimulationRun] | None:
        row = (
            await self.session.execute(
                select(TournamentSimulationSummary, SimulationRun)
                .join(
                    SimulationRun,
                    SimulationRun.id == TournamentSimulationSummary.simulation_run_id,
                )
                .where(TournamentSimulationSummary.tournament_id == tournament_id)
                .order_by(TournamentSimulationSummary.created_at.desc())
                .limit(1)
            )
        ).one_or_none()
        return row if row is None else (row[0], row[1])

    async def advancement_probabilities(
        self, summary_id: uuid.UUID
    ) -> list[TeamAdvancementProbability]:
        return list(
            await self.session.scalars(
                select(TeamAdvancementProbability)
                .where(TeamAdvancementProbability.summary_id == summary_id)
                .order_by(TeamAdvancementProbability.champion.desc())
            )
        )

    async def get_simulation(self, simulation_id: uuid.UUID) -> SimulationRun | None:
        return await self.session.get(SimulationRun, simulation_id)

    async def simulation_by_idempotency_key(
        self, *, actor_user_id: uuid.UUID, idempotency_key: str
    ) -> SimulationRun | None:
        candidates = list(
            await self.session.scalars(
                select(SimulationRun)
                .where(SimulationRun.created_by_user_id == actor_user_id)
                .order_by(SimulationRun.created_at.desc())
                .limit(500)
            )
        )
        return next(
            (
                run
                for run in candidates
                if run.configuration.get("idempotencyKey") == idempotency_key
            ),
            None,
        )

    async def latest_tournament_simulation(
        self, tournament_id: uuid.UUID
    ) -> SimulationRun | None:
        return cast(
            SimulationRun | None,
            await self.session.scalar(
                select(SimulationRun)
                .where(
                    SimulationRun.tournament_id == tournament_id,
                    SimulationRun.run_type == "tournament",
                )
                .order_by(SimulationRun.created_at.desc())
                .limit(1)
            ),
        )

    async def simulation_events(
        self, simulation_id: uuid.UUID, *, after_sequence: int = -1
    ) -> list[SimulationEvent]:
        return list(
            await self.session.scalars(
                select(SimulationEvent)
                .where(
                    SimulationEvent.simulation_run_id == simulation_id,
                    SimulationEvent.sequence > after_sequence,
                )
                .order_by(SimulationEvent.sequence)
            )
        )

    async def simulation_statistics(
        self, simulation_id: uuid.UUID
    ) -> list[SimulationTeamStatistics]:
        return list(
            await self.session.scalars(
                select(SimulationTeamStatistics)
                .where(SimulationTeamStatistics.simulation_run_id == simulation_id)
                .order_by(SimulationTeamStatistics.team_key)
            )
        )

    async def list_backtests(
        self, *, page: int, page_size: int
    ) -> tuple[list[BacktestRun], int]:
        total = int(await self.session.scalar(select(func.count()).select_from(BacktestRun)) or 0)
        rows = list(
            await self.session.scalars(
                select(BacktestRun)
                .order_by(BacktestRun.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        return rows, total

    async def get_backtest(self, backtest_id: uuid.UUID) -> BacktestRun | None:
        return await self.session.get(BacktestRun, backtest_id)

    async def backtest_for_prediction(self, prediction_id: uuid.UUID) -> BacktestRun | None:
        return cast(
            BacktestRun | None,
            await self.session.scalar(
                select(BacktestRun).where(BacktestRun.prediction_id == prediction_id)
            ),
        )

    async def comparison(self, backtest_id: uuid.UUID) -> ActualOutcomeComparison | None:
        return cast(
            ActualOutcomeComparison | None,
            await self.session.scalar(
                select(ActualOutcomeComparison).where(
                    ActualOutcomeComparison.backtest_run_id == backtest_id
                )
            ),
        )

    async def all_comparisons(self) -> list[ActualOutcomeComparison]:
        return list(
            await self.session.scalars(
                select(ActualOutcomeComparison).order_by(
                    ActualOutcomeComparison.evaluated_at
                )
            )
        )

    async def providers(
        self, *, page: int, page_size: int
    ) -> tuple[list[ProviderHealthRecord], int]:
        total = int(await self.session.scalar(select(func.count()).select_from(DataProvider)) or 0)
        providers = list(
            await self.session.scalars(
                select(DataProvider)
                .order_by(DataProvider.priority, DataProvider.key)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        records: list[ProviderHealthRecord] = []
        for provider in providers:
            health = await self.session.scalar(
                select(SourceHealthCheck)
                .where(SourceHealthCheck.provider_id == provider.id)
                .order_by(SourceHealthCheck.checked_at.desc())
                .limit(1)
            )
            records.append(ProviderHealthRecord(provider, health))
        return records, total

    async def get_provider(self, provider_id: uuid.UUID) -> DataProvider | None:
        return await self.session.get(DataProvider, provider_id)

    async def list_data_conflicts(
        self,
        *,
        page: int,
        page_size: int,
        conflict_status: str | None,
    ) -> tuple[list[DataConflict], int]:
        count_query = select(func.count()).select_from(DataConflict)
        rows_query = select(DataConflict)
        if conflict_status is not None:
            count_query = count_query.where(DataConflict.status == conflict_status)
            rows_query = rows_query.where(DataConflict.status == conflict_status)
        total = int(await self.session.scalar(count_query) or 0)
        rows = list(
            await self.session.scalars(
                rows_query.order_by(DataConflict.detected_at.desc(), DataConflict.id)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        return rows, total

    async def get_data_conflict(self, conflict_id: uuid.UUID) -> DataConflict | None:
        return await self.session.get(DataConflict, conflict_id)

    async def get_data_conflict_for_update(
        self, conflict_id: uuid.UUID
    ) -> DataConflict | None:
        return cast(
            DataConflict | None,
            await self.session.scalar(
                select(DataConflict)
                .where(DataConflict.id == conflict_id)
                .with_for_update()
            ),
        )

    async def latest_resolution_decision(
        self, conflict_id: uuid.UUID
    ) -> ResolutionDecision | None:
        return cast(
            ResolutionDecision | None,
            await self.session.scalar(
                select(ResolutionDecision)
                .where(ResolutionDecision.conflict_id == conflict_id)
                .order_by(ResolutionDecision.version.desc())
                .limit(1)
            ),
        )

    async def list_source_health(
        self, *, page: int, page_size: int, provider_id: uuid.UUID | None
    ) -> tuple[list[SourceHealthCheck], int]:
        criterion = (
            SourceHealthCheck.provider_id == provider_id if provider_id is not None else None
        )
        count_query = select(func.count()).select_from(SourceHealthCheck)
        rows_query = select(SourceHealthCheck)
        if criterion is not None:
            count_query = count_query.where(criterion)
            rows_query = rows_query.where(criterion)
        total = int(await self.session.scalar(count_query) or 0)
        rows = list(
            await self.session.scalars(
                rows_query.order_by(SourceHealthCheck.checked_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        return rows, total
