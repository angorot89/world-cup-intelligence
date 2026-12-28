from __future__ import annotations

import hashlib
import inspect
import re
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypeVar, cast

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.base import Base
from app.ingestion.archive import RawObjectArchive
from app.ingestion.service import IngestionConfigurationError, IngestionService
from app.models.competition import (
    GroupMembership,
    Match,
    MatchParticipant,
    OfficialResult,
    Stage,
    Team,
    Tournament,
    TournamentFormat,
    TournamentGroup,
    Venue,
)
from app.models.intelligence import HistoricalMatchResult, KnockoutSlot
from app.models.provenance import (
    DataConflict,
    DataProvider,
    DataSource,
    EntityMapping,
    Observation,
    ParserVersion,
    ProviderCoverage,
    SourceFetch,
)
from app.providers.base import ProviderAdapter
from app.providers.fifa import OfficialFifaCalendarProvider
from app.providers.historical_results import HistoricalResultsProvider
from app.schemas.provenance import (
    CoverageStatus,
    EnvironmentScope,
    FetchPlan,
    IngestionResult,
    MappingStatus,
)

_ModelT = TypeVar("_ModelT", bound=Base)
_COMMIT_SHA = re.compile(r"^[0-9a-f]{40}$")
_MATERIALIZED_FACT_TYPES = (
    "match.fixture",
    "match.official_result",
    "match.historical_result",
)


class BootstrapConfigurationError(IngestionConfigurationError):
    """Raised when source registration would make provenance misleading."""


class IncompleteFixtureCoverageError(RuntimeError):
    def __init__(self, *, expected: int, observed: int) -> None:
        self.expected = expected
        self.observed = observed
        super().__init__(f"expected {expected} distinct fixtures, materialized {observed}")


@dataclass(frozen=True, slots=True)
class ProviderRegistration:
    """Operator-owned source configuration; no credential fields are accepted."""

    source_key: str
    source_display_name: str
    resource_namespace: str
    parser_name: str
    schema_version: str
    priority: int = 100
    environment_scope: EnvironmentScope = EnvironmentScope.PRODUCTION
    enabled: bool = True
    terms_reviewed_at: datetime | None = None
    coverage_definition: Mapping[str, Any] = field(default_factory=dict)
    retention_policy: Mapping[str, Any] = field(
        default_factory=lambda: {"class": "audit", "raw_objects": "immutable"}
    )
    required_attribution: str | None = None

    def __post_init__(self) -> None:
        for name in (
            "source_key",
            "source_display_name",
            "resource_namespace",
            "parser_name",
            "schema_version",
        ):
            if not str(getattr(self, name)).strip():
                raise ValueError(f"{name} is required")
        if self.priority < 0:
            raise ValueError("provider priority must be nonnegative")
        if self.terms_reviewed_at is not None:
            _require_aware(self.terms_reviewed_at, "terms_reviewed_at")
        if (
            self.enabled
            and self.environment_scope is EnvironmentScope.PRODUCTION
            and self.terms_reviewed_at is None
        ):
            raise ValueError("enabled production registration requires an operator terms review")


@dataclass(frozen=True, slots=True)
class HistoricalDatasetMetadata:
    commit_sha: str
    committed_at: datetime
    evidence_url: str

    def __post_init__(self) -> None:
        if _COMMIT_SHA.fullmatch(self.commit_sha) is None:
            raise ValueError("historical commit SHA must be 40 lowercase hexadecimal characters")
        _require_aware(self.committed_at, "historical committed_at")
        if not self.evidence_url.startswith("https://"):
            raise ValueError("historical commit evidence must be an HTTPS URL")

    def as_source_metadata(self) -> dict[str, str]:
        return {
            "snapshot_commit_sha": self.commit_sha,
            "snapshot_committed_at": self.committed_at.astimezone(UTC).isoformat(),
            "snapshot_evidence_url": self.evidence_url,
        }


@dataclass(frozen=True, slots=True)
class RegisteredProvider:
    provider_id: uuid.UUID
    source_id: uuid.UUID
    parser_version_id: uuid.UUID


@dataclass(frozen=True, slots=True)
class CoverageReport:
    fact_type: str
    status: CoverageStatus
    observed: int
    expected: int | None
    completeness: float


@dataclass(slots=True)
class MaterializationCounts:
    observations_seen: int = 0
    fixtures_created: int = 0
    fixtures_updated: int = 0
    teams_created: int = 0
    venues_created: int = 0
    stages_created: int = 0
    groups_created: int = 0
    group_memberships_created: int = 0
    knockout_slots_created: int = 0
    knockout_slots_updated: int = 0
    participants_created: int = 0
    participants_updated: int = 0
    official_results_created: int = 0
    official_results_locked: int = 0
    historical_results_created: int = 0
    historical_results_existing: int = 0
    mappings_created: int = 0
    conflicts_detected: int = 0
    conflicts_existing: int = 0
    observations_skipped: int = 0


@dataclass(frozen=True, slots=True)
class SyncReport:
    registration: RegisteredProvider
    ingestion: IngestionResult
    counts: MaterializationCounts
    coverage: tuple[CoverageReport, ...]

    def coverage_for(self, fact_type: str) -> CoverageReport | None:
        return next((item for item in self.coverage if item.fact_type == fact_type), None)


