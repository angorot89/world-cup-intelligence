from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    event,
    false,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class DataProvider(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "data_providers"
    __table_args__ = (
        UniqueConstraint("key", name="uq_data_providers_key"),
        CheckConstraint("priority >= 0", name="priority_nonnegative"),
        CheckConstraint(
            "environment_scope IN ('production', 'test')", name="valid_environment_scope"
        ),
        CheckConstraint(
            "admin_disabled_at IS NULL OR admin_disabled_reason IS NOT NULL",
            name="disabled_requires_reason",
        ),
    )

    key: Mapped[str] = mapped_column(String(80), nullable=False)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    priority: Mapped[int] = mapped_column(
        Integer, nullable=False, default=100, server_default="100"
    )
    environment_scope: Mapped[str] = mapped_column(
        String(16), nullable=False, default="production", server_default="production"
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    capabilities: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    entity_namespace: Mapped[str] = mapped_column(String(160), nullable=False)
    temporal_semantics: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    license_name: Mapped[str] = mapped_column(String(200), nullable=False)
    license_url: Mapped[str | None] = mapped_column(String(1000))
    attribution: Mapped[str | None] = mapped_column(String(1000))
    terms_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    adapter_version: Mapped[str] = mapped_column(String(80), nullable=False)
    requests_per_minute: Mapped[int] = mapped_column(Integer, nullable=False)
    cache_ttl_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    admin_disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    admin_disabled_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    admin_disabled_reason: Mapped[str | None] = mapped_column(String(1000))


class DataSource(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "data_sources"
    __table_args__ = (UniqueConstraint("provider_id", "key", name="uq_data_sources_provider_key"),)

    provider_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_providers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    key: Mapped[str] = mapped_column(String(120), nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    resource_namespace: Mapped[str] = mapped_column(String(300), nullable=False)
    coverage_definition: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    retention_policy: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    required_attribution: Mapped[str | None] = mapped_column(String(1000))
    disabled_reason: Mapped[str | None] = mapped_column(String(1000))


class ParserVersion(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "parser_versions"
    __table_args__ = (
        UniqueConstraint("provider_id", "name", "version", name="uq_parser_versions_identity"),
        CheckConstraint("length(code_sha256) = 64", name="code_sha256_length"),
    )

    provider_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_providers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    version: Mapped[str] = mapped_column(String(80), nullable=False)
    code_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class RawSourceObject(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "raw_source_objects"
    __table_args__ = (
        UniqueConstraint("sha256", name="uq_raw_source_objects_sha256"),
        CheckConstraint("length(sha256) = 64", name="sha256_length"),
        CheckConstraint("byte_length >= 0", name="byte_length_nonnegative"),
    )

    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    storage_uri: Mapped[str] = mapped_column(String(2000), nullable=False)
    media_type: Mapped[str | None] = mapped_column(String(255))
    byte_length: Mapped[int] = mapped_column(Integer, nullable=False)
    retention_class: Mapped[str] = mapped_column(String(80), nullable=False, default="audit")
    retained_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class SourceFetch(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "source_fetches"
    __table_args__ = (
        CheckConstraint("duration_ms >= 0", name="duration_nonnegative"),
        CheckConstraint("attempt_count >= 1", name="attempt_count_positive"),
        CheckConstraint("length(response_sha256) = 64", name="response_sha256_length"),
    )

    provider_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_providers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_sources.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    parser_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parser_versions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    raw_object_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("raw_source_objects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    duplicate_of_fetch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("source_fetches.id", ondelete="RESTRICT"), index=True
    )
    resource_key: Mapped[str] = mapped_column(String(300), nullable=False, index=True)
    request_method: Mapped[str] = mapped_column(String(12), nullable=False)
    request_url: Mapped[str] = mapped_column(String(2000), nullable=False)
    request_headers: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    response_status: Mapped[int] = mapped_column(Integer, nullable=False)
    response_headers: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    response_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    adapter_version: Mapped[str] = mapped_column(String(80), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    error_code: Mapped[str | None] = mapped_column(String(120))
    error_detail: Mapped[str | None] = mapped_column(String(1000))
    observations_created: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    observations_deduplicated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Observation(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "observations"
    __table_args__ = (
        UniqueConstraint("observation_hash", name="uq_observations_observation_hash"),
        CheckConstraint("length(payload_sha256) = 64", name="payload_sha256_length"),
        CheckConstraint("length(observation_hash) = 64", name="observation_hash_length"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence_range"),
        CheckConstraint("valid_to IS NULL OR valid_to > valid_from", name="valid_interval"),
        CheckConstraint(
            "recorded_to IS NULL OR recorded_to > recorded_from", name="recorded_interval"
        ),
        CheckConstraint(
            "is_synthetic = false OR fixture_label LIKE 'TEST_FIXTURE:%'",
            name="synthetic_requires_fixture_label",
        ),
    )

    provider_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_providers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_sources.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    source_fetch_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("source_fetches.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    raw_object_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("raw_source_objects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    parser_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parser_versions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    supersedes_observation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("observations.id", ondelete="RESTRICT"), index=True
    )
    provider_entity_type: Mapped[str] = mapped_column(String(80), nullable=False)
    provider_entity_id: Mapped[str] = mapped_column(String(300), nullable=False)
    canonical_entity_type: Mapped[str | None] = mapped_column(String(80))
    canonical_entity_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    claim_key: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    fact_type: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    data_class: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    observation_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    publication_time_quality: Mapped[str] = mapped_column(
        String(24), nullable=False, default="unknown", server_default="unknown"
    )
    first_observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    valid_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    recorded_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    recorded_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    fixture_label: Mapped[str | None] = mapped_column(String(200))


class ObservationFieldSource(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "observation_field_sources"
    __table_args__ = (
        UniqueConstraint(
            "observation_id", "json_pointer", "source_fetch_id", name="uq_field_source_evidence"
        ),
        CheckConstraint("precedence >= 0", name="precedence_nonnegative"),
    )

    observation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("observations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    source_fetch_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("source_fetches.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    raw_object_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("raw_source_objects.id", ondelete="RESTRICT"), nullable=False
    )
    json_pointer: Mapped[str] = mapped_column(String(500), nullable=False)
    precedence: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    selected: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class EntityMapping(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "entity_mappings"
    __table_args__ = (
        UniqueConstraint(
            "provider_id",
            "entity_type",
            "external_entity_id",
            "version",
            name="uq_entity_mappings_revision",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence_range"),
        CheckConstraint("valid_to IS NULL OR valid_to > valid_from", name="valid_interval"),
    )

    provider_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_providers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    source_observation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("observations.id", ondelete="RESTRICT"), index=True
    )
    entity_type: Mapped[str] = mapped_column(String(80), nullable=False)
    external_entity_id: Mapped[str] = mapped_column(String(300), nullable=False)
    canonical_entity_type: Mapped[str] = mapped_column(String(80), nullable=False)
    canonical_entity_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    reason: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DataConflict(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "data_conflicts"

    provider_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_providers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("data_sources.id", ondelete="RESTRICT"), index=True
    )
    entity_type: Mapped[str] = mapped_column(String(80), nullable=False)
    external_entity_id: Mapped[str] = mapped_column(String(300), nullable=False)
    fact_type: Mapped[str | None] = mapped_column(String(120))
    competing_claims: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open", index=True)
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ResolutionDecision(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "resolution_decisions"
    __table_args__ = (
        UniqueConstraint("conflict_id", "version", name="uq_resolution_decisions_version"),
        CheckConstraint("version >= 1", name="version_positive"),
    )

    conflict_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_conflicts.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    policy: Mapped[str] = mapped_column(String(120), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(80), nullable=False)
    selected_canonical_entity_type: Mapped[str | None] = mapped_column(String(80))
    selected_canonical_entity_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    selected_observation_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    reason: Mapped[str] = mapped_column(String(1000), nullable=False)
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ManualOverride(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "manual_overrides"
    __table_args__ = (
        UniqueConstraint("observation_id", name="uq_manual_overrides_observation_id"),
    )

    observation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("observations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    actor_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    reason: Mapped[str] = mapped_column(String(1000), nullable=False)
    documentary_reference: Mapped[str] = mapped_column(String(2000), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class SourceHealthCheck(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "source_health_checks"
    __table_args__ = (
        CheckConstraint("latency_ms >= 0", name="latency_nonnegative"),
        CheckConstraint("consecutive_failures >= 0", name="failures_nonnegative"),
    )

    provider_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_providers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("data_sources.id", ondelete="RESTRICT"), index=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    status_code: Mapped[int | None] = mapped_column(Integer)
    message: Mapped[str | None] = mapped_column(String(1000))
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class ProviderCoverage(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "provider_coverage"
    __table_args__ = (
        CheckConstraint("completeness >= 0 AND completeness <= 1", name="completeness_range"),
        CheckConstraint(
            "covered_to IS NULL OR covered_to > covered_from", name="coverage_interval"
        ),
    )

    provider_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_providers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_sources.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    scope_type: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    scope_key: Mapped[str] = mapped_column(String(300), nullable=False, index=True)
    fact_type: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    completeness: Mapped[float] = mapped_column(Float, nullable=False)
    covered_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    covered_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_successful_fetch_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    freshness_seconds: Mapped[int | None] = mapped_column(Integer)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    assessed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )


class DataSnapshot(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "data_snapshots"
    __table_args__ = (
        UniqueConstraint("manifest_sha256", name="uq_data_snapshots_manifest_sha256"),
        CheckConstraint("length(manifest_sha256) = 64", name="manifest_sha256_length"),
    )

    purpose: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    cutoff_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    knowledge_mode: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    target_match_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    feature_definition_versions: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    code_version: Mapped[str] = mapped_column(String(160), nullable=False)
    configuration_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    completeness_report: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    manifest: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    manifest_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DataSnapshotItem(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "data_snapshot_items"
    __table_args__ = (
        UniqueConstraint("snapshot_id", "ordinal", name="uq_snapshot_items_ordinal"),
        UniqueConstraint("snapshot_id", "observation_id", name="uq_snapshot_items_observation"),
        CheckConstraint("ordinal >= 0", name="ordinal_nonnegative"),
    )

    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_snapshots.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    observation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("observations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    observation_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    resolution_versions: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )


class LeakageValidation(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "leakage_validations"
    __table_args__ = (
        CheckConstraint("length(validation_sha256) = 64", name="validation_sha256_length"),
        CheckConstraint(
            "pass_sha256 IS NULL OR length(pass_sha256) = 64", name="pass_sha256_length"
        ),
    )

    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_snapshots.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    rules_version: Mapped[str] = mapped_column(String(80), nullable=False)
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False, index=True)
    failures: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    input_evidence: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    validation_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    pass_sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    validated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ImmutableProvenanceRecordError(RuntimeError):
    """Raised when application ORM code tries to rewrite append-only provenance."""


def _deny_update_or_delete(_mapper: object, _connection: object, target: object) -> None:
    raise ImmutableProvenanceRecordError(
        f"{type(target).__name__} is append-only; create a new revision instead"
    )


for _immutable_model in (
    ParserVersion,
    RawSourceObject,
    SourceFetch,
    Observation,
    ObservationFieldSource,
    ResolutionDecision,
    ManualOverride,
    SourceHealthCheck,
    ProviderCoverage,
    DataSnapshot,
    DataSnapshotItem,
    LeakageValidation,
):
    event.listen(_immutable_model, "before_update", _deny_update_or_delete)
    event.listen(_immutable_model, "before_delete", _deny_update_or_delete)


del _immutable_model
