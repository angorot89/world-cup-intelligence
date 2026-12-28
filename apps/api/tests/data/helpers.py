from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.archive import ArchiveWriteResult
from app.models.provenance import DataProvider, DataSource, ParserVersion
from app.schemas.provenance import (
    EnvironmentScope,
    FetchPlan,
    NormalizedObservationInput,
    ProviderDescriptor,
    ProviderHealthResult,
    ProviderHealthStatus,
    ProviderKind,
    RawFetchEnvelope,
)


class MemoryArchive:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    async def put_if_absent(self, sha256: str, content: bytes) -> ArchiveWriteResult:
        created = sha256 not in self.objects
        self.objects.setdefault(sha256, content)
        return ArchiveWriteResult(storage_uri=f"memory://TEST_FIXTURE/{sha256}", created=created)


class TestFixtureAdapter:
    __test__ = False

    def __init__(
        self,
        *,
        body: bytes,
        fetched_at: datetime,
        observations: Sequence[NormalizedObservationInput],
    ) -> None:
        self.body = body
        self.fetched_at = fetched_at
        self.observations = observations
        self.normalize_calls = 0
        self._descriptor = ProviderDescriptor(
            key="test.fixture.provider",
            display_name="TEST_FIXTURE: provider",
            kind=ProviderKind.OPEN,
            adapter_version="test-v1",
            capabilities=("TEST_FIXTURE",),
            entity_namespace="TEST_FIXTURE",
            supplied_temporal_fields=("TEST_FIXTURE",),
            license_name="TEST_FIXTURE only",
            requests_per_minute=1,
            cache_ttl_seconds=0,
        )

    @property
    def descriptor(self) -> ProviderDescriptor:
        return self._descriptor

    async def fetch(self, plan: FetchPlan) -> RawFetchEnvelope:
        return RawFetchEnvelope(
            resource_key=plan.resource_key,
            request_url=f"https://fixture.invalid/{plan.resource_key}",
            status_code=200,
            response_headers={"content-type": "application/json"},
            body=self.body,
            fetched_at=self.fetched_at,
            duration_ms=1,
            attempt_count=1,
        )

    async def normalize(
        self, envelope: RawFetchEnvelope, *, parser_version: str
    ) -> Sequence[NormalizedObservationInput]:
        del envelope, parser_version
        self.normalize_calls += 1
        return self.observations

    async def healthcheck(self) -> ProviderHealthResult:
        return ProviderHealthResult(
            status=ProviderHealthStatus.HEALTHY,
            checked_at=datetime.now(UTC),
            latency_ms=1,
            status_code=200,
        )


async def register_test_provider(
    session: AsyncSession,
) -> tuple[DataProvider, DataSource, ParserVersion]:
    provider = DataProvider(
        id=uuid.uuid4(),
        key="test.fixture.provider",
        display_name="TEST_FIXTURE: provider",
        kind="open",
        priority=50,
        environment_scope=EnvironmentScope.TEST,
        enabled=True,
        capabilities={"TEST_FIXTURE": True},
        entity_namespace="TEST_FIXTURE",
        temporal_semantics={"TEST_FIXTURE": True},
        license_name="TEST_FIXTURE only",
        adapter_version="test-v1",
        requests_per_minute=1,
        cache_ttl_seconds=0,
    )
    source = DataSource(
        provider_id=provider.id,
        key="TEST_FIXTURE",
        display_name="TEST_FIXTURE: source",
        enabled=True,
        resource_namespace="TEST_FIXTURE",
        coverage_definition={"TEST_FIXTURE": True},
        retention_policy={"TEST_FIXTURE": True},
    )
    parser = ParserVersion(
        provider_id=provider.id,
        name="TEST_FIXTURE",
        version="test-v1",
        code_sha256="a" * 64,
        schema_version="TEST_FIXTURE",
    )
    session.add_all([provider, source, parser])
    await session.flush()
    return provider, source, parser


def synthetic_observation(
    *,
    entity: str,
    fact_type: str,
    published_at: datetime | None,
    valid_from: datetime,
    payload: dict[str, object],
    data_class: str = "pre_match",
    publication_quality: str = "provider",
    canonical_entity_id: uuid.UUID | None = None,
    canonical_entity_type: str | None = None,
) -> NormalizedObservationInput:
    return NormalizedObservationInput(
        provider_entity_type=canonical_entity_type or "team",
        provider_entity_id=entity,
        claim_key=f"TEST_FIXTURE:{entity}:{fact_type}",
        fact_type=fact_type,
        data_class=data_class,
        payload=payload,
        source_event_at=valid_from,
        published_at=published_at,
        publication_time_quality=publication_quality,
        valid_from=valid_from,
        canonical_entity_type=canonical_entity_type,
        canonical_entity_id=canonical_entity_id,
        is_synthetic=True,
        fixture_label=f"TEST_FIXTURE:{entity}",
    )