class BootstrapMaterializationService:
    """Register, ingest, and materialize approved structured football sources.

    The caller owns the database transaction. Exact source bytes are archived by
    :class:`IngestionService`; this class only creates queryable domain projections.
    """

    def __init__(
        self,
        session: AsyncSession,
        archive: RawObjectArchive,
        *,
        allow_test_fixtures: bool = False,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._session = session
        self._archive = archive
        self._allow_test_fixtures = allow_test_fixtures
        self._clock = clock or (lambda: datetime.now(UTC))

    async def register(
        self,
        adapter: ProviderAdapter,
        registration: ProviderRegistration,
    ) -> RegisteredProvider:
        descriptor = adapter.descriptor
        provider = await self._session.scalar(
            select(DataProvider).where(DataProvider.key == descriptor.key)
        )
        reviewed_at = (
            registration.terms_reviewed_at.astimezone(UTC)
            if registration.terms_reviewed_at is not None
            else None
        )
        capabilities = {
            "values": list(descriptor.capabilities),
            "competitions": list(descriptor.competitions),
        }
        temporal_semantics = {
            "supplied_fields": list(descriptor.supplied_temporal_fields),
            "supports_historical_revisions": descriptor.supports_historical_revisions,
            "supplies_original_publication_time": (descriptor.supplies_original_publication_time),
        }
        if provider is None:
            provider = DataProvider(
                id=uuid.uuid4(),
                key=descriptor.key,
                display_name=descriptor.display_name,
                kind=descriptor.kind.value,
                priority=registration.priority,
                environment_scope=registration.environment_scope.value,
                enabled=registration.enabled,
                capabilities=capabilities,
                entity_namespace=descriptor.entity_namespace,
                temporal_semantics=temporal_semantics,
                license_name=descriptor.license_name,
                license_url=descriptor.license_url,
                attribution=descriptor.attribution,
                terms_reviewed_at=reviewed_at,
                adapter_version=descriptor.adapter_version,
                requests_per_minute=descriptor.requests_per_minute,
                cache_ttl_seconds=descriptor.cache_ttl_seconds,
            )
            self._session.add(provider)
        else:
            if provider.environment_scope != registration.environment_scope.value:
                observed = await self._session.scalar(
                    select(func.count())
                    .select_from(Observation)
                    .where(Observation.provider_id == provider.id)
                )
                if observed:
                    raise BootstrapConfigurationError(
                        "provider environment scope cannot change after ingestion"
                    )
            provider.display_name = descriptor.display_name
            provider.kind = descriptor.kind.value
            provider.priority = registration.priority
            provider.environment_scope = registration.environment_scope.value
            provider.enabled = registration.enabled
            provider.capabilities = capabilities
            provider.entity_namespace = descriptor.entity_namespace
            provider.temporal_semantics = temporal_semantics
            provider.license_name = descriptor.license_name
            provider.license_url = descriptor.license_url
            provider.attribution = descriptor.attribution
            provider.adapter_version = descriptor.adapter_version
            provider.requests_per_minute = descriptor.requests_per_minute
            provider.cache_ttl_seconds = descriptor.cache_ttl_seconds
            if reviewed_at is not None:
                provider.terms_reviewed_at = reviewed_at

        source = await self._session.scalar(
            select(DataSource).where(
                DataSource.provider_id == provider.id,
                DataSource.key == registration.source_key,
            )
        )
        coverage_definition = dict(registration.coverage_definition)
        retention_policy = dict(registration.retention_policy)
        required_attribution = registration.required_attribution or descriptor.attribution
        if source is None:
            source = DataSource(
                id=uuid.uuid4(),
                provider_id=provider.id,
                key=registration.source_key,
                display_name=registration.source_display_name,
                enabled=registration.enabled,
                resource_namespace=registration.resource_namespace,
                coverage_definition=coverage_definition,
                retention_policy=retention_policy,
                required_attribution=required_attribution,
            )
            self._session.add(source)
        else:
            source.display_name = registration.source_display_name
            source.resource_namespace = registration.resource_namespace
            source.coverage_definition = coverage_definition
            source.retention_policy = retention_policy
            source.required_attribution = required_attribution
            if registration.enabled and source.disabled_reason not in {
                None,
                "operator configuration",
            }:
                # A provider-control kill switch outranks declarative bootstrap config.
                source.enabled = False
            else:
                source.enabled = registration.enabled
                source.disabled_reason = None if registration.enabled else "operator configuration"

        parser_code_sha256 = _module_sha256(adapter)
        parser = await self._session.scalar(
            select(ParserVersion).where(
                ParserVersion.provider_id == provider.id,
                ParserVersion.name == registration.parser_name,
                ParserVersion.version == descriptor.adapter_version,
            )
        )
        if parser is None:
            parser = ParserVersion(
                id=uuid.uuid4(),
                provider_id=provider.id,
                name=registration.parser_name,
                version=descriptor.adapter_version,
                code_sha256=parser_code_sha256,
                schema_version=registration.schema_version,
            )
            self._session.add(parser)
        elif (
            parser.code_sha256 != parser_code_sha256
            or parser.schema_version != registration.schema_version
        ):
            raise BootstrapConfigurationError(
                "parser implementation or schema changed without an adapter-version bump"
            )

        await self._session.flush()
        return RegisteredProvider(
            provider_id=provider.id,
            source_id=source.id,
            parser_version_id=parser.id,
        )

    async def synchronize(
        self,
        adapter: ProviderAdapter,
        *,
        plan: FetchPlan,
        registration: ProviderRegistration,
        expected_fixture_count: int | None = None,
        require_complete_fixtures: bool = False,
    ) -> SyncReport:
        if expected_fixture_count is not None and expected_fixture_count < 1:
            raise ValueError("expected fixture count must be positive")
        registered = await self.register(adapter, registration)
        ingestion = await IngestionService(
            self._session,
            self._archive,
            allow_test_fixtures=self._allow_test_fixtures,
            clock=self._clock,
        ).ingest(
            adapter,
            source_id=registered.source_id,
            parser_version_id=registered.parser_version_id,
            plan=plan,
        )
        counts, coverage = await self.materialize(
            provider_id=registered.provider_id,
            source_id=registered.source_id,
            expected_fixture_count=expected_fixture_count,
        )
        report = SyncReport(
            registration=registered,
            ingestion=ingestion,
            counts=counts,
            coverage=coverage,
        )
        fixture_coverage = report.coverage_for("match.fixture")
        if (
            require_complete_fixtures
            and expected_fixture_count is not None
            and (fixture_coverage is None or fixture_coverage.observed != expected_fixture_count)
        ):
            raise IncompleteFixtureCoverageError(
                expected=expected_fixture_count,
                observed=fixture_coverage.observed if fixture_coverage is not None else 0,
            )
        return report

    async def sync_official_fifa(
        self,
        adapter: OfficialFifaCalendarProvider,
        registration: ProviderRegistration,
        *,
        expected_fixture_count: int = 104,
        require_complete_fixtures: bool = True,
    ) -> SyncReport:
        source_metadata = {
            **dict(registration.coverage_definition),
            "competition_id": adapter.competition_id,
            "season_id": adapter.season_id,
            "language": adapter.language,
            "expected_fixture_count": expected_fixture_count,
        }
        configured = replace(registration, coverage_definition=source_metadata)
        return await self.synchronize(
            adapter,
            plan=adapter.calendar_plan(),
            registration=configured,
            expected_fixture_count=expected_fixture_count,
            require_complete_fixtures=require_complete_fixtures,
        )

    async def sync_historical_results(
        self,
        adapter: HistoricalResultsProvider,
        registration: ProviderRegistration,
        *,
        snapshot: HistoricalDatasetMetadata | None = None,
    ) -> SyncReport:
        if snapshot is not None:
            if snapshot.commit_sha not in adapter.path.split("/"):
                raise BootstrapConfigurationError(
                    "commit-pinned provider path does not contain the declared commit SHA"
                )
            if not adapter.descriptor.supplies_original_publication_time:
                raise BootstrapConfigurationError(
                    "commit metadata must also be configured on HistoricalResultsProvider"
                )
            metadata = snapshot.as_source_metadata()
            configured = replace(
                registration,
                coverage_definition={**dict(registration.coverage_definition), **metadata},
                retention_policy={**dict(registration.retention_policy), **metadata},
            )
            plan = FetchPlan(
                resource_key=f"international-results:{snapshot.commit_sha}:results.csv",
                path=adapter.path,
            )
        else:
            if adapter.descriptor.supplies_original_publication_time:
                raise BootstrapConfigurationError(
                    "commit-pinned historical provider requires declared snapshot metadata"
                )
            configured = registration
            plan = adapter.results_plan()
        return await self.synchronize(adapter, plan=plan, registration=configured)

    async def materialize(
        self,
        *,
        provider_id: uuid.UUID,
        source_id: uuid.UUID,
        expected_fixture_count: int | None = None,
    ) -> tuple[MaterializationCounts, tuple[CoverageReport, ...]]:
        provider = await self._session.get(DataProvider, provider_id)
        source = await self._session.get(DataSource, source_id)
        if provider is None or source is None or source.provider_id != provider_id:
            raise BootstrapConfigurationError("materialization source is not registered")

        observations = list(
            (
                await self._session.scalars(
                    select(Observation)
                    .where(
                        Observation.provider_id == provider_id,
                        Observation.source_id == source_id,
                        Observation.fact_type.in_(_MATERIALIZED_FACT_TYPES),
                    )
                    .order_by(
                        Observation.ingested_at.asc(),
                        Observation.id.asc(),
                    )
                )
            ).all()
        )
        observations.sort(
            key=lambda item: (
                0
                if item.fact_type == "match.fixture"
                else 1
                if item.fact_type == "match.official_result"
                else 2,
                _utc(item.ingested_at),
                str(item.id),
            )
        )
        counts = MaterializationCounts(observations_seen=len(observations))
        for observation in observations:
            if observation.fact_type == "match.fixture":
                await self._materialize_fixture(provider, source, observation, counts)
            elif observation.fact_type == "match.official_result":
                await self._materialize_official_result(provider, source, observation, counts)
            else:
                await self._materialize_historical_result(provider, source, observation, counts)

        coverage = await self._assess_coverage(
            provider,
            source,
            expected_fixture_count=expected_fixture_count,
        )
        await self._session.flush()
        return counts, coverage

    async def _materialize_fixture(
        self,
        provider: DataProvider,
        source: DataSource,
        observation: Observation,
        counts: MaterializationCounts,
    ) -> None:
        payload = observation.payload
        external_match_id = _text(payload.get("match_id"))
        competition_id = _text(payload.get("competition_id"))
        season_id = _text(payload.get("season_id"))
        kickoff_at = _parse_datetime(payload.get("kickoff_at"))
        if None in (external_match_id, competition_id, season_id, kickoff_at):
            counts.observations_skipped += 1
            return

        assert external_match_id is not None
        assert competition_id is not None
        assert season_id is not None
        assert kickoff_at is not None
        tournament = await self._ensure_tournament(
            provider,
            observation,
            competition_id=competition_id,
            season_id=season_id,
            competition_names=payload.get("competition_names"),
            season_names=payload.get("season_names"),
            kickoff_at=kickoff_at,
            counts=counts,
        )
        group_external_id = _text(payload.get("group_id"))
        stage = await self._ensure_stage(
            provider,
            observation,
            tournament=tournament,
            external_id=_text(payload.get("stage_id")),
            group_external_id=group_external_id,
            names=payload.get("stage_names"),
            counts=counts,
        )
        group = (
            await self._ensure_group(
                provider,
                observation,
                stage=stage,
                external_id=group_external_id,
                names=payload.get("group_names"),
                counts=counts,
            )
            if group_external_id is not None
            else None
        )
        venue = await self._ensure_venue(
            provider,
            observation,
            payload=payload.get("stadium"),
            counts=counts,
        )
        mapping, match = await self._mapped_model(
            provider.id,
            entity_type="match",
            external_entity_id=external_match_id,
            model=Match,
        )
        round_label = _preferred_name(payload.get("stage_names"))
        if match is None:
            match = Match(
                id=uuid.uuid4(),
                tournament_id=tournament.id,
                stage_id=stage.id,
                group_id=group.id if group is not None else None,
                venue_id=venue.id if venue is not None else None,
                kickoff_at=kickoff_at,
                status="scheduled",
                round_label=round_label,
                neutral_venue=True,
            )
            self._session.add(match)
            await self._bind_mapping(
                provider,
                observation,
                entity_type="match",
                external_entity_id=external_match_id,
                canonical_entity_type="match",
                canonical_entity_id=match.id,
                counts=counts,
            )
            counts.fixtures_created += 1
        else:
            changed = False
            changed |= _assign(match, "tournament_id", tournament.id)
            changed |= _assign(match, "stage_id", stage.id)
            changed |= _assign(match, "group_id", group.id if group is not None else None)
            changed |= _assign(match, "venue_id", venue.id if venue is not None else None)
            changed |= _assign_datetime(match, "kickoff_at", kickoff_at)
            changed |= _assign(match, "round_label", round_label)
            if changed:
                counts.fixtures_updated += 1
            if mapping is None:
                raise AssertionError("mapped model lookup returned an entity without a mapping")

        await self._session.flush()
        await self._materialize_participant(
            provider,
            observation,
            match=match,
            side="A",
            side_payload=payload.get("home"),
            placeholder=_text(payload.get("placeholder_home")),
            counts=counts,
        )
        await self._materialize_participant(
            provider,
            observation,
            match=match,
            side="B",
            side_payload=payload.get("away"),
            placeholder=_text(payload.get("placeholder_away")),
            counts=counts,
        )

    async def _ensure_tournament(
        self,
        provider: DataProvider,
        observation: Observation,
        *,
        competition_id: str,
        season_id: str,
        competition_names: Any,
        season_names: Any,
        kickoff_at: datetime,
        counts: MaterializationCounts,
    ) -> Tournament:
        external_id = f"{competition_id}:{season_id}"
        _format_mapping, tournament_format = await self._mapped_model(
            provider.id,
            entity_type="tournament_format",
            external_entity_id=external_id,
            model=TournamentFormat,
        )
        if tournament_format is None:
            tournament_format = TournamentFormat(
                id=uuid.uuid4(),
                name=_preferred_name(competition_names) or external_id,
                version=1,
                configuration={
                    "provider": provider.key,
                    "competition_id": competition_id,
                    "season_id": season_id,
                },
            )
            self._session.add(tournament_format)
            await self._bind_mapping(
                provider,
                observation,
                entity_type="tournament_format",
                external_entity_id=external_id,
                canonical_entity_type="tournament_format",
                canonical_entity_id=tournament_format.id,
                counts=counts,
            )

        _mapping, tournament = await self._mapped_model(
            provider.id,
            entity_type="tournament",
            external_entity_id=external_id,
            model=Tournament,
        )
        if tournament is None:
            tournament = Tournament(
                id=uuid.uuid4(),
                format_id=tournament_format.id,
                name=_preferred_name(competition_names) or competition_id,
                edition=_preferred_name(season_names) or season_id,
                status="scheduled",
                start_at=kickoff_at,
                end_at=kickoff_at,
            )
            self._session.add(tournament)
            await self._bind_mapping(
                provider,
                observation,
                entity_type="tournament",
                external_entity_id=external_id,
                canonical_entity_type="tournament",
                canonical_entity_id=tournament.id,
                counts=counts,
            )
        else:
            competition_name = _preferred_name(competition_names)
            season_name = _preferred_name(season_names)
            if competition_name is not None:
                tournament.name = competition_name
            if season_name is not None:
                tournament.edition = season_name
            if tournament.start_at is None or kickoff_at < _utc(tournament.start_at):
                tournament.start_at = kickoff_at
            if tournament.end_at is None or kickoff_at > _utc(tournament.end_at):
                tournament.end_at = kickoff_at
        await self._session.flush()
        return tournament

    async def _ensure_stage(
        self,
        provider: DataProvider,
        observation: Observation,
        *,
        tournament: Tournament,
        external_id: str | None,
        group_external_id: str | None,
        names: Any,
        counts: MaterializationCounts,
    ) -> Stage:
        stable_external_id = external_id or f"{tournament.id}:stage-without-provider-id"
        _mapping, stage = await self._mapped_model(
            provider.id,
            entity_type="stage",
            external_entity_id=stable_external_id,
            model=Stage,
        )
        if stage is not None:
            return stage
        maximum = await self._session.scalar(
            select(func.max(Stage.sequence)).where(Stage.tournament_id == tournament.id)
        )
        stage = Stage(
            id=uuid.uuid4(),
            tournament_id=tournament.id,
            code=_bounded_code(stable_external_id, 64),
            name=_preferred_name(names) or external_id or stable_external_id,
            sequence=(maximum + 1) if maximum is not None else 0,
            stage_type="group" if group_external_id is not None else "provider_defined",
        )
        self._session.add(stage)
        await self._bind_mapping(
            provider,
            observation,
            entity_type="stage",
            external_entity_id=stable_external_id,
            canonical_entity_type="stage",
            canonical_entity_id=stage.id,
            counts=counts,
        )
        counts.stages_created += 1
        await self._session.flush()
        return stage

    async def _ensure_group(
        self,
        provider: DataProvider,
        observation: Observation,
        *,
        stage: Stage,
        external_id: str,
        names: Any,
        counts: MaterializationCounts,
    ) -> TournamentGroup:
        mapping_external_id = f"{stage.id}:{external_id}"
        _mapping, group = await self._mapped_model(
            provider.id,
            entity_type="tournament_group",
            external_entity_id=mapping_external_id,
            model=TournamentGroup,
        )
        if group is not None:
            return group
        group = TournamentGroup(
            id=uuid.uuid4(),
            stage_id=stage.id,
            code=_bounded_code(external_id, 32),
            name=_preferred_name(names) or external_id,
        )
        self._session.add(group)
        await self._bind_mapping(
            provider,
            observation,
            entity_type="tournament_group",
            external_entity_id=mapping_external_id,
            canonical_entity_type="tournament_group",
            canonical_entity_id=group.id,
            counts=counts,
        )
        counts.groups_created += 1
        await self._session.flush()
        return group

    async def _ensure_venue(
        self,
        provider: DataProvider,
        observation: Observation,
        *,
        payload: Any,
        counts: MaterializationCounts,
    ) -> Venue | None:
        if not isinstance(payload, dict):
            return None
        external_id = _text(payload.get("stadium_id"))
        if external_id is None:
            return None
        _mapping, venue = await self._mapped_model(
            provider.id,
            entity_type="venue",
            external_entity_id=external_id,
            model=Venue,
        )
        if venue is not None:
            return venue
        country_id = _text(payload.get("country_id"))
        venue = Venue(
            id=uuid.uuid4(),
            name=_preferred_name(payload.get("names")) or external_id,
            city=_preferred_name(payload.get("city_names")),
            country_code=(country_id.upper() if country_id and len(country_id) == 3 else None),
        )
        self._session.add(venue)
        await self._bind_mapping(
            provider,
            observation,
            entity_type="venue",
            external_entity_id=external_id,
            canonical_entity_type="venue",
            canonical_entity_id=venue.id,
            counts=counts,
        )
        counts.venues_created += 1
        await self._session.flush()
        return venue

    async def _materialize_participant(
        self,
        provider: DataProvider,
        observation: Observation,
        *,
        match: Match,
        side: str,
        side_payload: Any,
        placeholder: str | None,
        counts: MaterializationCounts,
    ) -> None:
        team = None
        if isinstance(side_payload, dict):
            external_team_id = _text(side_payload.get("team_id"))
            if external_team_id is not None:
                team = await self._ensure_team(
                    provider,
                    observation,
                    entity_type="team",
                    external_id=external_team_id,
                    name=(
                        _preferred_name(side_payload.get("names"))
                        or _text(side_payload.get("short_name"))
                        or _text(side_payload.get("abbreviation"))
                        or external_team_id
                    ),
                    short_name=_text(side_payload.get("short_name")),
                    abbreviation=_text(side_payload.get("abbreviation")),
                    counts=counts,
                )
        if team is None and placeholder is None:
            return
        participant = await self._session.scalar(
            select(MatchParticipant).where(
                MatchParticipant.match_id == match.id,
                MatchParticipant.side == side,
            )
        )
        team_id = team.id if team is not None else None
        if participant is None:
            participant = MatchParticipant(
                id=uuid.uuid4(),
                match_id=match.id,
                team_id=team_id,
                side=side,
                source_slot=placeholder,
            )
            self._session.add(participant)
            counts.participants_created += 1
        else:
            changed = False
            changed |= _assign(participant, "team_id", team_id)
            changed |= _assign(participant, "source_slot", placeholder)
            if changed:
                counts.participants_updated += 1
        if team is not None and match.group_id is not None:
            membership = await self._session.scalar(
                select(GroupMembership).where(
                    GroupMembership.group_id == match.group_id,
                    GroupMembership.team_id == team.id,
                )
            )
            if membership is None:
                self._session.add(
                    GroupMembership(
                        id=uuid.uuid4(),
                        group_id=match.group_id,
                        team_id=team.id,
                    )
                )
                counts.group_memberships_created += 1
        if match.group_id is None and placeholder is not None:
            slot = await self._session.scalar(
                select(KnockoutSlot).where(
                    KnockoutSlot.match_id == match.id,
                    KnockoutSlot.side == side,
                )
            )
            resolved_team_id = team.id if team is not None else None
            if slot is None:
                self._session.add(
                    KnockoutSlot(
                        id=uuid.uuid4(),
                        match_id=match.id,
                        side=side,
                        source_slot=placeholder,
                        resolved_team_id=resolved_team_id,
                        resolved_by_match_id=None,
                        resolution_observation_id=(
                            observation.id if resolved_team_id is not None else None
                        ),
                        resolved_at=(
                            _utc(observation.first_observed_at)
                            if resolved_team_id is not None
                            else None
                        ),
                    )
                )
                counts.knockout_slots_created += 1
            else:
                changed = _assign(slot, "source_slot", placeholder)
                if slot.resolved_team_id != resolved_team_id:
                    slot.resolved_team_id = resolved_team_id
                    slot.resolution_observation_id = (
                        observation.id if resolved_team_id is not None else None
                    )
                    slot.resolved_at = (
                        _utc(observation.first_observed_at)
                        if resolved_team_id is not None
                        else None
                    )
                    changed = True
                if changed:
                    counts.knockout_slots_updated += 1
        await self._session.flush()

    async def _ensure_team(
        self,
        provider: DataProvider,
        observation: Observation,
        *,
        entity_type: str,
        external_id: str,
        name: str,
        short_name: str | None,
        abbreviation: str | None,
        counts: MaterializationCounts,
    ) -> Team:
        _mapping, team = await self._mapped_model(
            provider.id,
            entity_type=entity_type,
            external_entity_id=external_id,
            model=Team,
        )
        fifa_code = (
            abbreviation.upper()
            if abbreviation is not None and len(abbreviation) == 3 and abbreviation.isalnum()
            else None
        )
        if team is not None:
            if team.short_name is None and short_name is not None:
                team.short_name = short_name[:80]
            if team.fifa_code is None and fifa_code is not None:
                code_owner = await self._session.scalar(
                    select(Team).where(Team.fifa_code == fifa_code)
                )
                if code_owner is None or code_owner.id == team.id:
                    team.fifa_code = fifa_code
            return team

        if fifa_code is not None:
            team = await self._session.scalar(select(Team).where(Team.fifa_code == fifa_code))
        if team is None:
            name_matches = list(
                (await self._session.scalars(select(Team).where(Team.name == name).limit(2))).all()
            )
            if len(name_matches) == 1:
                team = name_matches[0]
        if team is None:
            team = Team(
                id=uuid.uuid4(),
                name=name[:160],
                short_name=short_name[:80] if short_name is not None else None,
                fifa_code=fifa_code,
            )
            self._session.add(team)
            counts.teams_created += 1
        await self._bind_mapping(
            provider,
            observation,
            entity_type=entity_type,
            external_entity_id=external_id,
            canonical_entity_type="team",
            canonical_entity_id=team.id,
            counts=counts,
        )
        await self._session.flush()
        return team

    async def _materialize_official_result(
        self,
        provider: DataProvider,
        source: DataSource,
        observation: Observation,
        counts: MaterializationCounts,
    ) -> None:
        payload = observation.payload
        external_match_id = _text(payload.get("match_id"))
        score_a = _nonnegative_integer(payload.get("score_home"))
        score_b = _nonnegative_integer(payload.get("score_away"))
        if external_match_id is None or score_a is None or score_b is None:
            counts.observations_skipped += 1
            return
        _mapping, match = await self._mapped_model(
            provider.id,
            entity_type="match",
            external_entity_id=external_match_id,
            model=Match,
        )
        if match is None:
            counts.observations_skipped += 1
            await self._record_conflict(
                provider,
                source,
                observation,
                competing_claims=[
                    {
                        "observation_id": str(observation.id),
                        "reason": "official result has no materialized fixture mapping",
                    }
                ],
                counts=counts,
            )
            return

        penalties_a = _optional_nonnegative_integer(payload.get("penalty_score_home"))
        penalties_b = _optional_nonnegative_integer(payload.get("penalty_score_away"))
        provider_result_type = _optional_nonnegative_integer(payload.get("result_type"))
        regulation_a = score_a if provider_result_type == 1 else None
        regulation_b = score_b if provider_result_type == 1 else None
        extra_time_a = score_a if provider_result_type in {2, 3} else None
        extra_time_b = score_b if provider_result_type in {2, 3} else None
        existing = await self._session.scalar(
            select(OfficialResult).where(OfficialResult.match_id == match.id)
        )
        if existing is not None:
            locked_claim = (
                existing.score_a_final,
                existing.score_b_final,
                existing.score_a_penalties,
                existing.score_b_penalties,
            )
            observed_claim = (score_a, score_b, penalties_a, penalties_b)
            if locked_claim == observed_claim:
                counts.official_results_locked += 1
                return
            await self._record_conflict(
                provider,
                source,
                observation,
                competing_claims=[
                    {
                        "kind": "locked_official_result",
                        "official_result_id": str(existing.id),
                        "score_a_final": existing.score_a_final,
                        "score_b_final": existing.score_b_final,
                        "penalties_a": existing.score_a_penalties,
                        "penalties_b": existing.score_b_penalties,
                        "locked_at": _utc(existing.locked_at).isoformat(),
                    },
                    {
                        "kind": "incoming_observation",
                        "observation_id": str(observation.id),
                        "score_a": score_a,
                        "score_b": score_b,
                        "penalties_a": penalties_a,
                        "penalties_b": penalties_b,
                    },
                ],
                counts=counts,
            )
            return

        winner_team_id = await self._winner_team_id(
            provider.id,
            _text(payload.get("winner_team_id")),
        )
        confirmed_at = _utc(observation.first_observed_at)
        result = OfficialResult(
            id=uuid.uuid4(),
            match_id=match.id,
            score_a_final=score_a,
            score_b_final=score_b,
            score_a_90=regulation_a,
            score_b_90=regulation_b,
            score_a_extra_time=extra_time_a,
            score_b_extra_time=extra_time_b,
            score_a_penalties=penalties_a,
            score_b_penalties=penalties_b,
            provider_result_type=provider_result_type,
            winner_team_id=winner_team_id,
            confirmed_at=confirmed_at,
            locked_at=confirmed_at,
            source_reference=f"observation:{observation.id}",
        )
        self._session.add(result)
        match.status = "completed"
        counts.official_results_created += 1
        await self._session.flush()

    async def _winner_team_id(
        self,
        provider_id: uuid.UUID,
        external_team_id: str | None,
    ) -> uuid.UUID | None:
        if external_team_id is None:
            return None
        mapping = await self._current_mapping(
            provider_id,
            entity_type="team",
            external_entity_id=external_team_id,
        )
        if mapping is None or mapping.canonical_entity_type != "team":
            return None
        return mapping.canonical_entity_id

    async def _materialize_historical_result(
        self,
        provider: DataProvider,
        source: DataSource,
        observation: Observation,
        counts: MaterializationCounts,
    ) -> None:
        del source
        payload = observation.payload
        played_at = _parse_day(payload.get("match_date"))
        team_a_name = _text(payload.get("home_team"))
        team_b_name = _text(payload.get("away_team"))
        score_a = _nonnegative_integer(payload.get("home_score"))
        score_b = _nonnegative_integer(payload.get("away_score"))
        if (
            None in (played_at, team_a_name, team_b_name, score_a, score_b)
            or re.fullmatch(r"[0-9a-f]{64}", observation.provider_entity_id) is None
        ):
            counts.observations_skipped += 1
            return
        assert played_at is not None
        assert team_a_name is not None
        assert team_b_name is not None
        assert score_a is not None
        assert score_b is not None

        existing = await self._session.scalar(
            select(HistoricalMatchResult).where(
                HistoricalMatchResult.observation_id == observation.id
            )
        )
        if existing is not None:
            counts.historical_results_existing += 1
            return

        team_a = await self._ensure_team(
            provider,
            observation,
            entity_type="historical_team",
            external_id=team_a_name,
            name=team_a_name,
            short_name=None,
            abbreviation=None,
            counts=counts,
        )
        team_b = await self._ensure_team(
            provider,
            observation,
            entity_type="historical_team",
            external_id=team_b_name,
            name=team_b_name,
            short_name=None,
            abbreviation=None,
            counts=counts,
        )
        mapping = await self._current_mapping(
            provider.id,
            entity_type="historical_match",
            external_entity_id=observation.provider_entity_id,
        )
        if mapping is None:
            await self._bind_mapping(
                provider,
                observation,
                entity_type="historical_match",
                external_entity_id=observation.provider_entity_id,
                canonical_entity_type="historical_match",
                canonical_entity_id=uuid.uuid4(),
                counts=counts,
            )

        conservative_day_end = played_at + timedelta(days=1)
        provider_available_at = (
            _utc(observation.published_at)
            if observation.published_at is not None
            else _utc(observation.first_observed_at)
        )
        result_available_at = max(conservative_day_end, provider_available_at)
        neutral = payload.get("neutral")
        result = HistoricalMatchResult(
            id=uuid.uuid4(),
            observation_id=observation.id,
            external_key=observation.provider_entity_id,
            played_at=played_at,
            result_available_at=result_available_at,
            team_a_name=team_a_name[:160],
            team_b_name=team_b_name[:160],
            team_a_id=team_a.id,
            team_b_id=team_b.id,
            score_a=score_a,
            score_b=score_b,
            competition=(_text(payload.get("tournament")) or "")[:200],
            city=_limited_text(payload.get("city"), 160),
            country=_limited_text(payload.get("country"), 160),
            neutral_venue=neutral if isinstance(neutral, bool) else False,
            importance=1.0,
        )
        self._session.add(result)
        counts.historical_results_created += 1
        await self._session.flush()

    async def _mapped_model(
        self,
        provider_id: uuid.UUID,
        *,
        entity_type: str,
        external_entity_id: str,
        model: type[_ModelT],
    ) -> tuple[EntityMapping | None, _ModelT | None]:
        mapping = await self._current_mapping(
            provider_id,
            entity_type=entity_type,
            external_entity_id=external_entity_id,
        )
        if mapping is None:
            return None, None
        entity = await self._session.get(model, mapping.canonical_entity_id)
        if entity is None:
            raise BootstrapConfigurationError(
                f"{entity_type} mapping points to a missing canonical entity"
            )
        return mapping, entity

    async def _current_mapping(
        self,
        provider_id: uuid.UUID,
        *,
        entity_type: str,
        external_entity_id: str,
    ) -> EntityMapping | None:
        return cast(
            EntityMapping | None,
            await self._session.scalar(
                select(EntityMapping)
                .where(
                    EntityMapping.provider_id == provider_id,
                    EntityMapping.entity_type == entity_type,
                    EntityMapping.external_entity_id == external_entity_id,
                    EntityMapping.valid_to.is_(None),
                )
                .order_by(EntityMapping.version.desc())
                .limit(1)
            ),
        )

    async def _bind_mapping(
        self,
        provider: DataProvider,
        observation: Observation,
        *,
        entity_type: str,
        external_entity_id: str,
        canonical_entity_type: str,
        canonical_entity_id: uuid.UUID,
        counts: MaterializationCounts,
    ) -> EntityMapping:
        existing = await self._current_mapping(
            provider.id,
            entity_type=entity_type,
            external_entity_id=external_entity_id,
        )
        if existing is not None:
            if (
                existing.canonical_entity_type != canonical_entity_type
                or existing.canonical_entity_id != canonical_entity_id
            ):
                raise BootstrapConfigurationError(
                    "stable external entity ID is already bound to another canonical entity"
                )
            return existing
        mapping = EntityMapping(
            id=uuid.uuid4(),
            provider_id=provider.id,
            source_observation_id=observation.id,
            entity_type=entity_type,
            external_entity_id=external_entity_id,
            canonical_entity_type=canonical_entity_type,
            canonical_entity_id=canonical_entity_id,
            status=MappingStatus.AUTO.value,
            confidence=1.0,
            version=1,
            valid_from=_utc(observation.valid_from),
            valid_to=None,
            reason="deterministic provider external-ID materialization",
        )
        self._session.add(mapping)
        counts.mappings_created += 1
        await self._session.flush()
        return mapping

    async def _record_conflict(
        self,
        provider: DataProvider,
        source: DataSource,
        observation: Observation,
        *,
        competing_claims: list[dict[str, Any]],
        counts: MaterializationCounts,
    ) -> None:
        candidates = list(
            (
                await self._session.scalars(
                    select(DataConflict).where(
                        DataConflict.provider_id == provider.id,
                        DataConflict.source_id == source.id,
                        DataConflict.entity_type == observation.provider_entity_type,
                        DataConflict.external_entity_id == observation.provider_entity_id,
                        DataConflict.fact_type == observation.fact_type,
                        DataConflict.status == "open",
                    )
                )
            ).all()
        )
        if any(item.competing_claims == competing_claims for item in candidates):
            counts.conflicts_existing += 1
            return
        self._session.add(
            DataConflict(
                id=uuid.uuid4(),
                provider_id=provider.id,
                source_id=source.id,
                entity_type=observation.provider_entity_type,
                external_entity_id=observation.provider_entity_id,
                fact_type=observation.fact_type,
                competing_claims=competing_claims,
                status="open",
                detected_at=_utc(self._clock()),
            )
        )
        counts.conflicts_detected += 1
        await self._session.flush()

    async def _assess_coverage(
        self,
        provider: DataProvider,
        source: DataSource,
        *,
        expected_fixture_count: int | None,
    ) -> tuple[CoverageReport, ...]:
        reports: list[CoverageReport] = []
        now = _utc(self._clock())
        latest_fetch_at = await self._session.scalar(
            select(func.max(SourceFetch.fetched_at)).where(
                SourceFetch.provider_id == provider.id,
                SourceFetch.source_id == source.id,
                SourceFetch.state.in_(("completed", "duplicate", "not_modified")),
            )
        )
        for fact_type in _MATERIALIZED_FACT_TYPES:
            observed = int(
                await self._session.scalar(
                    select(func.count(func.distinct(Observation.provider_entity_id))).where(
                        Observation.provider_id == provider.id,
                        Observation.source_id == source.id,
                        Observation.fact_type == fact_type,
                    )
                )
                or 0
            )
            expected = expected_fixture_count if fact_type == "match.fixture" else None
            if expected is not None:
                completeness = min(observed / expected, 1.0)
                status = (
                    CoverageStatus.COVERED
                    if observed == expected
                    else CoverageStatus.PARTIAL
                    if observed > 0
                    else CoverageStatus.MISSING
                )
            else:
                completeness = 1.0 if observed > 0 else 0.0
                status = CoverageStatus.COVERED if observed > 0 else CoverageStatus.MISSING
            if observed == 0 and expected is None:
                continue
            bounds = (
                await self._session.execute(
                    select(
                        func.min(Observation.source_event_at),
                        func.max(Observation.source_event_at),
                    ).where(
                        Observation.provider_id == provider.id,
                        Observation.source_id == source.id,
                        Observation.fact_type == fact_type,
                    )
                )
            ).one()
            covered_from = _utc(bounds[0]) if bounds[0] is not None else None
            covered_to = (
                _utc(bounds[1]) + timedelta(microseconds=1) if bounds[1] is not None else None
            )
            report = CoverageReport(
                fact_type=fact_type,
                status=status,
                observed=observed,
                expected=expected,
                completeness=completeness,
            )
            reports.append(report)
            self._session.add(
                ProviderCoverage(
                    id=uuid.uuid4(),
                    provider_id=provider.id,
                    source_id=source.id,
                    scope_type="source",
                    scope_key=source.key,
                    fact_type=fact_type,
                    status=status.value,
                    completeness=completeness,
                    covered_from=covered_from,
                    covered_to=covered_to,
                    last_successful_fetch_at=(
                        _utc(latest_fetch_at) if latest_fetch_at is not None else None
                    ),
                    freshness_seconds=(
                        max(0, int((now - _utc(latest_fetch_at)).total_seconds()))
                        if latest_fetch_at is not None
                        else None
                    ),
                    details={"observed": observed, "expected": expected},
                    assessed_at=now,
                )
            )

        tournaments = list(
            (
                await self._session.scalars(
                    select(Tournament)
                    .join(
                        EntityMapping,
                        EntityMapping.canonical_entity_id == Tournament.id,
                    )
                    .where(
                        EntityMapping.provider_id == provider.id,
                        EntityMapping.entity_type == "tournament",
                        EntityMapping.valid_to.is_(None),
                    )
                )
            ).all()
        )
        for tournament in tournaments:
            fixture_count = int(
                await self._session.scalar(
                    select(func.count())
                    .select_from(Match)
                    .where(Match.tournament_id == tournament.id)
                )
                or 0
            )
            result_count = int(
                await self._session.scalar(
                    select(func.count())
                    .select_from(OfficialResult)
                    .join(Match, Match.id == OfficialResult.match_id)
                    .where(Match.tournament_id == tournament.id)
                )
                or 0
            )
            tournament.status = (
                "completed"
                if fixture_count > 0 and result_count == fixture_count
                else "in_progress"
                if result_count > 0
                else "scheduled"
            )
        return tuple(reports)


def _require_aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")


def _utc(value: datetime) -> datetime:
    # SQLite does not preserve timezone information. Values persisted by this
    # application are UTC, so a missing offset in the SQLite test backend is UTC.
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _module_sha256(adapter: ProviderAdapter) -> str:
    module = inspect.getmodule(type(adapter))
    module_file = getattr(module, "__file__", None)
    if isinstance(module_file, str):
        path = Path(module_file)
        if path.is_file():
            return hashlib.sha256(path.read_bytes()).hexdigest()
    try:
        source = inspect.getsource(type(adapter)).encode()
    except (OSError, TypeError) as exc:
        raise BootstrapConfigurationError(
            "adapter implementation cannot be hashed for parser provenance"
        ) from exc
    return hashlib.sha256(source).hexdigest()


def _text(value: Any) -> str | None:
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        result = str(value).strip()
        return result or None
    return None


def _limited_text(value: Any, maximum: int) -> str | None:
    result = _text(value)
    return result[:maximum] if result is not None else None


def _nonnegative_integer(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _optional_nonnegative_integer(value: Any) -> int | None:
    return None if value is None else _nonnegative_integer(value)


def _parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(UTC)


def _parse_day(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").replace(tzinfo=UTC)
    except ValueError:
        return None


def _preferred_name(value: Any) -> str | None:
    if not isinstance(value, list):
        return None
    candidates: list[tuple[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        locale = _text(item.get("locale"))
        description = _text(item.get("description"))
        if description is not None:
            candidates.append((locale or "", description))
    if not candidates:
        return None
    english = next(
        (description for locale, description in candidates if locale.lower().startswith("en")),
        None,
    )
    return english or candidates[0][1]


def _bounded_code(value: str, maximum: int) -> str:
    if len(value) <= maximum:
        return value
    digest = hashlib.sha256(value.encode()).hexdigest()[:16]
    prefix_length = maximum - len(digest) - 1
    return f"{value[:prefix_length]}-{digest}"


def _assign(instance: object, attribute: str, value: object) -> bool:
    if getattr(instance, attribute) == value:
        return False
    setattr(instance, attribute, value)
    return True


def _assign_datetime(instance: object, attribute: str, value: datetime) -> bool:
    current = getattr(instance, attribute)
    if isinstance(current, datetime) and _utc(current) == _utc(value):
        return False
    setattr(instance, attribute, value)
    return True


__all__ = [
    "BootstrapConfigurationError",
    "BootstrapMaterializationService",
    "CoverageReport",
    "HistoricalDatasetMetadata",
    "IncompleteFixtureCoverageError",
    "MaterializationCounts",
    "ProviderRegistration",
    "RegisteredProvider",
    "SyncReport",
]
