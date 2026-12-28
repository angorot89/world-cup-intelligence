from __future__ import annotations

import asyncio
import uuid
from datetime import UTC
from urllib.parse import urlsplit

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.database.session import create_database_resources
from app.ingestion import ProviderControlService, build_raw_object_archive
from app.ingestion.bootstrap import (
    BootstrapMaterializationService,
    ProviderRegistration,
)
from app.models.provenance import DataProvider, DataSource, ParserVersion
from app.providers.base import ProviderAdapter
from app.providers.fifa import OfficialFifaCalendarProvider
from app.providers.historical_results import HistoricalResultsProvider
from app.schemas.provenance import EnvironmentScope
from app.services.simulations import SimulationService
from app.workers.celery_app import celery_app


@celery_app.task(
    name="product.run_simulation",
    autoretry_for=(ConnectionError,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 2},
)  # type: ignore[untyped-decorator]
def run_simulation(simulation_id: str) -> None:
    """Execute one durable run by identifier; never transport engine inputs."""

    asyncio.run(_run_simulation(uuid.UUID(simulation_id)))


async def _run_simulation(simulation_id: uuid.UUID) -> None:
    resources = create_database_resources(get_settings())
    try:
        async with resources.session_factory() as session:
            await SimulationService(session).execute(simulation_id)
    finally:
        await resources.engine.dispose()


def _adapter(settings: Settings, provider: DataProvider) -> ProviderAdapter:
    if provider.key == "fifa.official.calendar":
        fifa_adapter = OfficialFifaCalendarProvider(
            competition_id=settings.fifa_competition_id,
            season_id=settings.fifa_season_id,
            user_agent=settings.provider_user_agent,
            base_url=settings.fifa_api_base_url,
        )
        return fifa_adapter
    if provider.key == "martj42.international_results":
        parsed = urlsplit(settings.historical_results_url)
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError("historical results provider URL is invalid")
        base_url = f"{parsed.scheme}://{parsed.netloc}"
        historical_adapter = HistoricalResultsProvider(
            user_agent=settings.provider_user_agent,
            base_url=base_url,
            path=parsed.path,
        )
        return historical_adapter
    raise ValueError(f"no runtime adapter is configured for provider {provider.key}")


@celery_app.task(
    name="ingestion.sync_provider_source",
    autoretry_for=(ConnectionError,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 2},
)  # type: ignore[untyped-decorator]
def sync_provider_source(
    provider_id: str,
    source_id: str,
    parser_version_id: str,
) -> None:
    """Fetch and normalize one registered source using identifier-only arguments."""

    asyncio.run(
        _sync_provider_source(
            uuid.UUID(provider_id),
            uuid.UUID(source_id),
            uuid.UUID(parser_version_id),
        )
    )


async def _sync_provider_source(
    provider_id: uuid.UUID,
    source_id: uuid.UUID,
    parser_version_id: uuid.UUID,
) -> None:
    settings = get_settings()
    resources = create_database_resources(settings)
    adapter: ProviderAdapter | None = None
    try:
        async with resources.session_factory() as session:
            provider, source, parser = await _registered_rows(
                session, provider_id, source_id, parser_version_id
            )
            adapter = _adapter(settings, provider)
            if adapter.descriptor.key != provider.key:
                raise ValueError("runtime adapter does not match the registered provider")
            health = await adapter.healthcheck()
            await ProviderControlService(session).record_health(
                provider.id, health, source_id=source.id
            )
            terms_reviewed_at = provider.terms_reviewed_at
            if terms_reviewed_at is not None and terms_reviewed_at.tzinfo is None:
                terms_reviewed_at = terms_reviewed_at.replace(tzinfo=UTC)
            registration = ProviderRegistration(
                source_key=source.key,
                source_display_name=source.display_name,
                resource_namespace=source.resource_namespace,
                parser_name=parser.name,
                schema_version=parser.schema_version,
                priority=provider.priority,
                environment_scope=EnvironmentScope(provider.environment_scope),
                enabled=provider.enabled and source.enabled,
                terms_reviewed_at=terms_reviewed_at,
                coverage_definition=source.coverage_definition,
                retention_policy=source.retention_policy,
                required_attribution=source.required_attribution,
            )
            bootstrap = BootstrapMaterializationService(
                session,
                build_raw_object_archive(settings),
                allow_test_fixtures=settings.environment.value == "test",
            )
            if isinstance(adapter, OfficialFifaCalendarProvider):
                report = await bootstrap.sync_official_fifa(adapter, registration)
            elif isinstance(adapter, HistoricalResultsProvider):
                report = await bootstrap.sync_historical_results(adapter, registration)
            else:
                raise ValueError("unsupported materialization adapter")
            if (
                report.registration.provider_id,
                report.registration.source_id,
                report.registration.parser_version_id,
            ) != (provider.id, source.id, parser.id):
                raise ValueError("bootstrap registration IDs changed unexpectedly")
            await session.commit()
    finally:
        if adapter is not None:
            close = getattr(adapter, "aclose", None)
            if close is not None:
                await close()
        await resources.engine.dispose()


async def _registered_rows(
    session: AsyncSession,
    provider_id: uuid.UUID,
    source_id: uuid.UUID,
    parser_version_id: uuid.UUID,
) -> tuple[DataProvider, DataSource, ParserVersion]:
    provider = await session.get(DataProvider, provider_id)
    source = await session.get(DataSource, source_id)
    parser = await session.get(ParserVersion, parser_version_id)
    if provider is None or source is None or parser is None:
        raise ValueError("provider registration identifiers are invalid")
    if source.provider_id != provider.id or parser.provider_id != provider.id:
        raise ValueError("source or parser does not belong to the provider")
    return provider, source, parser
