from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.bootstrap import BootstrapMaterializationService, ProviderRegistration
from app.models.competition import (
    GroupMembership,
    Match,
    MatchParticipant,
    OfficialResult,
    Stage,
    Team,
    Tournament,
    TournamentGroup,
    Venue,
)
from app.models.intelligence import KnockoutSlot
from app.models.provenance import (
    DataConflict,
    DataProvider,
    DataSource,
    EntityMapping,
    Observation,
    ParserVersion,
)
from app.providers.fifa import OfficialFifaCalendarProvider
from app.services.product_queries import ProductQueryService
from tests.data.helpers import MemoryArchive

_TERMS_REVIEWED_AT = datetime(2026, 1, 1, tzinfo=UTC)


def _registration(source_key: str) -> ProviderRegistration:
    return ProviderRegistration(
        source_key=source_key,
        source_display_name=f"TEST_FIXTURE: {source_key}",
        resource_namespace=f"TEST_FIXTURE:{source_key}",
        parser_name="TEST_FIXTURE:fifa-calendar",
        schema_version="TEST_FIXTURE:fifa-v3",
        terms_reviewed_at=_TERMS_REVIEWED_AT,
        coverage_definition={"fixture": "TEST_FIXTURE"},
    )


def _calendar_item(
    index: int,
    *,
    home_score: int | None = None,
    result_type: int = 1,
) -> dict[str, object]:
    kickoff = datetime(2026, 1, 2, 18, tzinfo=UTC) + timedelta(hours=index)
    home_index = index % 48
    away_index = (index + 1) % 48
    item: dict[str, object] = {
        "IdMatch": f"TEST_FIXTURE_MATCH_{index:03d}",
        "IdCompetition": "TEST_FIXTURE_COMPETITION",
        "IdSeason": "TEST_FIXTURE_SEASON",
        "CompetitionName": [{"Locale": "en-GB", "Description": "TEST_FIXTURE World Cup"}],
        "SeasonName": [{"Locale": "en-GB", "Description": "TEST_FIXTURE World Cup 2026"}],
        "IdStage": f"TEST_FIXTURE_STAGE_{index // 52}",
        "IdGroup": f"TEST_FIXTURE_GROUP_{index % 12}",
        "Date": kickoff.isoformat().replace("+00:00", "Z"),
        "LocalDate": kickoff.isoformat().replace("+00:00", "Z"),
        "Home": {
            "IdTeam": f"TEST_FIXTURE_TEAM_{home_index:02d}",
            "IdCountry": "TST",
            "Abbreviation": f"T{home_index:02d}",
            "ShortClubName": f"Fixture {home_index:02d}",
            "TeamName": [{"Locale": "en-GB", "Description": f"TEST_FIXTURE Team {home_index:02d}"}],
        },
        "Away": {
            "IdTeam": f"TEST_FIXTURE_TEAM_{away_index:02d}",
            "IdCountry": "TST",
            "Abbreviation": f"T{away_index:02d}",
            "ShortClubName": f"Fixture {away_index:02d}",
            "TeamName": [{"Locale": "en-GB", "Description": f"TEST_FIXTURE Team {away_index:02d}"}],
        },
        "Stadium": {
            "IdStadium": f"TEST_FIXTURE_VENUE_{index % 8}",
            "IdCity": f"TEST_FIXTURE_CITY_{index % 8}",
            "IdCountry": "TST",
            "Name": [{"Locale": "en-GB", "Description": f"TEST_FIXTURE Venue {index % 8}"}],
            "CityName": [{"Locale": "en-GB", "Description": f"TEST_FIXTURE City {index % 8}"}],
        },
        "StageName": [{"Locale": "en-GB", "Description": f"TEST_FIXTURE Stage {index // 52}"}],
        "GroupName": [{"Locale": "en-GB", "Description": f"TEST_FIXTURE Group {index % 12}"}],
        "MatchStatus": 1,
        "MatchNumber": index + 1,
    }
    if home_score is not None:
        item.update(
            {
                "MatchStatus": 0,
                "HomeTeamScore": home_score,
                "AwayTeamScore": 1,
                "HomeTeamPenaltyScore": None,
                "AwayTeamPenaltyScore": None,
                "Winner": "TEST_FIXTURE_TEAM_00",
                "ResultType": result_type,
                "OfficialityStatus": 1,
            }
        )
    return item


