from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.service import IngestionService
from app.models.provenance import Observation, ObservationFieldSource, RawSourceObject, SourceFetch
from app.schemas.provenance import FetchPlan
from tests.data.helpers import (
    MemoryArchive,
    TestFixtureAdapter,
    register_test_provider,
    synthetic_observation,
)


async def test_exact_raw_content_is_archived_once_and_duplicate_parsing_is_suppressed(
    data_session: AsyncSession,
) -> None:
    _provider, source, parser = await register_test_provider(data_session)
    observed_at = datetime(2026, 1, 1, tzinfo=UTC)
    adapter = TestFixtureAdapter(
        body=b'{"TEST_FIXTURE":"immutable"}',
        fetched_at=observed_at,
        observations=(
            synthetic_observation(
                entity="TEAM-A",
                fact_type="team.ranking",
                published_at=observed_at,
                valid_from=observed_at,
                payload={"rank": 7, "marker": "TEST_FIXTURE"},
            ),
        ),
    )
    archive = MemoryArchive()
    service = IngestionService(data_session, archive, allow_test_fixtures=True)
    plan = FetchPlan(resource_key="TEST_FIXTURE:ranking", path="/TEST_FIXTURE")

    first = await service.ingest(
        adapter, source_id=source.id, parser_version_id=parser.id, plan=plan
    )
    second = await service.ingest(
        adapter, source_id=source.id, parser_version_id=parser.id, plan=plan
    )

    assert first.state == "completed"
    assert first.observations_created == 1
    assert second.state == "duplicate"
    assert second.duplicate_content is True
    assert adapter.normalize_calls == 1
    assert len(archive.objects) == 1
    assert await data_session.scalar(select(func.count()).select_from(RawSourceObject)) == 1
    assert await data_session.scalar(select(func.count()).select_from(SourceFetch)) == 2
    assert await data_session.scalar(select(func.count()).select_from(Observation)) == 1
    assert await data_session.scalar(select(func.count()).select_from(ObservationFieldSource)) == 2

    observation = await data_session.scalar(select(Observation))
    assert observation is not None
    assert observation.raw_object_id == first.raw_object_id
    assert observation.observation_hash and observation.payload_sha256
    assert observation.fixture_label == "TEST_FIXTURE:TEAM-A"

