from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_idempotency_key, require_roles
from app.core.config import Environment
from app.core.errors import AppError
from app.database.session import get_session
from app.models.auth import ROLE_ADMIN, User
from app.models.provenance import DataSource, ParserVersion
from app.repositories.product import ProductRepository
from app.schemas.product import (
    BacktestCreate,
    BacktestRead,
    DataConflictList,
    DataConflictResolutionCreate,
    IngestionSyncRequest,
    JobAccepted,
    ModelVersionCreate,
    ModelVersionList,
    ModelVersionRead,
    ProviderList,
    ProviderSyncRequest,
    ResolutionDecisionRead,
    SourceHealthList,
)
from app.services.administration import AdministrationService
from app.services.backtests import BacktestService
from app.services.product_queries import ProductQueryService, not_found

router = APIRouter(prefix="/admin", tags=["administration", "providers"])
admin = require_roles(ROLE_ADMIN)


@router.get("/providers", response_model=ProviderList)
async def list_providers(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, alias="pageSize", ge=1, le=100),
    _: User = Depends(admin),
    session: AsyncSession = Depends(get_session),
) -> ProviderList:
    return await ProductQueryService(session).providers(page=page, page_size=page_size)


@router.get("/source-health", response_model=SourceHealthList)
async def source_health(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, alias="pageSize", ge=1, le=100),
    provider_id: uuid.UUID | None = Query(default=None, alias="providerId"),
    _: User = Depends(admin),
    session: AsyncSession = Depends(get_session),
) -> SourceHealthList:
    return await ProductQueryService(session).source_health(
        page=page, page_size=page_size, provider_id=provider_id
    )


@router.get("/providers/{provider_id}/source-health", response_model=SourceHealthList)
async def provider_source_health(
    provider_id: uuid.UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, alias="pageSize", ge=1, le=100),
    _: User = Depends(admin),
    session: AsyncSession = Depends(get_session),
) -> SourceHealthList:
    if await ProductRepository(session).get_provider(provider_id) is None:
        raise not_found("provider")
    return await ProductQueryService(session).source_health(
        page=page, page_size=page_size, provider_id=provider_id
    )


@router.get("/data-conflicts", response_model=DataConflictList)
async def list_data_conflicts(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, alias="pageSize", ge=1, le=100),
    conflict_status: str | None = Query(
        default=None,
        alias="status",
        pattern=r"^(open|resolved|dismissed)$",
    ),
    _: User = Depends(admin),
    session: AsyncSession = Depends(get_session),
) -> DataConflictList:
    return await AdministrationService(session).conflicts(
        page=page,
        page_size=page_size,
        conflict_status=conflict_status,
    )


@router.patch(
    "/data-conflicts/{conflict_id}",
    response_model=ResolutionDecisionRead,
)
async def resolve_data_conflict(
    conflict_id: uuid.UUID,
    data: DataConflictResolutionCreate,
    request: Request,
    _: str = Depends(require_idempotency_key),
    actor: User = Depends(admin),
    session: AsyncSession = Depends(get_session),
) -> ResolutionDecisionRead:
    return await AdministrationService(session).resolve_conflict(
        conflict_id,
        data,
        actor=actor,
        request_id=request.state.request_id,
    )


@router.get("/model-versions", response_model=ModelVersionList)
async def list_model_versions(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, alias="pageSize", ge=1, le=100),
    _: User = Depends(admin),
    session: AsyncSession = Depends(get_session),
) -> ModelVersionList:
    return await AdministrationService(session).model_versions(
        page=page, page_size=page_size
    )


@router.post(
    "/model-versions",
    response_model=ModelVersionRead,
    status_code=status.HTTP_201_CREATED,
)
async def register_model_version(
    data: ModelVersionCreate,
    request: Request,
    _: str = Depends(require_idempotency_key),
    actor: User = Depends(admin),
    session: AsyncSession = Depends(get_session),
) -> ModelVersionRead:
    return await AdministrationService(session).create_model_version(
        data,
        actor=actor,
        request_id=request.state.request_id,
    )


