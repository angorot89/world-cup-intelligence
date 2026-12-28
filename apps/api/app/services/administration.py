from __future__ import annotations

import uuid
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from app.core.errors import AppError
from app.models.auth import User
from app.models.intelligence import ModelVersion
from app.models.provenance import ResolutionDecision
from app.repositories.product import ProductRepository
from app.schemas.product import (
    DataConflictList,
    DataConflictRead,
    DataConflictResolutionCreate,
    ModelVersionCreate,
    ModelVersionList,
    ModelVersionRead,
    ResolutionDecisionRead,
)
from app.services.audit import AuditService
from app.services.product_queries import not_found


def _observation_ids(value: Any) -> set[uuid.UUID]:
    found: set[uuid.UUID] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {
                "observation_id",
                "observationId",
                "source_observation_id",
                "sourceObservationId",
            }:
                with suppress(TypeError, ValueError):
                    found.add(uuid.UUID(str(item)))
            else:
                found.update(_observation_ids(item))
    elif isinstance(value, list):
        for item in value:
            found.update(_observation_ids(item))
    return found


class AdministrationService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repository = ProductRepository(session)
        self.audit = AuditService(session)

    async def conflicts(
        self,
        *,
        page: int,
        page_size: int,
        conflict_status: str | None,
    ) -> DataConflictList:
        rows, total = await self.repository.list_data_conflicts(
            page=page,
            page_size=page_size,
            conflict_status=conflict_status,
        )
        return DataConflictList(
            items=[DataConflictRead.model_validate(item) for item in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def resolve_conflict(
        self,
        conflict_id: uuid.UUID,
        data: DataConflictResolutionCreate,
        *,
        actor: User,
        request_id: str,
    ) -> ResolutionDecisionRead:
        conflict = await self.repository.get_data_conflict_for_update(conflict_id)
        if conflict is None:
            raise not_found("data_conflict")
        if conflict.status != "open":
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="data_conflict_closed",
                title="Data conflict already closed",
                detail="Resolution decisions are append-only and this conflict is already closed",
            )
        available_ids = _observation_ids(conflict.competing_claims)
        selected_ids = set(data.selected_observation_ids)
        if not selected_ids.issubset(available_ids):
            raise AppError(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="invalid_conflict_resolution",
                title="Invalid conflict resolution",
                detail="Every selected observation must appear in the conflict evidence",
                metadata={
                    "unknownObservationIds": sorted(
                        str(item) for item in selected_ids - available_ids
                    )
                },
            )
        previous = await self.repository.latest_resolution_decision(conflict_id)
        now = datetime.now(UTC)
        decision = ResolutionDecision(
            id=uuid.uuid4(),
            conflict_id=conflict.id,
            version=1 if previous is None else previous.version + 1,
            policy=data.policy,
            policy_version=data.policy_version,
            selected_canonical_entity_type=None,
            selected_canonical_entity_id=None,
            selected_observation_ids=[str(item) for item in data.selected_observation_ids],
            actor_user_id=actor.id,
            reason=data.reason,
            decided_at=now,
        )
        self.session.add(decision)
        conflict.status = data.status
        conflict.resolved_at = now
        await self.audit.record(
            "data_conflict.resolved",
            actor_user_id=actor.id,
            resource_type="data_conflict",
            resource_id=str(conflict.id),
            request_id=request_id,
            details={
                "decisionId": str(decision.id),
                "status": data.status,
                "policy": data.policy,
                "policyVersion": data.policy_version,
                "selectedObservationIds": decision.selected_observation_ids,
            },
        )
        await self.session.commit()
        return ResolutionDecisionRead(
            id=decision.id,
            conflict_id=decision.conflict_id,
            version=decision.version,
            policy=decision.policy,
            policy_version=decision.policy_version,
            selected_observation_ids=data.selected_observation_ids,
            actor_user_id=decision.actor_user_id,
            reason=decision.reason,
            decided_at=decision.decided_at,
            conflict_status=conflict.status,
        )

    async def model_versions(self, *, page: int, page_size: int) -> ModelVersionList:
        rows, total = await self.repository.list_model_versions(
            page=page, page_size=page_size
        )
        return ModelVersionList(
            items=[ModelVersionRead.model_validate(item) for item in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def create_model_version(
        self,
        data: ModelVersionCreate,
        *,
        actor: User,
        request_id: str,
    ) -> ModelVersionRead:
        if (
            await self.repository.model_version_by_name(
                name=data.name, version=data.version
            )
            is not None
        ):
            raise self._duplicate_model_version()
        model = ModelVersion(
            id=uuid.uuid4(),
            name=data.name,
            version=data.version,
            engine_type=data.engine_type,
            status=data.status,
            training_cutoff_at=data.training_cutoff_at,
            configuration=data.configuration,
            metrics=data.metrics,
            artifact_uri=data.artifact_uri,
            artifact_sha256=data.artifact_sha256,
            code_revision=data.code_revision,
        )
        self.session.add(model)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            await self.session.rollback()
            raise self._duplicate_model_version() from exc
        await self.audit.record(
            "model_version.registered",
            actor_user_id=actor.id,
            resource_type="model_version",
            resource_id=str(model.id),
            request_id=request_id,
            details={
                "name": model.name,
                "version": model.version,
                "engineType": model.engine_type,
                "status": model.status,
                "codeRevision": model.code_revision,
            },
        )
        await self.session.commit()
        await self.session.refresh(model)
        return ModelVersionRead.model_validate(model)

    async def publish_model_version(
        self,
        model_id: uuid.UUID,
        *,
        actor: User,
        request_id: str,
    ) -> ModelVersionRead:
        model = await self.repository.get_model_version(model_id)
        if model is None:
            raise not_found("model_version")
        if model.status == "published":
            return ModelVersionRead.model_validate(model)
        if model.status != "validated":
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="model_not_validated",
                title="Model version not validated",
                detail="Only a validated immutable model version can be published",
            )
        now = datetime.now(UTC)
        model.status = "published"
        model.published_at = now
        model.published_by_user_id = actor.id
        await self.audit.record(
            "model_version.published",
            actor_user_id=actor.id,
            resource_type="model_version",
            resource_id=str(model.id),
            request_id=request_id,
            details={"name": model.name, "version": model.version},
        )
        await self.session.commit()
        await self.session.refresh(model)
        return ModelVersionRead.model_validate(model)

    @staticmethod
    def _duplicate_model_version() -> AppError:
        return AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="model_version_exists",
            title="Model version already exists",
            detail="A model version with this name and version is already registered",
        )