def _client_for(payload: Mapping[str, object]) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v3/calendar/matches"
        return httpx.Response(
            200,
            headers={"content-type": "application/json", "etag": "TEST_FIXTURE"},
            content=json.dumps(payload).encode(),
        )

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_imports_all_104_fixtures_and_repeated_sync_is_domain_idempotent(
    data_session: AsyncSession,
) -> None:
    payload = {"Results": [_calendar_item(index) for index in range(104)]}
    archive = MemoryArchive()
    async with _client_for(payload) as client:
        adapter = OfficialFifaCalendarProvider(
            competition_id="TEST_FIXTURE_COMPETITION",
            season_id="TEST_FIXTURE_SEASON",
            user_agent="TEST_FIXTURE WorldCup/1.0 contact=test@example.invalid",
            client=client,
            max_attempts=1,
        )
        service = BootstrapMaterializationService(data_session, archive)
        first = await service.sync_official_fifa(
            adapter,
            _registration("TEST_FIXTURE_104"),
        )
        second = await service.sync_official_fifa(
            adapter,
            _registration("TEST_FIXTURE_104"),
        )

    fixture_coverage = first.coverage_for("match.fixture")
    assert fixture_coverage is not None
    assert fixture_coverage.observed == 104
    assert fixture_coverage.expected == 104
    assert fixture_coverage.completeness == 1.0
    assert fixture_coverage.status == "covered"
    assert first.counts.fixtures_created == 104
    assert first.counts.teams_created == 48
    assert first.counts.venues_created == 8
    assert first.counts.stages_created == 2
    assert first.counts.groups_created == 24
    assert first.counts.group_memberships_created > 0
    assert first.counts.participants_created == 208
    assert second.ingestion.state == "duplicate"
    assert second.counts.fixtures_created == 0
    assert second.counts.fixtures_updated == 0
    assert second.counts.teams_created == 0
    assert second.counts.participants_created == 0
    assert second.counts.mappings_created == 0

    assert await data_session.scalar(select(func.count()).select_from(Match)) == 104
    assert await data_session.scalar(select(func.count()).select_from(MatchParticipant)) == 208
    assert await data_session.scalar(select(func.count()).select_from(Team)) == 48
    assert await data_session.scalar(select(func.count()).select_from(Venue)) == 8
    assert await data_session.scalar(select(func.count()).select_from(Stage)) == 2
    assert await data_session.scalar(select(func.count()).select_from(TournamentGroup)) == 24
    assert (
        int(await data_session.scalar(select(func.count()).select_from(GroupMembership)) or 0) > 0
    )
    assert await data_session.scalar(select(func.count()).select_from(Tournament)) == 1
    tournament = await data_session.scalar(select(Tournament))
    assert tournament is not None
    assert tournament.name == "TEST_FIXTURE World Cup"
    assert tournament.edition == "TEST_FIXTURE World Cup 2026"
    assert await data_session.scalar(select(func.count()).select_from(DataProvider)) == 1
    assert await data_session.scalar(select(func.count()).select_from(DataSource)) == 1
    assert await data_session.scalar(select(func.count()).select_from(ParserVersion)) == 1
    assert await data_session.scalar(select(func.count()).select_from(Observation)) == 104
    mapping_count = await data_session.scalar(select(func.count()).select_from(EntityMapping))
    assert int(mapping_count or 0) > 104


async def test_knockout_source_slots_are_materialized_and_visible_in_product_bracket(
    data_session: AsyncSession,
) -> None:
    fixture = _calendar_item(72)
    fixture.update(
        {
            "IdGroup": None,
            "StageName": [{"Locale": "en-GB", "Description": "Quarter-final"}],
            "GroupName": [],
            "PlaceHolderA": "W89",
            "PlaceHolderB": "W90",
            "Away": None,
        }
    )
    archive = MemoryArchive()
    async with _client_for({"Results": [fixture]}) as client:
        adapter = OfficialFifaCalendarProvider(
            competition_id="TEST_FIXTURE_COMPETITION",
            season_id="TEST_FIXTURE_SEASON",
            user_agent="TEST_FIXTURE WorldCup/1.0 contact=test@example.invalid",
            client=client,
            max_attempts=1,
        )
        service = BootstrapMaterializationService(data_session, archive)
        first = await service.sync_official_fifa(
            adapter,
            _registration("TEST_FIXTURE_KNOCKOUT_SLOTS"),
            expected_fixture_count=1,
        )
        second = await service.sync_official_fifa(
            adapter,
            _registration("TEST_FIXTURE_KNOCKOUT_SLOTS"),
            expected_fixture_count=1,
        )

    assert first.counts.knockout_slots_created == 2
    assert second.counts.knockout_slots_created == 0
    assert second.counts.knockout_slots_updated == 0
    slots = list(await data_session.scalars(select(KnockoutSlot).order_by(KnockoutSlot.side)))
    assert [slot.source_slot for slot in slots] == ["W89", "W90"]
    assert slots[0].resolved_team_id is not None
    assert slots[0].resolution_observation_id is not None
    assert slots[0].resolved_at is not None
    assert slots[1].resolved_team_id is None
    assert slots[1].resolution_observation_id is None

    tournament = await data_session.scalar(select(Tournament))
    assert tournament is not None
    bracket = await ProductQueryService(data_session).bracket(tournament.id)
    assert list(bracket.rounds) == ["Quarter-final"]
    bracket_match = bracket.rounds["Quarter-final"][0]
    assert [slot.source_slot for slot in bracket_match.slots] == ["W89", "W90"]
    assert bracket_match.slots[0].resolved_team is not None
    assert bracket_match.slots[1].resolved_team is None


