from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from app.providers.base import ProviderContractError, ProviderUnavailableError
from app.providers.historical_results import HistoricalResultsProvider

COMMIT_SHA = re.compile(r"^[0-9a-f]{40}$")


@dataclass(frozen=True, slots=True)
class RepositorySnapshot:
    commit_sha: str
    committed_at: datetime
    evidence_url: str
    raw_csv_path: str
    resolver_response_sha256: str


class GitHubHistoricalSnapshotResolver:
    """Resolve the last public dataset commit strictly before a backtest cutoff."""

    def __init__(
        self,
        *,
        user_agent: str,
        repository: str = "martj42/international_results",
        file_path: str = "results.csv",
        client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
            raise ValueError("repository must be an owner/name pair")
        if not user_agent.strip() or len(user_agent) < 12:
            raise ValueError("a descriptive provider User-Agent is required")
        self._repository = repository
        self._file_path = file_path.strip("/")
        self._user_agent = user_agent
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            base_url="https://api.github.com",
            timeout=httpx.Timeout(timeout_seconds),
            follow_redirects=False,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": user_agent,
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def resolve_before(self, cutoff: datetime) -> RepositorySnapshot:
        if cutoff.tzinfo is None or cutoff.utcoffset() is None:
            raise ValueError("backtest cutoff must be timezone-aware")
        cutoff_utc = cutoff.astimezone(UTC)
        try:
            response = await self._client.get(
                f"/repos/{self._repository}/commits",
                params={
                    "path": self._file_path,
                    "until": cutoff_utc.isoformat().replace("+00:00", "Z"),
                    "per_page": 1,
                },
            )
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError("historical commit resolver is unavailable") from exc
        if response.status_code != 200:
            raise ProviderUnavailableError(
                f"historical commit resolver returned HTTP {response.status_code}"
            )
        try:
            payload: Any = response.json()
        except ValueError as exc:
            raise ProviderContractError("historical commit resolver returned invalid JSON") from exc
        if not isinstance(payload, list) or len(payload) != 1 or not isinstance(payload[0], dict):
            raise ProviderContractError("no historical dataset commit exists before the cutoff")
        item = payload[0]
        commit_sha = item.get("sha")
        commit = item.get("commit")
        html_url = item.get("html_url")
        if not isinstance(commit_sha, str) or COMMIT_SHA.fullmatch(commit_sha) is None:
            raise ProviderContractError("historical snapshot has an invalid commit SHA")
        if not isinstance(commit, dict) or not isinstance(commit.get("committer"), dict):
            raise ProviderContractError("historical snapshot lacks commit metadata")
        committed_text = commit["committer"].get("date")
        if not isinstance(committed_text, str) or not isinstance(html_url, str):
            raise ProviderContractError("historical snapshot lacks publication evidence")
        try:
            committed_at = datetime.fromisoformat(committed_text.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ProviderContractError("historical snapshot has an invalid commit time") from exc
        committed_at = committed_at.astimezone(UTC)
        if committed_at >= cutoff_utc:
            raise ProviderContractError("resolved historical snapshot is not before the cutoff")
        return RepositorySnapshot(
            commit_sha=commit_sha,
            committed_at=committed_at,
            evidence_url=html_url,
            raw_csv_path=(
                f"/{self._repository}/{commit_sha}/{self._file_path}"
            ),
            resolver_response_sha256=hashlib.sha256(response.content).hexdigest(),
        )

    def provider_for(self, snapshot: RepositorySnapshot) -> HistoricalResultsProvider:
        return HistoricalResultsProvider(
            user_agent=self._user_agent,
            path=snapshot.raw_csv_path,
            snapshot_commit_sha=snapshot.commit_sha,
            snapshot_published_at=snapshot.committed_at,
            snapshot_evidence_url=snapshot.evidence_url,
        )
