from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.provenance import (
    DataProvider,
    DataSource,
    ProviderCoverage,
    SourceHealthCheck,
)
from app.schemas.provenance import CoverageStatus, EnvironmentScope, ProviderHealthResult


class ProviderControlService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def disable_provider(
        self, provider_id: uuid.UUID, *, actor_user_id: uuid.UUID, reason: str
    ) -> DataProvider:
        provider = await self._required_provider(provider_id)
        provider.enabled = False
        provider.admin_disabled_at = datetime.now(UTC)
        provider.admin_disabled_by_user_id = actor_user_id
        provider.admin_disabled_reason = reason
        await self._session.flush()
        return provider

    async def enable_provider(self, provider_id: uuid.UUID) -> DataProvider:
        provider = await self._required_provider(provider_id)
        if (
            provider.environment_scope == EnvironmentScope.PRODUCTION
            and provider.terms_reviewed_at is None
        ):
            raise ValueError("production provider cannot be enabled before terms review")
        provider.enabled = True
        provider.admin_disabled_at = None
        provider.admin_disabled_by_user_id = None
        provider.admin_disabled_reason = None
        await self._session.flush()
        return provider

    async def set_source_enabled(
        self, source_id: uuid.UUID, *, enabled: bool, reason: str | None = None
    ) -> DataSource:
        source = await self._session.get(DataSource, source_id)
        if source is None:
            raise LookupError("data source not found")
        if enabled:
            provider = await self._required_provider(source.provider_id)
            if not provider.enabled or provider.admin_disabled_at is not None:
                raise ValueError("cannot enable a source while its provider is disabled")
            source.disabled_reason = None
        else:
            if not reason:
                raise ValueError("disabling a source requires a reason")
            source.disabled_reason = reason
        source.enabled = enabled
        await self._session.flush()
        return source

    async def record_health(
        self,
        provider_id: uuid.UUID,
        result: ProviderHealthResult,
        *,
        source_id: uuid.UUID | None = None,
    ) -> SourceHealthCheck:
        previous = await self._session.scalar(
            select(SourceHealthCheck)
            .where(SourceHealthCheck.provider_id == provider_id)
            .order_by(SourceHealthCheck.checked_at.desc())
            .limit(1)
        )
        failed = result.status not in {"healthy", "disabled"}
        failures = (previous.consecutive_failures if previous is not None and failed else 0) + int(
            failed
        )
        check = SourceHealthCheck(
            provider_id=provider_id,
            source_id=source_id,
            status=result.status,
            checked_at=result.checked_at,
            latency_ms=result.latency_ms,
            status_code=result.status_code,
            message=result.message,
            consecutive_failures=failures,
        )
        self._session.add(check)
        await self._session.flush()
        return check

    async def record_coverage(
        self,
        *,
        provider_id: uuid.UUID,
        source_id: uuid.UUID,
        scope_type: str,
        scope_key: str,
        fact_type: str,
        status: CoverageStatus,
        completeness: float,
        covered_from: datetime | None = None,
        covered_to: datetime | None = None,
        last_successful_fetch_at: datetime | None = None,
        freshness_seconds: int | None = None,
        details: dict[str, Any] | None = None,
        assessed_at: datetime | None = None,
    ) -> ProviderCoverage:
        coverage = ProviderCoverage(
            provider_id=provider_id,
            source_id=source_id,
            scope_type=scope_type,
            scope_key=scope_key,
            fact_type=fact_type,
            status=status,
            completeness=completeness,
            covered_from=covered_from,
            covered_to=covered_to,
            last_successful_fetch_at=last_successful_fetch_at,
            freshness_seconds=freshness_seconds,
            details=details or {},
            assessed_at=assessed_at or datetime.now(UTC),
        )
        self._session.add(coverage)
        await self._session.flush()
        return coverage

    async def _required_provider(self, provider_id: uuid.UUID) -> DataProvider:
        provider = await self._session.get(DataProvider, provider_id)
        if provider is None:
            raise LookupError("data provider not found")
        return provider
