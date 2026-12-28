from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys
from datetime import UTC, datetime
from urllib.parse import urlsplit

from pydantic import ValidationError
from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import PasswordService
from app.database.session import create_database_resources
from app.ingestion import ProviderControlService, build_raw_object_archive
from app.ingestion.bootstrap import (
    BootstrapMaterializationService,
    HistoricalDatasetMetadata,
    ProviderRegistration,
)
from app.models.auth import ROLE_ADMIN
from app.models.provenance import DataProvider, DataSource, ParserVersion
from app.providers.base import ProviderAdapter
from app.providers.fifa import OfficialFifaCalendarProvider
from app.providers.github_history import GitHubHistoricalSnapshotResolver
from app.providers.historical_results import HistoricalResultsProvider
from app.schemas.provenance import EnvironmentScope
from app.schemas.users import AdminUserCreate
from app.services.audit import AuditService
from app.services.users import UserService


async def create_admin(email: str, display_name: str | None) -> int:
    password = os.environ.get("WORLD_CUP_ADMIN_PASSWORD") or getpass.getpass(
        "Administrator password: "
    )
    confirmation = (
        password
        if os.environ.get("WORLD_CUP_ADMIN_PASSWORD")
        else getpass.getpass("Confirm password: ")
    )
    if password != confirmation:
        print("Passwords do not match", file=sys.stderr)
        return 2

    try:
        payload = AdminUserCreate(
            email=email,
            password=password,
            display_name=display_name,
            roles={ROLE_ADMIN},
        )
    except ValidationError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    resources = create_database_resources(get_settings())
    try:
        async with resources.session_factory() as session:
            try:
                user = await UserService(session, PasswordService()).create_user(
                    payload,
                    actor_user_id=None,
                    request_id="cli-bootstrap",
                )
            except AppError as exc:
                print(exc.detail, file=sys.stderr)
                return 1
        print(f"Created administrator {user.email} ({user.id})")
    finally:
        await resources.engine.dispose()
    return 0


async def register_providers() -> int:
    """Register built-in adapters disabled; an operator must review terms separately."""

    settings = get_settings()
    resources = create_database_resources(settings)
    parsed = urlsplit(settings.historical_results_url)
    if parsed.scheme != "https" or not parsed.hostname:
        print("Historical results URL must be an absolute HTTPS URL", file=sys.stderr)
        return 2
    adapters = (
        (
            OfficialFifaCalendarProvider(
                competition_id=settings.fifa_competition_id,
                season_id=settings.fifa_season_id,
                user_agent=settings.provider_user_agent,
                base_url=settings.fifa_api_base_url,
            ),
            ProviderRegistration(
                source_key="calendar",
                source_display_name="FIFA World Cup calendar",
                resource_namespace="fifa-api-v3:calendar",
                parser_name="fifa-calendar",
                schema_version="fifa-calendar-v1",
                priority=10,
                enabled=False,
                coverage_definition={"expectedFixtureCount": 104},
                required_attribution="FIFA",
            ),
        ),
        (
            HistoricalResultsProvider(
                user_agent=settings.provider_user_agent,
                base_url=f"{parsed.scheme}://{parsed.netloc}",
                path=parsed.path,
            ),
            ProviderRegistration(
                source_key="international-results",
                source_display_name="International results CC0 dataset",
                resource_namespace="martj42:international-results",
                parser_name="international-results-csv",
                schema_version="international-results-v1",
                priority=100,
                enabled=False,
                required_attribution="martj42/international_results",
            ),
        ),
    )
    try:
        async with resources.session_factory() as session:
            bootstrap = BootstrapMaterializationService(
                session, build_raw_object_archive(settings)
            )
            registrations = []
            for adapter, registration in adapters:
                registrations.append(await bootstrap.register(adapter, registration))
            await AuditService(session).record(
                "provider.builtins_registered",
                request_id="cli-provider-registration",
                details={
                    "providers": [str(item.provider_id) for item in registrations],
                    "enabled": False,
                },
            )
            await session.commit()
        for item in registrations:
            print(
                f"Registered provider={item.provider_id} source={item.source_id} "
                f"parser={item.parser_version_id} (disabled)"
            )
    finally:
        for adapter, _registration in adapters:
            await adapter.aclose()
        await resources.engine.dispose()
    return 0