@router.post(
    "/model-versions/{model_id}/publish",
    response_model=ModelVersionRead,
)
async def publish_model_version(
    model_id: uuid.UUID,
    request: Request,
    _: str = Depends(require_idempotency_key),
    actor: User = Depends(admin),
    session: AsyncSession = Depends(get_session),
) -> ModelVersionRead:
    return await AdministrationService(session).publish_model_version(
        model_id,
        actor=actor,
        request_id=request.state.request_id,
    )


@router.post(
    "/backtests/run",
    response_model=BacktestRead,
    status_code=status.HTTP_201_CREATED,
)
async def run_admin_backtest(
    data: BacktestCreate,
    request: Request,
    _: str = Depends(require_idempotency_key),
    actor: User = Depends(admin),
    session: AsyncSession = Depends(get_session),
) -> BacktestRead:
    return await BacktestService(
        session,
        code_revision=request.app.state.settings.build_sha,
        allow_test_fixtures=(
            request.app.state.settings.environment is Environment.TEST
        ),
    ).create(
        data,
        actor=actor,
        request_id=request.state.request_id,
    )


@router.post(
    "/providers/{provider_id}/sync",
    response_model=JobAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
async def sync_provider(
    provider_id: uuid.UUID,
    data: ProviderSyncRequest,
    request: Request,
    idempotency_key: str = Depends(require_idempotency_key),
    actor: User = Depends(admin),
    session: AsyncSession = Depends(get_session),
) -> JobAccepted:
    provider = await ProductRepository(session).get_provider(provider_id)
    if provider is None:
        raise not_found("provider")
    if (
        not provider.enabled
        or provider.admin_disabled_at is not None
        or (provider.environment_scope == "production" and provider.terms_reviewed_at is None)
    ):
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="provider_disabled",
            title="Provider disabled",
            detail="Enable the provider and complete the operator terms review before syncing",
        )
    source_query = select(DataSource).where(
        DataSource.provider_id == provider_id,
        DataSource.enabled.is_(True),
    )
    if data.source_key is not None:
        source_query = source_query.where(DataSource.key == data.source_key)
    source = await session.scalar(source_query.order_by(DataSource.key).limit(1))
    parser = await session.scalar(
        select(ParserVersion)
        .where(
            ParserVersion.provider_id == provider_id,
            ParserVersion.version == provider.adapter_version,
        )
        .order_by(ParserVersion.created_at.desc())
        .limit(1)
    )
    missing = []
    if source is None:
        missing.append("enabled_data_source")
    if parser is None:
        missing.append("parser_version")
    if missing:
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="ingestion_prerequisites_missing",
            title="Ingestion prerequisites missing",
            detail="The provider registration is incomplete",
            metadata={"missing": missing},
        )
    assert source is not None and parser is not None
    job_id = uuid.uuid5(
        uuid.NAMESPACE_URL,
        f"provider-sync:{actor.id}:{idempotency_key}",
    )
    if request.app.state.settings.environment is not Environment.TEST:
        from app.workers.product_tasks import sync_provider_source

        sync_provider_source.apply_async(
            args=[str(provider.id), str(source.id), str(parser.id)],
            task_id=str(job_id),
        )
    return JobAccepted(
        job_id=job_id,
        status="queued",
        status_url=(
            f"{request.app.state.settings.api_v1_prefix}/admin/providers/"
            f"{provider.id}/source-health"
        ),
    )


@router.post(
    "/ingestion/sync",
    response_model=JobAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
@router.post(
    "/ingestion/run",
    response_model=JobAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
async def sync_ingestion(
    data: IngestionSyncRequest,
    request: Request,
    idempotency_key: str = Depends(require_idempotency_key),
    actor: User = Depends(admin),
    session: AsyncSession = Depends(get_session),
) -> JobAccepted:
    """Stable command alias for operators and automation clients."""

    return await sync_provider(
        provider_id=data.provider_id,
        data=ProviderSyncRequest(source_key=data.source_key),
        request=request,
        idempotency_key=idempotency_key,
        actor=actor,
        session=session,
    )
