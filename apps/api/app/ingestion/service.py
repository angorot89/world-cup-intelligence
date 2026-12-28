from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.archive import RawObjectArchive
from app.ingestion.hashing import canonical_sha256, sha256_bytes
from app.models.provenance import (
    DataProvider,
    DataSource,
    EntityMapping,
    Observation,
    ObservationFieldSource,
    ParserVersion,
    RawSourceObject,
    SourceFetch,
)
from app.providers.base import ProviderAdapter, ProviderContractError
from app.schemas.provenance import (
    EnvironmentScope,
    FetchPlan,
    IngestionResult,
    NormalizedObservationInput,
)


class IngestionDisabledError(RuntimeError):
    pass


class SyntheticDataRejectedError(RuntimeError):
    pass


class IngestionConfigurationError(RuntimeError):
    pass


class IngestionService:
    """Archives provider bytes and emits normalized, provenance-complete facts."""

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

    async def ingest(
        self,
        adapter: ProviderAdapter,
        *,
        source_id: uuid.UUID,
        parser_version_id: uuid.UUID,
        plan: FetchPlan,
    ) -> IngestionResult:
        provider = await self._session.scalar(
            select(DataProvider).where(DataProvider.key == adapter.descriptor.key)
        )
        if provider is None:
            raise IngestionConfigurationError("adapter provider has not been registered")
        source = await self._session.get(DataSource, source_id)
        parser = await self._session.get(ParserVersion, parser_version_id)
        if source is None or source.provider_id != provider.id:
            raise IngestionConfigurationError("source does not belong to adapter provider")
        if parser is None or parser.provider_id != provider.id:
            raise IngestionConfigurationError("parser version does not belong to adapter provider")
        self._assert_enabled(provider, source)
        if provider.adapter_version != adapter.descriptor.adapter_version:
            raise IngestionConfigurationError("registered and runtime adapter versions differ")

        envelope = await adapter.fetch(plan)
        if envelope.resource_key != plan.resource_key:
            raise ProviderContractError("adapter returned a different stable resource key")
        raw_sha256 = sha256_bytes(envelope.body)
        archive_write = await self._archive.put_if_absent(raw_sha256, envelope.body)
        raw_object, existed = await self._raw_object(
            raw_sha256,
            storage_uri=archive_write.storage_uri,
            media_type=envelope.response_headers.get("content-type"),
            byte_length=len(envelope.body),
        )
        duplicate_fetch = await self._duplicate_fetch(
            source_id=source.id,
            parser_version_id=parser.id,
            resource_key=plan.resource_key,
            raw_object_id=raw_object.id,
        )

        fetch_id = uuid.uuid4()
        state = "completed"
        error_code: str | None = None
        error_detail: str | None = None
        normalized: Sequence[NormalizedObservationInput] = ()
        if envelope.status_code == 304:
            state = "not_modified"
        elif not 200 <= envelope.status_code < 300:
            state = "http_error"
            error_code = f"HTTP_{envelope.status_code}"
            error_detail = "provider returned a non-success response; exact body was archived"
        elif duplicate_fetch is not None:
            state = "duplicate"
        else:
            try:
                normalized = await adapter.normalize(envelope, parser_version=parser.version)
            except ProviderContractError as exc:
                state = "parse_failed"
                error_code = type(exc).__name__
                error_detail = str(exc)[:1000]

        if provider.environment_scope == EnvironmentScope.TEST:
            if not self._allow_test_fixtures:
                raise SyntheticDataRejectedError(
                    "test providers are disabled outside explicit test mode"
                )
            if any(not item.is_synthetic for item in normalized):
                raise SyntheticDataRejectedError(
                    "test providers may emit only labeled test fixtures"
                )
        elif any(item.is_synthetic for item in normalized):
            raise SyntheticDataRejectedError("synthetic observations are forbidden in production")

        now = self._aware_utc(self._clock())
        created = 0
        deduplicated = 0
        observations_and_evidence: list[Observation | ObservationFieldSource] = []
        for item in normalized:
            mapped_type, mapped_id = await self._mapped_entity(provider.id, item)
            observation_hash, payload_sha256 = self._observation_hash(
                provider.id,
                source.id,
                item,
                canonical_entity_type=mapped_type,
                canonical_entity_id=mapped_id,
            )
            existing = await self._session.scalar(
                select(Observation).where(Observation.observation_hash == observation_hash)
            )
            if existing is None:
                observation = Observation(
                    id=uuid.uuid4(),
                    provider_id=provider.id,
                    source_id=source.id,
                    source_fetch_id=fetch_id,
                    raw_object_id=raw_object.id,
                    parser_version_id=parser.id,
                    supersedes_observation_id=item.supersedes_observation_id,
                    provider_entity_type=item.provider_entity_type,
                    provider_entity_id=item.provider_entity_id,
                    canonical_entity_type=mapped_type,
                    canonical_entity_id=mapped_id,
                    claim_key=item.claim_key,
                    fact_type=item.fact_type,
                    data_class=item.data_class,
                    payload=item.payload,
                    payload_sha256=payload_sha256,
                    observation_hash=observation_hash,
                    source_event_at=item.source_event_at,
                    published_at=item.published_at,
                    publication_time_quality=item.publication_time_quality,
                    first_observed_at=envelope.fetched_at,
                    ingested_at=now,
                    valid_from=item.valid_from,
                    valid_to=item.valid_to,
                    recorded_from=now,
                    recorded_to=None,
                    confidence=item.confidence,
                    is_synthetic=item.is_synthetic,
                    fixture_label=item.fixture_label,
                )
                observations_and_evidence.append(observation)
                created += 1
            else:
                observation = existing
                deduplicated += 1

            pointers = [f"/{self._escape_pointer(key)}" for key in sorted(item.payload)] or [""]
            observations_and_evidence.extend(
                ObservationFieldSource(
                    observation_id=observation.id,
                    source_fetch_id=fetch_id,
                    raw_object_id=raw_object.id,
                    json_pointer=pointer,
                    precedence=provider.priority,
                    selected=True,
                )
                for pointer in pointers
            )

        fetch = SourceFetch(
            id=fetch_id,
            provider_id=provider.id,
            source_id=source.id,
            parser_version_id=parser.id,
            raw_object_id=raw_object.id,
            duplicate_of_fetch_id=duplicate_fetch.id if duplicate_fetch is not None else None,
            resource_key=plan.resource_key,
            request_method=envelope.request_method,
            request_url=envelope.request_url,
            request_headers={key.lower(): value for key, value in plan.conditional_headers.items()},
            response_status=envelope.status_code,
            response_headers=envelope.response_headers,
            response_sha256=raw_sha256,
            adapter_version=adapter.descriptor.adapter_version,
            fetched_at=envelope.fetched_at,
            duration_ms=envelope.duration_ms,
            attempt_count=envelope.attempt_count,
            state=state,
            error_code=error_code,
            error_detail=error_detail,
            observations_created=created,
            observations_deduplicated=deduplicated,
        )
        # Persist the parent source-fetch row before the observations and field
        # sources that reference it. Flush ordering is driven by ORM
        # relationship() dependencies, and these children carry only bare
        # ForeignKey columns, so without this explicit flush SQLAlchemy may emit
        # the child INSERTs first and violate fk_observations_source_fetch_id.
        self._session.add(fetch)
        await self._session.flush()
        self._session.add_all(observations_and_evidence)
        await self._session.flush()
        return IngestionResult(
            fetch_id=fetch.id,
            raw_object_id=raw_object.id,
            raw_sha256=raw_sha256,
            state=state,
            duplicate_content=duplicate_fetch is not None or existed,
            observations_created=created,
            observations_deduplicated=deduplicated,
        )

    @staticmethod
    def _assert_enabled(provider: DataProvider, source: DataSource) -> None:
        if not provider.enabled or provider.admin_disabled_at is not None:
            raise IngestionDisabledError("provider is administratively disabled")
        if not source.enabled:
            raise IngestionDisabledError("data source is disabled")
        if (
            provider.environment_scope == EnvironmentScope.PRODUCTION
            and provider.terms_reviewed_at is None
        ):
            raise IngestionDisabledError(
                "provider terms must be reviewed before production ingestion"
            )

    async def _raw_object(
        self,
        sha256: str,
        *,
        storage_uri: str,
        media_type: str | None,
        byte_length: int,
    ) -> tuple[RawSourceObject, bool]:
        existing = await self._session.scalar(
            select(RawSourceObject).where(RawSourceObject.sha256 == sha256)
        )
        if existing is not None:
            if existing.byte_length != byte_length:
                raise RuntimeError("raw object hash collision or corrupt metadata")
            return existing, True
        raw = RawSourceObject(
            id=uuid.uuid4(),
            sha256=sha256,
            storage_uri=storage_uri,
            media_type=media_type,
            byte_length=byte_length,
            retention_class="audit",
        )
        self._session.add(raw)
        return raw, False

    async def _duplicate_fetch(
        self,
        *,
        source_id: uuid.UUID,
        parser_version_id: uuid.UUID,
        resource_key: str,
        raw_object_id: uuid.UUID,
    ) -> SourceFetch | None:
        statement: Select[tuple[SourceFetch]] = (
            select(SourceFetch)
            .where(
                SourceFetch.source_id == source_id,
                SourceFetch.parser_version_id == parser_version_id,
                SourceFetch.resource_key == resource_key,
                SourceFetch.raw_object_id == raw_object_id,
                SourceFetch.state.in_(("completed", "duplicate")),
            )
            .order_by(SourceFetch.fetched_at.asc(), SourceFetch.id.asc())
            .limit(1)
        )
        return cast(SourceFetch | None, await self._session.scalar(statement))

    async def _mapped_entity(
        self,
        provider_id: uuid.UUID,
        item: NormalizedObservationInput,
    ) -> tuple[str | None, uuid.UUID | None]:
        if item.canonical_entity_id is not None:
            return item.canonical_entity_type, item.canonical_entity_id
        mapping = await self._session.scalar(
            select(EntityMapping)
            .where(
                EntityMapping.provider_id == provider_id,
                EntityMapping.entity_type == item.provider_entity_type,
                EntityMapping.external_entity_id == item.provider_entity_id,
                EntityMapping.valid_to.is_(None),
            )
            .order_by(EntityMapping.version.desc())
            .limit(1)
        )
        if mapping is None:
            return None, None
        return mapping.canonical_entity_type, mapping.canonical_entity_id

    @staticmethod
    def _observation_hash(
        provider_id: uuid.UUID,
        source_id: uuid.UUID,
        item: NormalizedObservationInput,
        *,
        canonical_entity_type: str | None,
        canonical_entity_id: uuid.UUID | None,
    ) -> tuple[str, str]:
        payload_sha256 = canonical_sha256(item.payload)
        identity: dict[str, Any] = {
            "provider_id": str(provider_id),
            "source_id": str(source_id),
            "provider_entity_type": item.provider_entity_type,
            "provider_entity_id": item.provider_entity_id,
            "claim_key": item.claim_key,
            "fact_type": item.fact_type,
            "data_class": item.data_class,
            "payload_sha256": payload_sha256,
            "source_event_at": IngestionService._iso(item.source_event_at),
            "published_at": IngestionService._iso(item.published_at),
            "publication_time_quality": item.publication_time_quality,
            "valid_from": IngestionService._iso(item.valid_from),
            "valid_to": IngestionService._iso(item.valid_to),
            "canonical_entity_type": canonical_entity_type,
            "canonical_entity_id": (
                str(canonical_entity_id) if canonical_entity_id is not None else None
            ),
            "supersedes_observation_id": (
                str(item.supersedes_observation_id)
                if item.supersedes_observation_id is not None
                else None
            ),
            "confidence": item.confidence,
            "is_synthetic": item.is_synthetic,
            "fixture_label": item.fixture_label,
        }
        return canonical_sha256(identity), payload_sha256

    @staticmethod
    def _iso(value: datetime | None) -> str | None:
        return value.astimezone(UTC).isoformat() if value is not None else None

    @staticmethod
    def _aware_utc(value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("ingestion clock must return a timezone-aware datetime")
        return value.astimezone(UTC)

    @staticmethod
    def _escape_pointer(value: str) -> str:
        return value.replace("~", "~0").replace("/", "~1")