def _aware_iso(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("reviewed-at must include a timezone offset")
    return parsed.astimezone(UTC)


async def review_provider(
    provider_key: str,
    reviewed_at_text: str,
    *,
    enable: bool,
) -> int:
    """Record an operator review; enabling is a separate explicit flag."""

    try:
        reviewed_at = _aware_iso(reviewed_at_text)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    resources = create_database_resources(get_settings())
    try:
        async with resources.session_factory() as session:
            provider = await session.scalar(
                select(DataProvider).where(DataProvider.key == provider_key)
            )
            if provider is None:
                print("Provider is not registered", file=sys.stderr)
                return 1
            provider.terms_reviewed_at = reviewed_at
            if enable:
                provider.enabled = True
                provider.admin_disabled_at = None
                provider.admin_disabled_by_user_id = None
                provider.admin_disabled_reason = None
                sources = list(
                    await session.scalars(
                        select(DataSource).where(DataSource.provider_id == provider.id)
                    )
                )
                for source in sources:
                    source.enabled = True
                    source.disabled_reason = None
            await AuditService(session).record(
                "provider.terms_reviewed",
                resource_type="data_provider",
                resource_id=str(provider.id),
                request_id="cli-provider-review",
                details={
                    "providerKey": provider.key,
                    "reviewedAt": reviewed_at.isoformat(),
                    "enabled": enable,
                },
            )
            await session.commit()
        print(
            f"Recorded terms review for {provider_key}; "
            f"provider {'enabled' if enable else 'remains disabled'}"
        )
    finally:
        await resources.engine.dispose()
    return 0


async def sync_historical_snapshot(cutoff_text: str) -> int:
    """Resolve and ingest the last CC0 dataset commit strictly before a cutoff."""

    try:
        cutoff = _aware_iso(cutoff_text)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    settings = get_settings()
    resources = create_database_resources(settings)
    resolver = GitHubHistoricalSnapshotResolver(
        user_agent=settings.provider_user_agent
    )
    adapter: HistoricalResultsProvider | None = None
    try:
        snapshot = await resolver.resolve_before(cutoff)
        adapter = resolver.provider_for(snapshot)
        async with resources.session_factory() as session:
            provider = await session.scalar(
                select(DataProvider).where(DataProvider.key == adapter.descriptor.key)
            )
            if provider is None:
                print(
                    "Historical provider is not registered; run register-providers first",
                    file=sys.stderr,
                )
                return 1
            source = await session.scalar(
                select(DataSource).where(
                    DataSource.provider_id == provider.id,
                    DataSource.key == "international-results",
                )
            )
            if source is None:
                print("Historical data source registration is missing", file=sys.stderr)
                return 1
            if (
                not provider.enabled
                or not source.enabled
                or provider.admin_disabled_at is not None
                or provider.terms_reviewed_at is None
            ):
                print(
                    "Historical provider is disabled or has no operator terms review; "
                    "run review-provider --enable first",
                    file=sys.stderr,
                )
                return 1
            reviewed_at = provider.terms_reviewed_at
            if reviewed_at.tzinfo is None:
                reviewed_at = reviewed_at.replace(tzinfo=UTC)
            registration = ProviderRegistration(
                source_key=source.key,
                source_display_name=source.display_name,
                resource_namespace=source.resource_namespace,
                parser_name="international-results-csv",
                schema_version="international-results-v1",
                priority=provider.priority,
                enabled=True,
                terms_reviewed_at=reviewed_at,
                coverage_definition=source.coverage_definition,
                retention_policy=source.retention_policy,
                required_attribution=source.required_attribution,
            )
            report = await BootstrapMaterializationService(
                session, build_raw_object_archive(settings)
            ).sync_historical_results(
                adapter,
                registration,
                snapshot=HistoricalDatasetMetadata(
                    commit_sha=snapshot.commit_sha,
                    committed_at=snapshot.committed_at,
                    evidence_url=snapshot.evidence_url,
                ),
            )
            await AuditService(session).record(
                "provider.historical_snapshot_synced",
                resource_type="data_provider",
                resource_id=str(provider.id),
                request_id="cli-historical-snapshot-sync",
                details={
                    "cutoff": cutoff.isoformat(),
                    "commitSha": snapshot.commit_sha,
                    "committedAt": snapshot.committed_at.isoformat(),
                    "evidenceUrl": snapshot.evidence_url,
                    "rawResolverSha256": snapshot.resolver_response_sha256,
                    "fetchId": str(report.ingestion.fetch_id),
                    "historicalResultsCreated": report.counts.historical_results_created,
                },
            )
            await session.commit()
        print(
            f"Synced historical snapshot {snapshot.commit_sha} from "
            f"{snapshot.committed_at.isoformat()} strictly before {cutoff.isoformat()}; "
            f"created {report.counts.historical_results_created} historical results"
        )
    finally:
        if adapter is not None:
            await adapter.aclose()
        await resolver.aclose()
        await resources.engine.dispose()
    return 0


def _current_adapters() -> tuple[tuple[ProviderAdapter, str], ...]:
    settings = get_settings()
    parsed = urlsplit(settings.historical_results_url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Historical results URL must be an absolute HTTPS URL")
    return (
        (
            OfficialFifaCalendarProvider(
                competition_id=settings.fifa_competition_id,
                season_id=settings.fifa_season_id,
                user_agent=settings.provider_user_agent,
                base_url=settings.fifa_api_base_url,
            ),
            "calendar",
        ),
        (
            HistoricalResultsProvider(
                user_agent=settings.provider_user_agent,
                base_url=f"{parsed.scheme}://{parsed.netloc}",
                path=parsed.path,
            ),
            "international-results",
        ),
    )


async def sync_current_data() -> int:
    """Fetch and materialize every explicitly enabled, terms-reviewed built-in source."""

    settings = get_settings()
    resources = create_database_resources(settings)
    try:
        adapters = _current_adapters()
    except ValueError as exc:
        await resources.engine.dispose()
        print(str(exc), file=sys.stderr)
        return 2
    synced = 0
    skipped = 0
    try:
        async with resources.session_factory() as session:
            archive = build_raw_object_archive(settings)
            bootstrap = BootstrapMaterializationService(session, archive)
            for adapter, source_key in adapters:
                provider = await session.scalar(
                    select(DataProvider).where(
                        DataProvider.key == adapter.descriptor.key
                    )
                )
                if provider is None:
                    skipped += 1
                    print(
                        f"Skipping {adapter.descriptor.key}: provider is not registered",
                        file=sys.stderr,
                    )
                    continue
                source = await session.scalar(
                    select(DataSource).where(
                        DataSource.provider_id == provider.id,
                        DataSource.key == source_key,
                    )
                )
                if source is None:
                    skipped += 1
                    print(
                        f"Skipping {provider.key}: registered source {source_key!r} is missing",
                        file=sys.stderr,
                    )
                    continue
                if (
                    not provider.enabled
                    or not source.enabled
                    or provider.admin_disabled_at is not None
                    or provider.terms_reviewed_at is None
                ):
                    skipped += 1
                    print(
                        f"Skipping {provider.key}: provider/source is disabled or terms "
                        "review is missing",
                        file=sys.stderr,
                    )
                    continue
                parser = await session.scalar(
                    select(ParserVersion)
                    .where(
                        ParserVersion.provider_id == provider.id,
                        ParserVersion.version == adapter.descriptor.adapter_version,
                    )
                    .order_by(ParserVersion.created_at.desc())
                    .limit(1)
                )
                if parser is None:
                    skipped += 1
                    print(
                        f"Skipping {provider.key}: parser registration is missing",
                        file=sys.stderr,
                    )
                    continue
                reviewed_at = provider.terms_reviewed_at
                if reviewed_at.tzinfo is None:
                    reviewed_at = reviewed_at.replace(tzinfo=UTC)
                registration = ProviderRegistration(
                    source_key=source.key,
                    source_display_name=source.display_name,
                    resource_namespace=source.resource_namespace,
                    parser_name=parser.name,
                    schema_version=parser.schema_version,
                    priority=provider.priority,
                    environment_scope=EnvironmentScope(provider.environment_scope),
                    enabled=True,
                    terms_reviewed_at=reviewed_at,
                    coverage_definition=source.coverage_definition,
                    retention_policy=source.retention_policy,
                    required_attribution=source.required_attribution,
                )
                health = await adapter.healthcheck()
                await ProviderControlService(session).record_health(
                    provider.id,
                    health,
                    source_id=source.id,
                )
                if health.status != "healthy":
                    await session.commit()
                    skipped += 1
                    print(
                        f"Skipping {provider.key}: health check is {health.status}",
                        file=sys.stderr,
                    )
                    continue
                if isinstance(adapter, OfficialFifaCalendarProvider):
                    report = await bootstrap.sync_official_fifa(adapter, registration)
                elif isinstance(adapter, HistoricalResultsProvider):
                    report = await bootstrap.sync_historical_results(adapter, registration)
                else:
                    raise TypeError("unsupported built-in provider adapter")
                await AuditService(session).record(
                    "provider.current_data_synced",
                    resource_type="data_provider",
                    resource_id=str(provider.id),
                    request_id="cli-current-data-sync",
                    details={
                        "providerKey": provider.key,
                        "sourceKey": source.key,
                        "fetchId": str(report.ingestion.fetch_id),
                        "fixturesCreated": report.counts.fixtures_created,
                        "fixturesUpdated": report.counts.fixtures_updated,
                        "officialResultsCreated": report.counts.official_results_created,
                        "historicalResultsCreated": report.counts.historical_results_created,
                    },
                )
                await session.commit()
                synced += 1
                print(
                    f"Synced {provider.key}: fetch={report.ingestion.fetch_id} "
                    f"fixtures={report.counts.fixtures_created + report.counts.fixtures_updated} "
                    f"officialResults={report.counts.official_results_created} "
                    f"historicalResults={report.counts.historical_results_created}"
                )
    finally:
        for adapter, _source_key in adapters:
            close = getattr(adapter, "aclose", None)
            if close is not None:
                await close()
        await resources.engine.dispose()
    if synced == 0:
        print(
            "No provider was synced. Register, review and explicitly enable a built-in "
            "provider first.",
            file=sys.stderr,
        )
        return 1
    if skipped:
        print(f"Synced {synced} provider(s); skipped {skipped}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="world-cup-api")
    subparsers = parser.add_subparsers(dest="command", required=True)
    create = subparsers.add_parser("create-admin", help="create an administrator")
    create.add_argument("--email", required=True)
    create.add_argument("--display-name")
    subparsers.add_parser(
        "register-providers",
        help="register built-in data adapters disabled by default",
    )
    review = subparsers.add_parser(
        "review-provider",
        help="record an operator terms review and optionally enable a provider",
    )
    review.add_argument("--provider-key", required=True)
    review.add_argument(
        "--reviewed-at",
        required=True,
        help="timezone-aware ISO-8601 time when the operator completed review",
    )
    review.add_argument(
        "--enable",
        action="store_true",
        help="explicitly enable the provider and its registered sources",
    )
    historical = subparsers.add_parser(
        "sync-historical-snapshot",
        help="resolve and ingest the last public dataset commit strictly before a cutoff",
    )
    historical.add_argument(
        "--cutoff",
        required=True,
        help="timezone-aware ISO-8601 prediction cutoff (normally exact kickoff)",
    )
    subparsers.add_parser(
        "sync-current-data",
        help="ingest current data from enabled, terms-reviewed built-in providers",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if args.command == "create-admin":
        raise SystemExit(asyncio.run(create_admin(args.email, args.display_name)))
    if args.command == "register-providers":
        raise SystemExit(asyncio.run(register_providers()))
    if args.command == "review-provider":
        raise SystemExit(
            asyncio.run(
                review_provider(
                    args.provider_key,
                    args.reviewed_at,
                    enable=args.enable,
                )
            )
        )
    if args.command == "sync-historical-snapshot":
        raise SystemExit(asyncio.run(sync_historical_snapshot(args.cutoff)))
    if args.command == "sync-current-data":
        raise SystemExit(asyncio.run(sync_current_data()))


if __name__ == "__main__":
    main()
