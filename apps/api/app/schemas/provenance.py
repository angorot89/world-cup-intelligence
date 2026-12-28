from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any, Self

from pydantic import Field, field_validator, model_validator

from app.schemas.common import APIModel


class ProviderKind(StrEnum):
    OFFICIAL = "official"
    LICENSED = "licensed"
    OPEN = "open"
    MANUAL = "manual"


class EnvironmentScope(StrEnum):
    PRODUCTION = "production"
    TEST = "test"


class ObservationDataClass(StrEnum):
    PRE_MATCH = "pre_match"
    OFFICIAL_STATE = "official_state"
    OUTCOME = "outcome"
    POST_MATCH_EVENT = "post_match_event"
    MANUAL = "manual"


class PublicationTimeQuality(StrEnum):
    PROVIDER = "provider"
    VERIFIED = "verified"
    INFERRED = "inferred"
    UNKNOWN = "unknown"

    @property
    def supports_reconstruction(self) -> bool:
        return self in {self.PROVIDER, self.VERIFIED}


class KnowledgeMode(StrEnum):
    AS_KNOWN = "as_known"
    RECONSTRUCTED = "reconstructed"


class ProviderHealthStatus(StrEnum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"
    DISABLED = "disabled"


class CoverageStatus(StrEnum):
    COVERED = "covered"
    PARTIAL = "partial"
    MISSING = "missing"
    STALE = "stale"
    DISABLED = "disabled"


class MappingStatus(StrEnum):
    AUTO = "auto"
    MANUAL = "manual"
    CONFLICT = "conflict"
    RETIRED = "retired"


class ConflictStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class FetchPlan(APIModel):
    resource_key: str = Field(min_length=1, max_length=300)
    path: str = Field(min_length=1, max_length=1000)
    query: dict[str, str | int | bool] = Field(default_factory=dict)
    conditional_headers: dict[str, str] = Field(default_factory=dict)

    @field_validator("path")
    @classmethod
    def require_relative_path(cls, value: str) -> str:
        if value.startswith(("http://", "https://", "//")):
            raise ValueError("provider fetch paths must be relative to the approved base URL")
        return value

    @field_validator("conditional_headers")
    @classmethod
    def restrict_persistable_headers(cls, value: dict[str, str]) -> dict[str, str]:
        allowed = {"if-none-match", "if-modified-since"}
        if any(key.lower() not in allowed for key in value):
            raise ValueError(
                "only safe conditional request headers may be supplied in a fetch plan"
            )
        return value


class ProviderDescriptor(APIModel):
    key: str = Field(pattern=r"^[a-z0-9][a-z0-9_.-]{1,79}$")
    display_name: str = Field(min_length=1, max_length=160)
    kind: ProviderKind
    adapter_version: str = Field(min_length=1, max_length=80)
    capabilities: tuple[str, ...]
    competitions: tuple[str, ...] = ()
    entity_namespace: str = Field(min_length=1, max_length=160)
    supplied_temporal_fields: tuple[str, ...]
    license_name: str = Field(min_length=1, max_length=200)
    license_url: str | None = Field(default=None, max_length=1000)
    attribution: str | None = Field(default=None, max_length=1000)
    requests_per_minute: int = Field(gt=0, le=10000)
    cache_ttl_seconds: int = Field(ge=0, le=2_592_000)
    supports_historical_revisions: bool = False
    supplies_original_publication_time: bool = False


class RawFetchEnvelope(APIModel):
    resource_key: str
    request_url: str
    request_method: str = "GET"
    status_code: int = Field(ge=100, le=599)
    response_headers: dict[str, str]
    body: bytes
    fetched_at: datetime
    duration_ms: int = Field(ge=0)
    attempt_count: int = Field(ge=1)

    @field_validator("fetched_at")
    @classmethod
    def require_aware_fetch_time(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("fetched_at must be timezone-aware")
        return value


class NormalizedObservationInput(APIModel):
    provider_entity_type: str = Field(min_length=1, max_length=80)
    provider_entity_id: str = Field(min_length=1, max_length=300)
    claim_key: str = Field(min_length=1, max_length=500)
    fact_type: str = Field(min_length=1, max_length=120)
    data_class: ObservationDataClass
    payload: dict[str, Any]
    source_event_at: datetime | None = None
    published_at: datetime | None = None
    publication_time_quality: PublicationTimeQuality = PublicationTimeQuality.UNKNOWN
    valid_from: datetime
    valid_to: datetime | None = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    canonical_entity_type: str | None = Field(default=None, max_length=80)
    canonical_entity_id: uuid.UUID | None = None
    supersedes_observation_id: uuid.UUID | None = None
    is_synthetic: bool = False
    fixture_label: str | None = Field(default=None, max_length=200)

    @field_validator("source_event_at", "published_at", "valid_from", "valid_to")
    @classmethod
    def require_aware_times(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("observation timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_temporal_and_fixture_semantics(self) -> Self:
        if self.valid_to is not None and self.valid_to <= self.valid_from:
            raise ValueError("valid_to must be later than valid_from")
        if self.published_at is None and self.publication_time_quality not in {
            PublicationTimeQuality.UNKNOWN,
            PublicationTimeQuality.INFERRED,
        }:
            raise ValueError("publication-time quality cannot be trusted without published_at")
        if self.is_synthetic and (
            self.fixture_label is None or not self.fixture_label.startswith("TEST_FIXTURE:")
        ):
            raise ValueError("synthetic observations require a TEST_FIXTURE: label")
        if not self.is_synthetic and self.fixture_label is not None:
            raise ValueError("fixture_label is reserved for synthetic test observations")
        return self


class ProviderHealthResult(APIModel):
    status: ProviderHealthStatus
    checked_at: datetime
    latency_ms: int = Field(ge=0)
    status_code: int | None = Field(default=None, ge=100, le=599)
    message: str | None = Field(default=None, max_length=1000)

    @field_validator("checked_at")
    @classmethod
    def require_aware_checked_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("checked_at must be timezone-aware")
        return value


class IngestionResult(APIModel):
    fetch_id: uuid.UUID
    raw_object_id: uuid.UUID
    raw_sha256: str
    state: str
    duplicate_content: bool
    observations_created: int
    observations_deduplicated: int


class SnapshotCreate(APIModel):
    purpose: str = Field(min_length=1, max_length=160)
    cutoff_at: datetime
    effective_at: datetime | None = None
    knowledge_mode: KnowledgeMode
    target_match_id: uuid.UUID | None = None
    required_fact_types: tuple[str, ...] = ()
    fact_types: tuple[str, ...] = ()
    source_ids: tuple[uuid.UUID, ...] = ()
    canonical_entity_ids: tuple[uuid.UUID, ...] = ()
    feature_definition_versions: dict[str, str] = Field(default_factory=dict)
    code_version: str = Field(min_length=1, max_length=160)
    configuration_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("cutoff_at", "effective_at")
    @classmethod
    def require_aware_snapshot_times(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("snapshot timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def default_and_check_effective_at(self) -> Self:
        if self.effective_at is None:
            self.effective_at = self.cutoff_at
        return self


class SnapshotItemManifest(APIModel):
    ordinal: int = Field(ge=0)
    observation_id: uuid.UUID
    observation_hash: str
    raw_sha256: str
    fact_type: str
    source_id: uuid.UUID


class SnapshotManifest(APIModel):
    purpose: str
    cutoff_at: datetime
    effective_at: datetime
    knowledge_mode: KnowledgeMode
    target_match_id: uuid.UUID | None
    observations: tuple[SnapshotItemManifest, ...]
    resolution_versions: tuple[dict[str, Any], ...]
    feature_definition_versions: dict[str, str]
    code_version: str
    configuration_hash: str
    completeness: dict[str, Any]


class LeakageFailure(APIModel):
    rule: str
    observation_id: uuid.UUID | None = None
    detail: str


class LeakageReport(APIModel):
    validation_id: uuid.UUID
    snapshot_id: uuid.UUID
    passed: bool
    rules_version: str
    validation_hash: str
    pass_hash: str | None
    failures: tuple[LeakageFailure, ...]
    evidence: dict[str, Any]