async def test_completed_official_result_is_locked_and_conflict_is_append_only(
    data_session: AsyncSession,
) -> None:
    archive = MemoryArchive()
    first_payload = {"Results": [_calendar_item(0, home_score=2)]}
    conflicting_payload = {"Results": [_calendar_item(0, home_score=3)]}
    service = BootstrapMaterializationService(data_session, archive)

    async with _client_for(first_payload) as client:
        first_adapter = OfficialFifaCalendarProvider(
            competition_id="TEST_FIXTURE_COMPETITION",
            season_id="TEST_FIXTURE_SEASON",
            user_agent="TEST_FIXTURE WorldCup/1.0 contact=test@example.invalid",
            client=client,
            max_attempts=1,
        )
        first = await service.sync_official_fifa(
            first_adapter,
            _registration("TEST_FIXTURE_RESULT_LOCK"),
            expected_fixture_count=1,
        )
    async with _client_for(conflicting_payload) as client:
        second_adapter = OfficialFifaCalendarProvider(
            competition_id="TEST_FIXTURE_COMPETITION",
            season_id="TEST_FIXTURE_SEASON",
            user_agent="TEST_FIXTURE WorldCup/1.0 contact=test@example.invalid",
            client=client,
            max_attempts=1,
        )
        second = await service.sync_official_fifa(
            second_adapter,
            _registration("TEST_FIXTURE_RESULT_LOCK"),
            expected_fixture_count=1,
        )
        third = await service.sync_official_fifa(
            second_adapter,
            _registration("TEST_FIXTURE_RESULT_LOCK"),
            expected_fixture_count=1,
        )

    result = await data_session.scalar(select(OfficialResult))
    assert result is not None
    assert (result.score_a_final, result.score_b_final) == (2, 1)
    assert (result.score_a_90, result.score_b_90) == (2, 1)
    assert result.provider_result_type == 1
    assert result.source_reference is not None
    assert result.source_reference.startswith("observation:")
    assert first.counts.official_results_created == 1
    assert second.counts.official_results_created == 0
    assert second.counts.conflicts_detected == 1
    assert third.counts.conflicts_detected == 0
    assert third.counts.conflicts_existing == 1
    assert await data_session.scalar(select(func.count()).select_from(OfficialResult)) == 1
    assert await data_session.scalar(select(func.count()).select_from(DataConflict)) == 1

    tournament = await data_session.scalar(select(Tournament))
    assert tournament is not None
    assert tournament.status == "completed"


async def test_extra_time_final_score_is_not_mislabeled_as_regulation(
    data_session: AsyncSession,
) -> None:
    archive = MemoryArchive()
    payload = {"Results": [_calendar_item(0, home_score=2, result_type=3)]}
    async with _client_for(payload) as client:
        adapter = OfficialFifaCalendarProvider(
            competition_id="TEST_FIXTURE_COMPETITION",
            season_id="TEST_FIXTURE_SEASON",
            user_agent="TEST_FIXTURE WorldCup/1.0 contact=test@example.invalid",
            client=client,
            max_attempts=1,
        )
        await BootstrapMaterializationService(data_session, archive).sync_official_fifa(
            adapter,
            _registration("TEST_FIXTURE_EXTRA_TIME"),
            expected_fixture_count=1,
        )

    result = await data_session.scalar(select(OfficialResult))
    assert result is not None
    assert (result.score_a_final, result.score_b_final) == (2, 1)
    assert (result.score_a_90, result.score_b_90) == (None, None)
    assert (result.score_a_extra_time, result.score_b_extra_time) == (2, 1)
    assert result.provider_result_type == 3
