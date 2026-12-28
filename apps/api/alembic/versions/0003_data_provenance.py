"""Add provider ingestion, immutable provenance, cutoff snapshots, and leakage reports."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003_data_provenance"
down_revision: str | None = "0002_competition_core"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def id_column() -> sa.Column:
    return sa.Column("id", sa.Uuid(), nullable=False)


def created_at_column() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )


def timestamp_columns() -> list[sa.Column]:
    return [
        created_at_column(),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    ]


def create_indexes(table: str, columns: Sequence[str]) -> None:
    for column in columns:
        op.create_index(op.f(f"ix_{table}_{column}"), table, [column])


def upgrade() -> None:
    op.create_table(
        "data_providers",
        sa.Column("key", sa.String(length=80), nullable=False),
        sa.Column("display_name", sa.String(length=160), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="100"),
        sa.Column(
            "environment_scope", sa.String(length=16), nullable=False, server_default="production"
        ),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("capabilities", sa.JSON(), nullable=False),
        sa.Column("entity_namespace", sa.String(length=160), nullable=False),
        sa.Column("temporal_semantics", sa.JSON(), nullable=False),
        sa.Column("license_name", sa.String(length=200), nullable=False),
        sa.Column("license_url", sa.String(length=1000), nullable=True),
        sa.Column("attribution", sa.String(length=1000), nullable=True),
        sa.Column("terms_reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("adapter_version", sa.String(length=80), nullable=False),
        sa.Column("requests_per_minute", sa.Integer(), nullable=False),
        sa.Column("cache_ttl_seconds", sa.Integer(), nullable=False),
        sa.Column("admin_disabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("admin_disabled_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("admin_disabled_reason", sa.String(length=1000), nullable=True),
        id_column(),
        *timestamp_columns(),
        sa.CheckConstraint("priority >= 0", name=op.f("ck_data_providers_priority_nonnegative")),
        sa.CheckConstraint(
            "environment_scope IN ('production', 'test')",
            name=op.f("ck_data_providers_valid_environment_scope"),
        ),
        sa.CheckConstraint(
            "admin_disabled_at IS NULL OR admin_disabled_reason IS NOT NULL",
            name=op.f("ck_data_providers_disabled_requires_reason"),
        ),
        sa.ForeignKeyConstraint(
            ["admin_disabled_by_user_id"],
            ["users.id"],
            name=op.f("fk_data_providers_admin_disabled_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_data_providers")),
        sa.UniqueConstraint("key", name="uq_data_providers_key"),
    )
    create_indexes("data_providers", ("admin_disabled_by_user_id",))

    op.create_table(
        "data_sources",
        sa.Column("provider_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(length=120), nullable=False),
        sa.Column("display_name", sa.String(length=200), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("resource_namespace", sa.String(length=300), nullable=False),
        sa.Column("coverage_definition", sa.JSON(), nullable=False),
        sa.Column("retention_policy", sa.JSON(), nullable=False),
        sa.Column("required_attribution", sa.String(length=1000), nullable=True),
        sa.Column("disabled_reason", sa.String(length=1000), nullable=True),
        id_column(),
        *timestamp_columns(),
        sa.ForeignKeyConstraint(
            ["provider_id"],
            ["data_providers.id"],
            name=op.f("fk_data_sources_provider_id_data_providers"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_data_sources")),
        sa.UniqueConstraint("provider_id", "key", name="uq_data_sources_provider_key"),
    )
    create_indexes("data_sources", ("provider_id",))

    op.create_table(
        "parser_versions",
        sa.Column("provider_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("version", sa.String(length=80), nullable=False),
        sa.Column("code_sha256", sa.String(length=64), nullable=False),
        sa.Column("schema_version", sa.String(length=80), nullable=False),
        created_at_column(),
        id_column(),
        sa.CheckConstraint(
            "length(code_sha256) = 64", name=op.f("ck_parser_versions_code_sha256_length")
        ),
        sa.ForeignKeyConstraint(
            ["provider_id"],
            ["data_providers.id"],
            name=op.f("fk_parser_versions_provider_id_data_providers"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_parser_versions")),
        sa.UniqueConstraint("provider_id", "name", "version", name="uq_parser_versions_identity"),
    )
    create_indexes("parser_versions", ("provider_id",))

    op.create_table(
        "raw_source_objects",
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("storage_uri", sa.String(length=2000), nullable=False),
        sa.Column("media_type", sa.String(length=255), nullable=True),
        sa.Column("byte_length", sa.Integer(), nullable=False),
        sa.Column("retention_class", sa.String(length=80), nullable=False),
        sa.Column("retained_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "archived_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        id_column(),
        sa.CheckConstraint("length(sha256) = 64", name=op.f("ck_raw_source_objects_sha256_length")),
        sa.CheckConstraint(
            "byte_length >= 0", name=op.f("ck_raw_source_objects_byte_length_nonnegative")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_raw_source_objects")),
        sa.UniqueConstraint("sha256", name="uq_raw_source_objects_sha256"),
    )
    create_indexes("raw_source_objects", ("sha256",))

    op.create_table(
        "source_fetches",
        sa.Column("provider_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("parser_version_id", sa.Uuid(), nullable=False),
        sa.Column("raw_object_id", sa.Uuid(), nullable=False),
        sa.Column("duplicate_of_fetch_id", sa.Uuid(), nullable=True),
        sa.Column("resource_key", sa.String(length=300), nullable=False),
        sa.Column("request_method", sa.String(length=12), nullable=False),
        sa.Column("request_url", sa.String(length=2000), nullable=False),
        sa.Column("request_headers", sa.JSON(), nullable=False),
        sa.Column("response_status", sa.Integer(), nullable=False),
        sa.Column("response_headers", sa.JSON(), nullable=False),
        sa.Column("response_sha256", sa.String(length=64), nullable=False),
        sa.Column("adapter_version", sa.String(length=80), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=40), nullable=False),
        sa.Column("error_code", sa.String(length=120), nullable=True),
        sa.Column("error_detail", sa.String(length=1000), nullable=True),
        sa.Column("observations_created", sa.Integer(), nullable=False),
        sa.Column("observations_deduplicated", sa.Integer(), nullable=False),
        created_at_column(),
        id_column(),
        sa.CheckConstraint("duration_ms >= 0", name=op.f("ck_source_fetches_duration_nonnegative")),
        sa.CheckConstraint(
            "attempt_count >= 1", name=op.f("ck_source_fetches_attempt_count_positive")
        ),
        sa.CheckConstraint(
            "length(response_sha256) = 64", name=op.f("ck_source_fetches_response_sha256_length")
        ),
        sa.ForeignKeyConstraint(
            ["provider_id"],
            ["data_providers.id"],
            name=op.f("fk_source_fetches_provider_id_data_providers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["data_sources.id"],
            name=op.f("fk_source_fetches_source_id_data_sources"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["parser_version_id"],
            ["parser_versions.id"],
            name=op.f("fk_source_fetches_parser_version_id_parser_versions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["raw_object_id"],
            ["raw_source_objects.id"],
            name=op.f("fk_source_fetches_raw_object_id_raw_source_objects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["duplicate_of_fetch_id"],
            ["source_fetches.id"],
            name=op.f("fk_source_fetches_duplicate_of_fetch_id_source_fetches"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source_fetches")),
    )
    create_indexes(
        "source_fetches",
        (
            "provider_id",
            "source_id",
            "parser_version_id",
            "raw_object_id",
            "duplicate_of_fetch_id",
            "resource_key",
            "fetched_at",
            "state",
        ),
    )

    op.create_table(
        "observations",
        sa.Column("provider_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("source_fetch_id", sa.Uuid(), nullable=False),
        sa.Column("raw_object_id", sa.Uuid(), nullable=False),
        sa.Column("parser_version_id", sa.Uuid(), nullable=False),
        sa.Column("supersedes_observation_id", sa.Uuid(), nullable=True),
        sa.Column("provider_entity_type", sa.String(length=80), nullable=False),
        sa.Column("provider_entity_id", sa.String(length=300), nullable=False),
        sa.Column("canonical_entity_type", sa.String(length=80), nullable=True),
        sa.Column("canonical_entity_id", sa.Uuid(), nullable=True),
        sa.Column("claim_key", sa.String(length=500), nullable=False),
        sa.Column("fact_type", sa.String(length=120), nullable=False),
        sa.Column("data_class", sa.String(length=40), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("payload_sha256", sa.String(length=64), nullable=False),
        sa.Column("observation_hash", sa.String(length=64), nullable=False),
        sa.Column("source_event_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "publication_time_quality",
            sa.String(length=24),
            nullable=False,
            server_default="unknown",
        ),
        sa.Column("first_observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recorded_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("fixture_label", sa.String(length=200), nullable=True),
        id_column(),
        sa.CheckConstraint(
            "length(payload_sha256) = 64", name=op.f("ck_observations_payload_sha256_length")
        ),
        sa.CheckConstraint(
            "length(observation_hash) = 64", name=op.f("ck_observations_observation_hash_length")
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1", name=op.f("ck_observations_confidence_range")
        ),
        sa.CheckConstraint(
            "valid_to IS NULL OR valid_to > valid_from", name=op.f("ck_observations_valid_interval")
        ),
        sa.CheckConstraint(
            "recorded_to IS NULL OR recorded_to > recorded_from",
            name=op.f("ck_observations_recorded_interval"),
        ),
        sa.CheckConstraint(
            "is_synthetic = false OR fixture_label LIKE 'TEST_FIXTURE:%'",
            name=op.f("ck_observations_synthetic_requires_fixture_label"),
        ),
        sa.ForeignKeyConstraint(
            ["provider_id"],
            ["data_providers.id"],
            name=op.f("fk_observations_provider_id_data_providers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["data_sources.id"],
            name=op.f("fk_observations_source_id_data_sources"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_fetch_id"],
            ["source_fetches.id"],
            name=op.f("fk_observations_source_fetch_id_source_fetches"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["raw_object_id"],
            ["raw_source_objects.id"],
            name=op.f("fk_observations_raw_object_id_raw_source_objects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["parser_version_id"],
            ["parser_versions.id"],
            name=op.f("fk_observations_parser_version_id_parser_versions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["supersedes_observation_id"],
            ["observations.id"],
            name=op.f("fk_observations_supersedes_observation_id_observations"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_observations")),
        sa.UniqueConstraint("observation_hash", name="uq_observations_observation_hash"),
    )
    create_indexes(
        "observations",
        (
            "provider_id",
            "source_id",
            "source_fetch_id",
            "raw_object_id",
            "parser_version_id",
            "supersedes_observation_id",
            "canonical_entity_id",
            "claim_key",
            "fact_type",
            "data_class",
            "observation_hash",
            "source_event_at",
            "published_at",
            "first_observed_at",
            "ingested_at",
            "valid_from",
            "valid_to",
            "recorded_from",
            "recorded_to",
        ),
    )

    op.create_table(
        "observation_field_sources",
        sa.Column("observation_id", sa.Uuid(), nullable=False),
        sa.Column("source_fetch_id", sa.Uuid(), nullable=False),
        sa.Column("raw_object_id", sa.Uuid(), nullable=False),
        sa.Column("json_pointer", sa.String(length=500), nullable=False),
        sa.Column("precedence", sa.Integer(), nullable=False),
        sa.Column("selected", sa.Boolean(), nullable=False, server_default=sa.true()),
        created_at_column(),
        id_column(),
        sa.CheckConstraint(
            "precedence >= 0", name=op.f("ck_observation_field_sources_precedence_nonnegative")
        ),
        sa.ForeignKeyConstraint(
            ["observation_id"],
            ["observations.id"],
            name=op.f("fk_observation_field_sources_observation_id_observations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_fetch_id"],
            ["source_fetches.id"],
            name=op.f("fk_observation_field_sources_source_fetch_id_source_fetches"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["raw_object_id"],
            ["raw_source_objects.id"],
            name=op.f("fk_observation_field_sources_raw_object_id_raw_source_objects"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_observation_field_sources")),
        sa.UniqueConstraint(
            "observation_id", "json_pointer", "source_fetch_id", name="uq_field_source_evidence"
        ),
    )
    create_indexes("observation_field_sources", ("observation_id", "source_fetch_id"))

    op.create_table(
        "entity_mappings",
        sa.Column("provider_id", sa.Uuid(), nullable=False),
        sa.Column("source_observation_id", sa.Uuid(), nullable=True),
        sa.Column("entity_type", sa.String(length=80), nullable=False),
        sa.Column("external_entity_id", sa.String(length=300), nullable=False),
        sa.Column("canonical_entity_type", sa.String(length=80), nullable=False),
        sa.Column("canonical_entity_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.String(length=1000), nullable=True),
        created_at_column(),
        id_column(),
        sa.CheckConstraint("version >= 1", name=op.f("ck_entity_mappings_version_positive")),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1", name=op.f("ck_entity_mappings_confidence_range")
        ),
        sa.CheckConstraint(
            "valid_to IS NULL OR valid_to > valid_from",
            name=op.f("ck_entity_mappings_valid_interval"),
        ),
        sa.ForeignKeyConstraint(
            ["provider_id"],
            ["data_providers.id"],
            name=op.f("fk_entity_mappings_provider_id_data_providers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_observation_id"],
            ["observations.id"],
            name=op.f("fk_entity_mappings_source_observation_id_observations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["decided_by_user_id"],
            ["users.id"],
            name=op.f("fk_entity_mappings_decided_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_entity_mappings")),
        sa.UniqueConstraint(
            "provider_id",
            "entity_type",
            "external_entity_id",
            "version",
            name="uq_entity_mappings_revision",
        ),
    )
    create_indexes(
        "entity_mappings",
        ("provider_id", "source_observation_id", "canonical_entity_id", "decided_by_user_id"),
    )

    op.create_table(
        "data_conflicts",
        sa.Column("provider_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column("entity_type", sa.String(length=80), nullable=False),
        sa.Column("external_entity_id", sa.String(length=300), nullable=False),
        sa.Column("fact_type", sa.String(length=120), nullable=True),
        sa.Column("competing_claims", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column(
            "detected_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        id_column(),
        sa.ForeignKeyConstraint(
            ["provider_id"],
            ["data_providers.id"],
            name=op.f("fk_data_conflicts_provider_id_data_providers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["data_sources.id"],
            name=op.f("fk_data_conflicts_source_id_data_sources"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_data_conflicts")),
    )
    create_indexes("data_conflicts", ("provider_id", "source_id", "status"))

    op.create_table(
        "resolution_decisions",
        sa.Column("conflict_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("policy", sa.String(length=120), nullable=False),
        sa.Column("policy_version", sa.String(length=80), nullable=False),
        sa.Column("selected_canonical_entity_type", sa.String(length=80), nullable=True),
        sa.Column("selected_canonical_entity_id", sa.Uuid(), nullable=True),
        sa.Column("selected_observation_ids", sa.JSON(), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.String(length=1000), nullable=False),
        sa.Column(
            "decided_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        id_column(),
        sa.CheckConstraint("version >= 1", name=op.f("ck_resolution_decisions_version_positive")),
        sa.ForeignKeyConstraint(
            ["conflict_id"],
            ["data_conflicts.id"],
            name=op.f("fk_resolution_decisions_conflict_id_data_conflicts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name=op.f("fk_resolution_decisions_actor_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_resolution_decisions")),
        sa.UniqueConstraint("conflict_id", "version", name="uq_resolution_decisions_version"),
    )
    create_indexes(
        "resolution_decisions", ("conflict_id", "selected_canonical_entity_id", "actor_user_id")
    )

    op.create_table(
        "manual_overrides",
        sa.Column("observation_id", sa.Uuid(), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.String(length=1000), nullable=False),
        sa.Column("documentary_reference", sa.String(length=2000), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        created_at_column(),
        id_column(),
        sa.ForeignKeyConstraint(
            ["observation_id"],
            ["observations.id"],
            name=op.f("fk_manual_overrides_observation_id_observations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name=op.f("fk_manual_overrides_actor_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_manual_overrides")),
        sa.UniqueConstraint("observation_id", name="uq_manual_overrides_observation_id"),
    )
    create_indexes("manual_overrides", ("observation_id", "actor_user_id"))

    op.create_table(
        "source_health_checks",
        sa.Column("provider_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("message", sa.String(length=1000), nullable=True),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False),
        id_column(),
        sa.CheckConstraint(
            "latency_ms >= 0", name=op.f("ck_source_health_checks_latency_nonnegative")
        ),
        sa.CheckConstraint(
            "consecutive_failures >= 0", name=op.f("ck_source_health_checks_failures_nonnegative")
        ),
        sa.ForeignKeyConstraint(
            ["provider_id"],
            ["data_providers.id"],
            name=op.f("fk_source_health_checks_provider_id_data_providers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["data_sources.id"],
            name=op.f("fk_source_health_checks_source_id_data_sources"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source_health_checks")),
    )
    create_indexes("source_health_checks", ("provider_id", "source_id", "status", "checked_at"))

    op.create_table(
        "provider_coverage",
        sa.Column("provider_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("scope_type", sa.String(length=80), nullable=False),
        sa.Column("scope_key", sa.String(length=300), nullable=False),
        sa.Column("fact_type", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("completeness", sa.Float(), nullable=False),
        sa.Column("covered_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("covered_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_successful_fetch_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("freshness_seconds", sa.Integer(), nullable=True),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("assessed_at", sa.DateTime(timezone=True), nullable=False),
        id_column(),
        sa.CheckConstraint(
            "completeness >= 0 AND completeness <= 1",
            name=op.f("ck_provider_coverage_completeness_range"),
        ),
        sa.CheckConstraint(
            "covered_to IS NULL OR covered_to > covered_from",
            name=op.f("ck_provider_coverage_coverage_interval"),
        ),
        sa.ForeignKeyConstraint(
            ["provider_id"],
            ["data_providers.id"],
            name=op.f("fk_provider_coverage_provider_id_data_providers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["data_sources.id"],
            name=op.f("fk_provider_coverage_source_id_data_sources"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_provider_coverage")),
    )
    create_indexes(
        "provider_coverage",
        (
            "provider_id",
            "source_id",
            "scope_type",
            "scope_key",
            "fact_type",
            "status",
            "assessed_at",
        ),
    )

    op.create_table(
        "data_snapshots",
        sa.Column("purpose", sa.String(length=160), nullable=False),
        sa.Column("cutoff_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("knowledge_mode", sa.String(length=24), nullable=False),
        sa.Column("target_match_id", sa.Uuid(), nullable=True),
        sa.Column("feature_definition_versions", sa.JSON(), nullable=False),
        sa.Column("code_version", sa.String(length=160), nullable=False),
        sa.Column("configuration_hash", sa.String(length=64), nullable=False),
        sa.Column("completeness_report", sa.JSON(), nullable=False),
        sa.Column("manifest", sa.JSON(), nullable=False),
        sa.Column("manifest_sha256", sa.String(length=64), nullable=False),
        created_at_column(),
        id_column(),
        sa.CheckConstraint(
            "length(manifest_sha256) = 64", name=op.f("ck_data_snapshots_manifest_sha256_length")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_data_snapshots")),
        sa.UniqueConstraint("manifest_sha256", name="uq_data_snapshots_manifest_sha256"),
    )
    create_indexes(
        "data_snapshots",
        ("purpose", "cutoff_at", "knowledge_mode", "target_match_id", "manifest_sha256"),
    )

    op.create_table(
        "data_snapshot_items",
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("observation_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("observation_hash", sa.String(length=64), nullable=False),
        sa.Column("raw_sha256", sa.String(length=64), nullable=False),
        sa.Column("resolution_versions", sa.JSON(), nullable=False),
        id_column(),
        sa.CheckConstraint("ordinal >= 0", name=op.f("ck_data_snapshot_items_ordinal_nonnegative")),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            ["data_snapshots.id"],
            name=op.f("fk_data_snapshot_items_snapshot_id_data_snapshots"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["observation_id"],
            ["observations.id"],
            name=op.f("fk_data_snapshot_items_observation_id_observations"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_data_snapshot_items")),
        sa.UniqueConstraint("snapshot_id", "ordinal", name="uq_snapshot_items_ordinal"),
        sa.UniqueConstraint("snapshot_id", "observation_id", name="uq_snapshot_items_observation"),
    )
    create_indexes("data_snapshot_items", ("snapshot_id", "observation_id"))

    op.create_table(
        "leakage_validations",
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("rules_version", sa.String(length=80), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("failures", sa.JSON(), nullable=False),
        sa.Column("input_evidence", sa.JSON(), nullable=False),
        sa.Column("validation_sha256", sa.String(length=64), nullable=False),
        sa.Column("pass_sha256", sa.String(length=64), nullable=True),
        sa.Column(
            "validated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        id_column(),
        sa.CheckConstraint(
            "length(validation_sha256) = 64",
            name=op.f("ck_leakage_validations_validation_sha256_length"),
        ),
        sa.CheckConstraint(
            "pass_sha256 IS NULL OR length(pass_sha256) = 64",
            name=op.f("ck_leakage_validations_pass_sha256_length"),
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            ["data_snapshots.id"],
            name=op.f("fk_leakage_validations_snapshot_id_data_snapshots"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_leakage_validations")),
    )
    create_indexes(
        "leakage_validations", ("snapshot_id", "passed", "validation_sha256", "pass_sha256")
    )


def downgrade() -> None:
    tables_and_indexes: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("leakage_validations", ("snapshot_id", "passed", "validation_sha256", "pass_sha256")),
        ("data_snapshot_items", ("snapshot_id", "observation_id")),
        (
            "data_snapshots",
            ("purpose", "cutoff_at", "knowledge_mode", "target_match_id", "manifest_sha256"),
        ),
        (
            "provider_coverage",
            (
                "provider_id",
                "source_id",
                "scope_type",
                "scope_key",
                "fact_type",
                "status",
                "assessed_at",
            ),
        ),
        ("source_health_checks", ("provider_id", "source_id", "status", "checked_at")),
        ("manual_overrides", ("observation_id", "actor_user_id")),
        ("resolution_decisions", ("conflict_id", "selected_canonical_entity_id", "actor_user_id")),
        ("data_conflicts", ("provider_id", "source_id", "status")),
        (
            "entity_mappings",
            ("provider_id", "source_observation_id", "canonical_entity_id", "decided_by_user_id"),
        ),
        ("observation_field_sources", ("observation_id", "source_fetch_id")),
        (
            "observations",
            (
                "provider_id",
                "source_id",
                "source_fetch_id",
                "raw_object_id",
                "parser_version_id",
                "supersedes_observation_id",
                "canonical_entity_id",
                "claim_key",
                "fact_type",
                "data_class",
                "observation_hash",
                "source_event_at",
                "published_at",
                "first_observed_at",
                "ingested_at",
                "valid_from",
                "valid_to",
                "recorded_from",
                "recorded_to",
            ),
        ),
        (
            "source_fetches",
            (
                "provider_id",
                "source_id",
                "parser_version_id",
                "raw_object_id",
                "duplicate_of_fetch_id",
                "resource_key",
                "fetched_at",
                "state",
            ),
        ),
        ("raw_source_objects", ("sha256",)),
        ("parser_versions", ("provider_id",)),
        ("data_sources", ("provider_id",)),
        ("data_providers", ("admin_disabled_by_user_id",)),
    )
    for table, columns in tables_and_indexes:
        for column in columns:
            op.drop_index(op.f(f"ix_{table}_{column}"), table_name=table)
        op.drop_table(table)
