from __future__ import annotations

import csv
import hashlib
import io
from collections.abc import Sequence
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

EXPECTED_COLUMNS = frozenset(
    {
        "date",
        "home_team",
        "away_team",
        "home_score",
        "away_score",
        "tournament",
        "city",
        "country",
        "neutral",
    }
)


def _decode_csv(content: bytes) -> list[dict[str, str]]:
    text = content.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    if reader.fieldnames is None or not EXPECTED_COLUMNS.issubset(reader.fieldnames):
        raise ValueError("historical results CSV has an unexpected schema")
    return [dict(row) for row in reader]


def _real_team_name(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    if not stripped or stripped.upper() in {"NA", "N/A", "NULL", "NONE"}:
        return None
    return stripped


def _score(value: Any) -> int | None:
    if not isinstance(value, str) or not value.strip().isdigit():
        return None
    parsed = int(value)
    return parsed if parsed >= 0 else None


class HistoricalResultsCsvParser:
    """Normalizes only complete, scored international results from the CC0 CSV."""

    def __init__(
        self,
        *,
        snapshot_commit_sha: str | None = None,
        snapshot_published_at: datetime | None = None,
        snapshot_evidence_url: str | None = None,
    ) -> None:
        supplied = (
            snapshot_commit_sha is not None,
            snapshot_published_at is not None,
            snapshot_evidence_url is not None,
        )
        if any(supplied) and not all(supplied):
            raise ValueError(
                "commit SHA, publication time, and evidence URL must be supplied together"
            )
        if snapshot_commit_sha is not None and (
            len(snapshot_commit_sha) != 40
            or any(character not in "0123456789abcdef" for character in snapshot_commit_sha)
        ):
            raise ValueError("snapshot commit SHA must be 40 lowercase hexadecimal characters")
        if snapshot_published_at is not None and (
            snapshot_published_at.tzinfo is None
            or snapshot_published_at.utcoffset() is None
        ):
            raise ValueError("snapshot publication time must be timezone-aware")
        self._snapshot_commit_sha = snapshot_commit_sha
        self._snapshot_published_at = (
            snapshot_published_at.astimezone(UTC) if snapshot_published_at else None
        )
        self._snapshot_evidence_url = snapshot_evidence_url

    def parse(
        self,
        payload: Any,
        *,
        fetched_at: datetime,
        parser_version: str,
    ) -> Sequence[NormalizedObservationInput]:
        del fetched_at, parser_version
        if not isinstance(payload, list):
            raise ProviderContractError("historical results payload must be CSV rows")
        observations: list[NormalizedObservationInput] = []
        for row in payload:
            if not isinstance(row, dict):
                raise ProviderContractError("historical results CSV row must be a mapping")
            home_team = _real_team_name(row.get("home_team"))
            away_team = _real_team_name(row.get("away_team"))
            home_score = _score(row.get("home_score"))
            away_score = _score(row.get("away_score"))
            if home_team is None or away_team is None or home_score is None or away_score is None:
                continue
            date_text = row.get("date")
            if not isinstance(date_text, str):
                continue
            try:
                match_date = datetime.strptime(date_text.strip(), "%Y-%m-%d").replace(tzinfo=UTC)
            except ValueError:
                continue
            identity_text = "\x1f".join(
                (
                    date_text.strip(),
                    home_team,
                    away_team,
                    str(row.get("tournament", "")).strip(),
                    str(row.get("city", "")).strip(),
                    str(row.get("country", "")).strip(),
                )
            )
            external_id = hashlib.sha256(identity_text.encode()).hexdigest()
            neutral_text = str(row.get("neutral", "")).strip().upper()
            neutral = True if neutral_text == "TRUE" else False if neutral_text == "FALSE" else None
            observations.append(
                NormalizedObservationInput(
                    provider_entity_type="historical_match",
                    provider_entity_id=external_id,
                    claim_key=f"historical_match:{external_id}:result",
                    fact_type="match.historical_result",
                    data_class=ObservationDataClass.OUTCOME,
                    payload={
                        "match_date": date_text.strip(),
                        "date_precision": "day",
                        "home_team": home_team,
                        "away_team": away_team,
                        "home_score": home_score,
                        "away_score": away_score,
                        "tournament": str(row.get("tournament", "")).strip() or None,
                        "city": str(row.get("city", "")).strip() or None,
                        "country": str(row.get("country", "")).strip() or None,
                        "neutral": neutral,
                        "snapshot_commit_sha": self._snapshot_commit_sha,
                        "snapshot_evidence_url": self._snapshot_evidence_url,
                        "reconstruction_eligible": self._snapshot_published_at is not None,
                        "reconstruction_limitation": (
                            None
                            if self._snapshot_published_at is not None
                            else "original publication time unavailable"
                        ),
                    },
                    source_event_at=match_date,
                    published_at=self._snapshot_published_at,
                    publication_time_quality=(
                        PublicationTimeQuality.VERIFIED
                        if self._snapshot_published_at is not None
                        else PublicationTimeQuality.UNKNOWN
                    ),
                    valid_from=match_date,
                )
            )
        return observations


class HistoricalResultsProvider(OfficialStructuredHttpAdapter):
    """CC0 international-results adapter; no pandas and no HTML scraping."""

    RESULTS_PATH = "/martj42/international_results/master/results.csv"

    def __init__(
        self,
        *,
        user_agent: str,
        base_url: str = "https://raw.githubusercontent.com",
        path: str = RESULTS_PATH,
        client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 30.0,
        max_attempts: int = 3,
        max_backoff_seconds: float = 2.0,
        snapshot_commit_sha: str | None = None,
        snapshot_published_at: datetime | None = None,
        snapshot_evidence_url: str | None = None,
    ) -> None:
        self.path = path
        descriptor = ProviderDescriptor(
            key="martj42.international_results",
            display_name="International football results",
            kind=ProviderKind.OPEN,
            adapter_version="1.1.0",
            capabilities=("historical_results",),
            competitions=("men_full_internationals",),
            entity_namespace="martj42-international-results-row-v1",
            supplied_temporal_fields=("date",),
            license_name="CC0 1.0 Universal",
            license_url=("https://github.com/martj42/international_results/blob/master/LICENSE"),
            attribution="martj42/international_results and its acknowledged sources",
            requests_per_minute=10,
            cache_ttl_seconds=86400,
            supports_historical_revisions=True,
            supplies_original_publication_time=snapshot_published_at is not None,
        )
        super().__init__(
            descriptor=descriptor,
            base_url=base_url,
            parser=HistoricalResultsCsvParser(
                snapshot_commit_sha=snapshot_commit_sha,
                snapshot_published_at=snapshot_published_at,
                snapshot_evidence_url=snapshot_evidence_url,
            ),
            user_agent=user_agent,
            health_path=path,
            client=client,
            timeout_seconds=timeout_seconds,
            max_attempts=max_attempts,
            max_backoff_seconds=max_backoff_seconds,
            accepted_media_types=frozenset({"text/plain", "text/csv", "application/octet-stream"}),
            payload_decoder=_decode_csv,
        )

    def results_plan(self) -> FetchPlan:
        return FetchPlan(resource_key="international-results:master:results.csv", path=self.path)
