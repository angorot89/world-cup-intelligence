from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.provenance import (
    DataConflict,
    EntityMapping,
    ManualOverride,
    Observation,
    ResolutionDecision,
)
from app.schemas.provenance import ConflictStatus, MappingStatus, ObservationDataClass


@dataclass(frozen=True, slots=True)
class MappingCandidate:
    canonical_entity_type: str
    canonical_entity_id: uuid.UUID
    confidence: float
    evidence: str


class EntityResolutionService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def propose(
        self,
        *,
        provider_id: uuid.UUID,
        source_id: uuid.UUID | None,
        entity_type: str,
        external_entity_id: str,
        candidates: Sequence[MappingCandidate],
        source_observation_id: uuid.UUID | None = None,
        automatic_threshold: float = 0.98,
    ) -> EntityMapping | DataConflict:
        ordered = sorted(
            candidates, key=lambda item: (-item.confidence, str(item.canonical_entity_id))
        )
        if len(ordered) == 1 and ordered[0].confidence >= automatic_threshold:
            candidate = ordered[0]
            version = await self._next_mapping_version(provider_id, entity_type, external_entity_id)
            mapping = EntityMapping(
                provider_id=provider_id,
                source_observation_id=source_observation_id,
                entity_type=entity_type,
                external_entity_id=external_entity_id,
                canonical_entity_type=candidate.canonical_entity_type,
                canonical_entity_id=candidate.canonical_entity_id,
                status=MappingStatus.AUTO,
                confidence=candidate.confidence,
                version=version,
                valid_from=datetime.now(UTC),
                reason=f"automatic mapping: {candidate.evidence}"[:1000],
            )
            self._session.add(mapping)
            await self._session.flush()
            return mapping

        conflict = DataConflict(
            provider_id=provider_id,
            source_id=source_id,
            entity_type=entity_type,
            external_entity_id=external_entity_id,
            fact_type="entity.mapping",
            competing_claims=[
                {
                    "canonical_entity_type": candidate.canonical_entity_type,
                    "canonical_entity_id": str(candidate.canonical_entity_id),
                    "confidence": candidate.confidence,
                    "evidence": candidate.evidence,
                }
                for candidate in ordered
            ],
            status=ConflictStatus.OPEN,
        )
        self._session.add(conflict)
        await self._session.flush()
        return conflict

    async def resolve(
        self,
        conflict_id: uuid.UUID,
        *,
        canonical_entity_type: str,
        canonical_entity_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        reason: str,
        policy_version: str,
    ) -> EntityMapping:
        conflict = await self._session.get(DataConflict, conflict_id)
        if conflict is None:
            raise LookupError("mapping conflict not found")
        if conflict.status != ConflictStatus.OPEN:
            raise ValueError("mapping conflict is not open")
        now = datetime.now(UTC)
        decision_version = (
            await self._session.scalar(
                select(func.max(ResolutionDecision.version)).where(
                    ResolutionDecision.conflict_id == conflict.id
                )
            )
            or 0
        ) + 1
        decision = ResolutionDecision(
            conflict_id=conflict.id,
            version=decision_version,
            policy="manual_entity_resolution",
            policy_version=policy_version,
            selected_canonical_entity_type=canonical_entity_type,
            selected_canonical_entity_id=canonical_entity_id,
            selected_observation_ids=[],
            actor_user_id=actor_user_id,
            reason=reason,
            decided_at=now,
        )
        mapping = EntityMapping(
            provider_id=conflict.provider_id,
            entity_type=conflict.entity_type,
            external_entity_id=conflict.external_entity_id,
            canonical_entity_type=canonical_entity_type,
            canonical_entity_id=canonical_entity_id,
            status=MappingStatus.MANUAL,
            confidence=1.0,
            version=await self._next_mapping_version(
                conflict.provider_id, conflict.entity_type, conflict.external_entity_id
            ),
            valid_from=now,
            decided_by_user_id=actor_user_id,
            reason=reason,
        )
        conflict.status = ConflictStatus.RESOLVED
        conflict.resolved_at = now
        self._session.add_all([decision, mapping])
        await self._session.flush()
        return mapping

    async def register_manual_observation(
        self,
        observation_id: uuid.UUID,
        *,
        actor_user_id: uuid.UUID,
        reason: str,
        documentary_reference: str,
        expires_at: datetime | None = None,
    ) -> ManualOverride:
        observation = await self._session.get(Observation, observation_id)
        if observation is None:
            raise LookupError("manual observation not found")
        if observation.data_class != ObservationDataClass.MANUAL:
            raise ValueError("manual overrides must point to a manual observation revision")
        override = ManualOverride(
            observation_id=observation.id,
            actor_user_id=actor_user_id,
            reason=reason,
            documentary_reference=documentary_reference,
            expires_at=expires_at,
        )
        self._session.add(override)
        await self._session.flush()
        return override

    async def _next_mapping_version(
        self, provider_id: uuid.UUID, entity_type: str, external_entity_id: str
    ) -> int:
        latest = await self._session.scalar(
            select(func.max(EntityMapping.version)).where(
                EntityMapping.provider_id == provider_id,
                EntityMapping.entity_type == entity_type,
                EntityMapping.external_entity_id == external_entity_id,
            )
        )
        return (latest or 0) + 1
