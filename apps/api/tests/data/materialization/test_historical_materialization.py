from __future__ import annotations

from datetime import UTC, datetime

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.bootstrap import (
    BootstrapMaterializationService,
    HistoricalDatasetMetadata,
    ProviderRegistration,
)
from app.models.competition import Team
from app.models.intelligence import HistoricalMatchResult
from app.models.provenance import DataSource, EntityMapping, Observation, RawSourceObject
from app.providers.historical_results import HistoricalResultsProvider
from tests.data.helpers import MemoryArchive

_CSV = b"""date,home_team,away_team,home_score,away_score,tournament,city,country,neutral
2000-01-02,TEST_FIXTURE Alpha,TEST_FIXTURE Beta,2,1,TEST_FIXTURE Cup,Fixture City,Fixtureland,FALSE
2000-01-03,TEST_FIXTURE Alpha,TEST_FIXTURE Beta,NA,NA,TEST_FIXTURE Cup,Fixture City,Fixtureland,TRUE
"""
_SHA_A = "a" * 40
_SHA_B = "b" * 40
_COMMITTED_A = datetime(2001, 1, 1, 12, tzinfo=UTC)
_COMMITTED_B = datetime(2002, 1, 1, 12, tzinfo=UTC)


def _registration() -> ProviderRegistration:
    return ProviderRegistration(
        source_key="TEST_FIXTURE_PINNED_HISTORY",
        source_display_name="TEST_FIXTURE: pinned historical results",
        resource_namespace="TEST_FIXTURE:martj42-pinned",
        parser_name="TEST_FIXTURE:historical-results-csv",
        schema_version="TEST_FIXTURE:results-v1",
        terms_reviewed_at=datetime(2026, 1, 1, tzinfo=UTC),
        coverage_definition={"dataset": "TEST_FIXTURE"},
    )


def _snapshot(commit_sha: str, committed_at: datetime) -> HistoricalDatasetMetadata:
    return HistoricalDatasetMetadata(
        commit_sha=commit_sha,
        committed_at=committed_at,
        evidence_url=f"https://example.invalid/TEST_FIXTURE/commit/{commit_sha}",
    )


def _provider(
    commit_sha: str,
    committed_at: datetime,
    client: httpx.AsyncClient,
) -> HistoricalResultsProvider:
    evidence_url = f"https://example.invalid/TEST_FIXTURE/commit/{commit_sha}"
    return HistoricalResultsProvider(
        user_agent="TEST_FIXTURE WorldCup/1.0 contact=test@example.invalid",
        path=f"/TEST_FIXTURE/international_results/{commit_sha}/results.csv",
        client=client,
        max_attempts=1,
        snapshot_commit_sha=commit_sha,
        snapshot_published_at=committed_at,
        snapshot_evidence_url=evidence_url,
    )


def _client() -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/results.csv")
        return httpx.Response(
            200,
            headers={"content-type": "text/csv", "etag": "TEST_FIXTURE"},
            content=_CSV,
        )

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_commit_pinned_revisions_materialize_per_observation_with_stable_team_mappings(
    data_session: AsyncSession,
) -> None:
    archive = MemoryArchive()
    service = BootstrapMaterializationService(data_session, archive)

    async with _client() as client:
        provider_a = _provider(_SHA_A, _COMMITTED_A, client)
        first = await service.sync_historical_results(
            provider_a,
            _registration(),
            snapshot=_snapshot(_SHA_A, _COMMITTED_A),
        )
        duplicate = await service.sync_historical_results(
            provider_a,
            _registration(),
            snapshot=_snapshot(_SHA_A, _COMMITTED_A),
        )

    async with _client() as client:
        provider_b = _provider(_SHA_B, _COMMITTED_B, client)
        second_revision = await service.sync_historical_results(
            provider_b,
            _registration(),
            snapshot=_snapshot(_SHA_B, _COMMITTED_B),
        )

    assert first.ingestion.observations_created == 1
    assert first.counts.historical_results_created == 1
    assert first.counts.observations_skipped == 0
    assert duplicate.ingestion.state == "duplicate"
    assert duplicate.counts.historical_results_created == 0
    assert duplicate.counts.historical_results_existing == 1
    assert second_revision.ingestion.state == "completed"
    assert second_revision.counts.historical_results_created == 1

    results = list(
        (
            await data_session.scalars(
                select(HistoricalMatchResult).order_by(
                    HistoricalMatchResult.result_available_at.asc()
                )
            )
        ).all()
    )
    assert len(results) == 2
    assert results[0].external_key == results[1].external_key
    assert results[0].observation_id != results[1].observation_id
    assert results[0].result_available_at.replace(tzinfo=UTC) == _COMMITTED_A
    assert results[1].result_available_at.replace(tzinfo=UTC) == _COMMITTED_B
    assert results[0].played_at.replace(tzinfo=UTC) == datetime(2000, 1, 2, tzinfo=UTC)
    assert (results[0].score_a, results[0].score_b) == (2, 1)
    assert results[0].team_a_name == "TEST_FIXTURE Alpha"
    assert results[0].team_b_name == "TEST_FIXTURE Beta"
    assert results[0].team_a_id == results[1].team_a_id
    assert results[0].team_b_id == results[1].team_b_id

    assert await data_session.scalar(select(func.count()).select_from(Observation)) == 2
    assert await data_session.scalar(select(func.count()).select_from(HistoricalMatchResult)) == 2
    assert await data_session.scalar(select(func.count()).select_from(Team)) == 2
    assert await data_session.scalar(select(func.count()).select_from(RawSourceObject)) == 1
    historical_team_mappings = await data_session.scalar(
        select(func.count())
        .select_from(EntityMapping)
        .where(EntityMapping.entity_type == "historical_team")
    )
    historical_match_mappings = await data_session.scalar(
        select(func.count())
        .select_from(EntityMapping)
        .where(EntityMapping.entity_type == "historical_match")
    )
    assert historical_team_mappings == 2
    assert historical_match_mappings == 1

    source = await data_session.scalar(select(DataSource))
    assert source is not None
    assert source.coverage_definition["snapshot_commit_sha"] == _SHA_B
    assert source.retention_policy["snapshot_commit_sha"] == _SHA_B


async def test_day_precision_never_becomes_available_during_match_day(
    data_session: AsyncSession,
) -> None:
    commit_time = datetime(1999, 12, 31, 12, tzinfo=UTC)
    commit_sha = "c" * 40
    archive = MemoryArchive()
    async with _client() as client:
        provider = _provider(commit_sha, commit_time, client)
        await BootstrapMaterializationService(data_session, archive).sync_historical_results(
            provider,
            _registration(),
            snapshot=_snapshot(commit_sha, commit_time),
        )

    result = await data_session.scalar(select(HistoricalMatchResult))
    assert result is not None
    assert result.result_available_at.replace(tzinfo=UTC) == datetime(2000, 1, 3, tzinfo=UTC)
