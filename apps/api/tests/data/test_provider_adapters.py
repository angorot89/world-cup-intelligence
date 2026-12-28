from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx

from app.providers.fifa import OfficialFifaCalendarProvider
from app.providers.github_history import GitHubHistoricalSnapshotResolver
from app.providers.historical_results import HistoricalResultsCsvParser
from app.schemas.provenance import ObservationDataClass, PublicationTimeQuality


async def test_fifa_adapter_is_json_only_typed_and_retries_with_descriptive_user_agent() -> None:
    # TEST_FIXTURE: structurally representative, deliberately fictional FIFA response.
    fixture = {
        "Results": [
            {
                "IdMatch": "TEST-MATCH-1",
                "IdCompetition": "TEST-COMP",
                "IdSeason": "TEST-SEASON",
                "Date": "2026-01-02T18:00:00Z",
                "LocalDate": "2026-01-02T12:00:00Z",
                "Home": {"IdTeam": "TEST-A", "TeamName": []},
                "Away": {"IdTeam": "TEST-B", "TeamName": []},
                "HomeTeamScore": 2,
                "AwayTeamScore": 1,
                "MatchStatus": 0,
                "MatchNumber": 1,
                "ResultType": 1,
                "OfficialityStatus": 1,
            }
        ]
    }
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.headers["user-agent"] == (
            "TEST_FIXTURE WorldCup/1.0 contact=test@example.invalid"
        )
        if calls == 1:
            return httpx.Response(503, headers={"content-type": "application/json"}, json={})
        return httpx.Response(
            200,
            headers={"content-type": "application/json", "etag": "TEST_FIXTURE"},
            content=json.dumps(fixture).encode(),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = OfficialFifaCalendarProvider(
            competition_id="TEST-COMP",
            season_id="TEST-SEASON",
            user_agent="TEST_FIXTURE WorldCup/1.0 contact=test@example.invalid",
            client=client,
            max_attempts=2,
            max_backoff_seconds=0,
        )
        envelope = await adapter.fetch(adapter.calendar_plan())
        observations = await adapter.normalize(envelope, parser_version="TEST_FIXTURE-v1")

    assert calls == 2
    assert envelope.attempt_count == 2
    assert len(observations) == 2
    fixture_fact, result_fact = observations
    assert fixture_fact.data_class == ObservationDataClass.PRE_MATCH
    assert "score_home" not in fixture_fact.payload
    assert fixture_fact.published_at is None
    assert result_fact.data_class == ObservationDataClass.OUTCOME
    assert result_fact.payload["score_home"] == 2
    assert result_fact.published_at is None


def test_historical_csv_parser_rejects_na_scores_and_marks_publication_unknown() -> None:
    # TEST_FIXTURE: parser rows, not production football facts.
    rows = [
        {
            "date": "2000-01-02",
            "home_team": "Fixtureland",
            "away_team": "Example Republic",
            "home_score": "3",
            "away_score": "1",
            "tournament": "TEST_FIXTURE Cup",
            "city": "Example City",
            "country": "Fixtureland",
            "neutral": "FALSE",
        },
        {
            "date": "2000-01-03",
            "home_team": "Fixtureland",
            "away_team": "Example Republic",
            "home_score": "NA",
            "away_score": "NA",
            "tournament": "TEST_FIXTURE Cup",
            "city": "Example City",
            "country": "Fixtureland",
            "neutral": "TRUE",
        },
    ]
    observations = HistoricalResultsCsvParser().parse(
        rows,
        fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
        parser_version="TEST_FIXTURE-v1",
    )
    assert len(observations) == 1
    assert observations[0].published_at is None
    assert observations[0].payload["reconstruction_eligible"] is False
    assert observations[0].payload["home_score"] == 3


def test_commit_pinned_history_has_verified_pre_cutoff_snapshot_time() -> None:
    row = {
        "date": "1999-12-31",
        "home_team": "Fixtureland",
        "away_team": "Example Republic",
        "home_score": "1",
        "away_score": "0",
        "tournament": "TEST_FIXTURE Cup",
        "city": "Example City",
        "country": "Fixtureland",
        "neutral": "TRUE",
    }
    published_at = datetime(2000, 1, 2, 12, tzinfo=UTC)
    parser = HistoricalResultsCsvParser(
        snapshot_commit_sha="a" * 40,
        snapshot_published_at=published_at,
        snapshot_evidence_url="https://github.com/example/test/commit/" + "a" * 40,
    )

    observation = parser.parse(
        [row],
        fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
        parser_version="TEST_FIXTURE-v1",
    )[0]

    assert observation.published_at == published_at
    assert observation.publication_time_quality is PublicationTimeQuality.VERIFIED
    assert observation.payload["reconstruction_eligible"] is True
    assert observation.payload["snapshot_commit_sha"] == "a" * 40


async def test_github_resolver_pins_last_commit_before_cutoff() -> None:
    commit_sha = "b" * 40

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["until"] == "2022-12-18T15:00:00Z"
        assert request.url.params["path"] == "results.csv"
        return httpx.Response(
            200,
            json=[
                {
                    "sha": commit_sha,
                    "commit": {"committer": {"date": "2022-12-16T04:48:57Z"}},
                    "html_url": f"https://github.com/example/test/commit/{commit_sha}",
                }
            ],
        )

    async with httpx.AsyncClient(
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
    ) as client:
        resolver = GitHubHistoricalSnapshotResolver(
            repository="example/test",
            user_agent="TEST_FIXTURE WorldCup/1.0 contact=test@example.invalid",
            client=client,
        )
        snapshot = await resolver.resolve_before(datetime(2022, 12, 18, 15, tzinfo=UTC))
        provider = resolver.provider_for(snapshot)

    assert snapshot.commit_sha == commit_sha
    assert snapshot.committed_at == datetime(2022, 12, 16, 4, 48, 57, tzinfo=UTC)
    assert snapshot.raw_csv_path == f"/example/test/{commit_sha}/results.csv"
    assert len(snapshot.resolver_response_sha256) == 64
    assert provider.results_plan().path == snapshot.raw_csv_path
