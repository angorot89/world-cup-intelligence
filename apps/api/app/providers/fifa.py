from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

import httpx

from app.providers.base import ProviderContractError
from app.providers.structured_http import OfficialStructuredHttpAdapter
from app.schemas.provenance import (
    FetchPlan,
    NormalizedObservationInput,
    ObservationDataClass,
    ProviderDescriptor,
    ProviderKind,
    PublicationTimeQuality,
)


def _required_text(value: Any, field: str) -> str:
    if not isinstance(value, (str, int)) or isinstance(value, bool) or not str(value).strip():
        raise ProviderContractError(f"FIFA calendar item is missing {field}")
    return str(value)


def _optional_text(value: Any) -> str | None:
    if isinstance(value, (str, int)) and not isinstance(value, bool) and str(value).strip():
        return str(value)
    return None


def _integer(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _iso_datetime(value: Any, field: str) -> datetime:
    if not isinstance(value, str):
        raise ProviderContractError(f"FIFA calendar item is missing {field}")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ProviderContractError(f"FIFA calendar item has invalid {field}") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ProviderContractError(f"FIFA calendar {field} must include an offset")
    return parsed.astimezone(UTC)


def _localized(values: Any) -> list[dict[str, str]]:
    if not isinstance(values, list):
        return []
    result: list[dict[str, str]] = []
    for value in values:
        if not isinstance(value, dict):
            continue
        locale = value.get("Locale")
        description = value.get("Description")
        if isinstance(locale, str) and isinstance(description, str):
            result.append({"locale": locale, "description": description})
    return result


def _side(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    return {
        "team_id": _optional_text(value.get("IdTeam")),
        "country_id": _optional_text(value.get("IdCountry")),
        "abbreviation": _optional_text(value.get("Abbreviation")),
        "short_name": _optional_text(value.get("ShortClubName")),
        "names": _localized(value.get("TeamName")),
    }


def _stadium(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    return {
        "stadium_id": _optional_text(value.get("IdStadium")),
        "city_id": _optional_text(value.get("IdCity")),
        "country_id": _optional_text(value.get("IdCountry")),
        "names": _localized(value.get("Name")),
        "city_names": _localized(value.get("CityName")),
    }


class FifaCalendarParser:
    """Strict parser for FIFA's public structured calendar response."""

    def __init__(self, *, completed_statuses: frozenset[int] = frozenset({0})) -> None:
        self._completed_statuses = completed_statuses

    def parse(
        self,
        payload: Any,
        *,
        fetched_at: datetime,
        parser_version: str,
    ) -> Sequence[NormalizedObservationInput]:
        del parser_version  # The ingestion record retains the exact parser version.
        if not isinstance(payload, dict) or not isinstance(payload.get("Results"), list):
            raise ProviderContractError("FIFA calendar response must contain a Results array")

        observations: list[NormalizedObservationInput] = []
        for raw_match in payload["Results"]:
            if not isinstance(raw_match, dict):
                raise ProviderContractError("FIFA calendar Results entries must be objects")
            match_id = _required_text(raw_match.get("IdMatch"), "IdMatch")
            kickoff_at = _iso_datetime(raw_match.get("Date"), "Date")
            status = _integer(raw_match.get("MatchStatus"))
            fixture_payload: dict[str, Any] = {
                "match_id": match_id,
                "competition_id": _optional_text(raw_match.get("IdCompetition")),
                "season_id": _optional_text(raw_match.get("IdSeason")),
                "competition_names": _localized(raw_match.get("CompetitionName")),
                "season_names": _localized(raw_match.get("SeasonName")),
                "stage_id": _optional_text(raw_match.get("IdStage")),
                "group_id": _optional_text(raw_match.get("IdGroup")),
                "kickoff_at": kickoff_at.isoformat(),
                "provider_local_date": _optional_text(raw_match.get("LocalDate")),
                "match_number": _integer(raw_match.get("MatchNumber")),
                "match_status": status,
                "home": _side(raw_match.get("Home")),
                "away": _side(raw_match.get("Away")),
                "placeholder_home": _optional_text(raw_match.get("PlaceHolderA")),
                "placeholder_away": _optional_text(raw_match.get("PlaceHolderB")),
                "stadium": _stadium(raw_match.get("Stadium")),
                "stage_names": _localized(raw_match.get("StageName")),
                "group_names": _localized(raw_match.get("GroupName")),
            }
            observations.append(
                NormalizedObservationInput(
                    provider_entity_type="match",
                    provider_entity_id=match_id,
                    claim_key=f"match:{match_id}:fixture",
                    fact_type="match.fixture",
                    data_class=ObservationDataClass.PRE_MATCH,
                    payload=fixture_payload,
                    source_event_at=kickoff_at,
                    published_at=None,
                    publication_time_quality=PublicationTimeQuality.UNKNOWN,
                    valid_from=kickoff_at,
                )
            )

            score_home = _integer(raw_match.get("HomeTeamScore"))
            score_away = _integer(raw_match.get("AwayTeamScore"))
            completed = (
                status in self._completed_statuses
                and score_home is not None
                and score_away is not None
                and score_home >= 0
                and score_away >= 0
                and kickoff_at <= fetched_at
            )
            if completed:
                observations.append(
                    NormalizedObservationInput(
                        provider_entity_type="match",
                        provider_entity_id=match_id,
                        claim_key=f"match:{match_id}:result",
                        fact_type="match.official_result",
                        data_class=ObservationDataClass.OUTCOME,
                        payload={
                            "match_id": match_id,
                            "score_home": score_home,
                            "score_away": score_away,
                            "penalty_score_home": _integer(raw_match.get("HomeTeamPenaltyScore")),
                            "penalty_score_away": _integer(raw_match.get("AwayTeamPenaltyScore")),
                            "winner_team_id": _optional_text(raw_match.get("Winner")),
                            "result_type": _integer(raw_match.get("ResultType")),
                            "officiality_status": _integer(raw_match.get("OfficialityStatus")),
                        },
                        source_event_at=kickoff_at,
                        published_at=None,
                        publication_time_quality=PublicationTimeQuality.UNKNOWN,
                        valid_from=kickoff_at,
                    )
                )
        return observations


class OfficialFifaCalendarProvider(OfficialStructuredHttpAdapter):
    """Configurable typed boundary for FIFA's official JSON calendar API.

    Competition and season identifiers are mandatory configuration. No match,
    result, or timestamp values are embedded in application code.
    """

    CALENDAR_PATH = "/api/v3/calendar/matches"

    def __init__(
        self,
        *,
        competition_id: str,
        season_id: str,
        user_agent: str,
        base_url: str = "https://api.fifa.com",
        language: str = "en",
        count: int = 500,
        completed_statuses: frozenset[int] = frozenset({0}),
        client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 15.0,
        max_attempts: int = 3,
        max_backoff_seconds: float = 2.0,
        private_headers: Mapping[str, str] | None = None,
    ) -> None:
        if not competition_id.strip() or not season_id.strip():
            raise ValueError("FIFA competition_id and season_id are required")
        if count < 1 or count > 500:
            raise ValueError("FIFA calendar count must be between 1 and 500")
        self.competition_id = competition_id
        self.season_id = season_id
        self.language = language
        self.count = count
        descriptor = ProviderDescriptor(
            key="fifa.official.calendar",
            display_name="FIFA Official Calendar API",
            kind=ProviderKind.OFFICIAL,
            adapter_version="1.1.0",
            capabilities=("fixtures", "kickoff_revisions", "official_results"),
            competitions=(f"{competition_id}:{season_id}",),
            entity_namespace="fifa-api-v3",
            supplied_temporal_fields=("Date", "LocalDate"),
            license_name="FIFA official public API terms subject to operator review",
            license_url="https://www.fifa.com/terms-of-service",
            attribution="FIFA",
            requests_per_minute=30,
            cache_ttl_seconds=300,
            supports_historical_revisions=False,
            supplies_original_publication_time=False,
        )
        health_query: dict[str, str | int | bool] = {
            "language": language,
            "count": 1,
            "IdCompetition": competition_id,
            "IdSeason": season_id,
        }
        super().__init__(
            descriptor=descriptor,
            base_url=base_url,
            parser=FifaCalendarParser(completed_statuses=completed_statuses),
            user_agent=user_agent,
            health_path=self.CALENDAR_PATH,
            health_query=health_query,
            client=client,
            timeout_seconds=timeout_seconds,
            max_attempts=max_attempts,
            max_backoff_seconds=max_backoff_seconds,
            private_headers=private_headers,
        )

    def calendar_plan(self) -> FetchPlan:
        return FetchPlan(
            resource_key=f"calendar:{self.competition_id}:{self.season_id}:{self.language}",
            path=self.CALENDAR_PATH,
            query={
                "language": self.language,
                "count": self.count,
                "IdCompetition": self.competition_id,
                "IdSeason": self.season_id,
            },
        )
