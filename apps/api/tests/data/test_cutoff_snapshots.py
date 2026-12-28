from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.service import IngestionService
from app.schemas.provenance import FetchPlan, KnowledgeMode, SnapshotCreate
from app.services.snapshots import LeakageValidator, SnapshotService
from tests.data.helpers import (
    MemoryArchive,
    TestFixtureAdapter,
    register_test_provider,
    synthetic_observation,
)

CONFIGURATION_HASH = "b" * 64


async def _ingest_one(
    session: AsyncSession,
    service: IngestionService,
    *,
    source_id: uuid.UUID,
    parser_id: uuid.UUID,
    resource: str,
    observed_at: datetime,
    observation: object,
) -> None:
    adapter = TestFixtureAdapter(
        body=f'{{"TEST_FIXTURE":"{resource}"}}'.encode(),
        fetched_at=observed_at,
        observations=(observation,),  # type: ignore[arg-type]
    )
    await service.ingest(
        adapter,
        source_id=source_id,
        parser_version_id=parser_id,
        plan=FetchPlan(resource_key=resource, path=f"/{resource}"),
    )


async def test_cutoff_modes_exclude_poisoned_future_data_and_manifest_is_deduplicated(
    data_session: AsyncSession,
) -> None:
    _provider, source, parser = await register_test_provider(data_session)
    archive = MemoryArchive()
    ingestion = IngestionService(data_session, archive, allow_test_fixtures=True)
    cutoff = datetime(2026, 1, 2, 12, tzinfo=UTC)
    effective = datetime(2026, 1, 2, 18, tzinfo=UTC)
    valid_from = datetime(2025, 12, 1, tzinfo=UTC)

    await _ingest_one(
        data_session,
        ingestion,
        source_id=source.id,
        parser_id=parser.id,
        resource="TEST_FIXTURE:known",
        observed_at=datetime(2026, 1, 1, tzinfo=UTC),
        observation=synthetic_observation(
            entity="KNOWN",
            fact_type="team.ranking",
            published_at=datetime(2026, 1, 1, tzinfo=UTC),
            valid_from=valid_from,
            payload={"rank": 10, "marker": "TEST_FIXTURE"},
        ),
    )
    await _ingest_one(
        data_session,
        ingestion,
        source_id=source.id,
        parser_id=parser.id,
        resource="TEST_FIXTURE:future-poison",
        observed_at=datetime(2026, 1, 3, tzinfo=UTC),
        observation=synthetic_observation(
            entity="FUTURE",
            fact_type="team.ranking",
            published_at=datetime(2026, 1, 3, tzinfo=UTC),
            valid_from=valid_from,
            payload={"rank": 1, "marker": "TEST_FIXTURE:FUTURE_POISON"},
        ),
    )
    await _ingest_one(
        data_session,
        ingestion,
        source_id=source.id,
        parser_id=parser.id,
        resource="TEST_FIXTURE:reconstructed",
        observed_at=datetime(2026, 1, 5, tzinfo=UTC),
        observation=synthetic_observation(
            entity="RECONSTRUCTED",
            fact_type="team.ranking",
            published_at=datetime(2026, 1, 1, 6, tzinfo=UTC),
            valid_from=valid_from,
            payload={"rank": 20, "marker": "TEST_FIXTURE:RECONSTRUCTED"},
            publication_quality="verified",
        ),
    )

    snapshots = SnapshotService(data_session, allow_test_fixtures=True)
    as_known_request = SnapshotCreate(
        purpose="TEST_FIXTURE:pre-match",
        cutoff_at=cutoff,
        effective_at=effective,
        knowledge_mode=KnowledgeMode.AS_KNOWN,
        required_fact_types=("team.ranking",),
        fact_types=("team.ranking",),
        code_version="TEST_FIXTURE-code",
        configuration_hash=CONFIGURATION_HASH,
    )
    as_known = await snapshots.create(as_known_request)
    same_snapshot = await snapshots.create(as_known_request)
    reconstructed = await snapshots.create(
        as_known_request.model_copy(update={"knowledge_mode": KnowledgeMode.RECONSTRUCTED})
    )

    assert same_snapshot.id == as_known.id
    assert len(as_known.manifest["observations"]) == 1
    assert len(reconstructed.manifest["observations"]) == 2
    serialized_manifest = str(as_known.manifest)
    assert "FUTURE_POISON" not in serialized_manifest
    assert as_known.manifest_sha256 != reconstructed.manifest_sha256

    report = await LeakageValidator(data_session).validate(as_known.id)
    assert report.passed is True
    assert report.pass_hash is not None
    assert report.evidence["max_first_observed_at"] <= cutoff.isoformat()


async def test_leakage_validator_rejects_target_match_outcome_even_if_temporally_eligible(
    data_session: AsyncSession,
) -> None:
    _provider, source, parser = await register_test_provider(data_session)
    target_match_id = uuid.uuid4()
    before_cutoff = datetime(2026, 1, 1, tzinfo=UTC)
    ingestion = IngestionService(data_session, MemoryArchive(), allow_test_fixtures=True)
    await _ingest_one(
        data_session,
        ingestion,
        source_id=source.id,
        parser_id=parser.id,
        resource="TEST_FIXTURE:poisoned-target-result",
        observed_at=before_cutoff,
        observation=synthetic_observation(
            entity="TARGET",
            fact_type="match.official_result",
            published_at=before_cutoff,
            valid_from=before_cutoff,
            payload={"score_home": 9, "score_away": 0, "marker": "TEST_FIXTURE:POISON"},
            data_class="outcome",
            canonical_entity_id=target_match_id,
            canonical_entity_type="match",
        ),
    )
    snapshot = await SnapshotService(data_session, allow_test_fixtures=True).create(
        SnapshotCreate(
            purpose="TEST_FIXTURE:pre-match",
            cutoff_at=datetime(2026, 1, 2, tzinfo=UTC),
            knowledge_mode=KnowledgeMode.AS_KNOWN,
            target_match_id=target_match_id,
            fact_types=("match.official_result",),
            code_version="TEST_FIXTURE-code",
            configuration_hash=CONFIGURATION_HASH,
        )
    )
    report = await LeakageValidator(data_session).validate(snapshot.id)
    assert report.passed is False
    assert report.pass_hash is None
    assert {failure.rule for failure in report.failures} == {"target.outcome_isolation"}
