from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.hashing import canonical_sha256
from app.models.provenance import (
    DataProvider,
    DataSnapshot,
    DataSnapshotItem,
    DataSource,
    LeakageValidation,
    Observation,
    RawSourceObject,
    ResolutionDecision,
    SourceFetch,
)
from app.schemas.provenance import (
    KnowledgeMode,
    LeakageFailure,
    LeakageReport,
    ObservationDataClass,
    PublicationTimeQuality,
    SnapshotCreate,
)

LEAKAGE_RULES_VERSION = "temporal-v1"


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        # SQLite loses timezone offsets despite timezone=True. Stored values in this
        # application are UTC, so restore UTC only at this persistence boundary.
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _iso(value: datetime | None) -> str | None:
    return _utc(value).isoformat() if value is not None else None


def _observation_hash(observation: Observation) -> tuple[str, str]:
    payload_sha256 = canonical_sha256(observation.payload)
    identity: dict[str, Any] = {
        "provider_id": str(observation.provider_id),
        "source_id": str(observation.source_id),
        "provider_entity_type": observation.provider_entity_type,
        "provider_entity_id": observation.provider_entity_id,
        "claim_key": observation.claim_key,
        "fact_type": observation.fact_type,
        "data_class": observation.data_class,
        "payload_sha256": payload_sha256,
        "source_event_at": _iso(observation.source_event_at),
        "published_at": _iso(observation.published_at),
        "publication_time_quality": observation.publication_time_quality,
        "valid_from": _iso(observation.valid_from),
        "valid_to": _iso(observation.valid_to),
        "canonical_entity_type": observation.canonical_entity_type,
        "canonical_entity_id": (
            str(observation.canonical_entity_id)
            if observation.canonical_entity_id is not None
            else None
        ),
        "supersedes_observation_id": (
            str(observation.supersedes_observation_id)
            if observation.supersedes_observation_id is not None
            else None
        ),
        "confidence": observation.confidence,
        "is_synthetic": observation.is_synthetic,
        "fixture_label": observation.fixture_label,
    }
    return canonical_sha256(identity), payload_sha256


def _eligible(
    observation: Observation,
    *,
    cutoff_at: datetime,
    effective_at: datetime,
    mode: KnowledgeMode,
) -> bool:
    cutoff = _utc(cutoff_at)
    effective = _utc(effective_at)
    if _utc(observation.valid_from) > effective:
        return False
    if observation.valid_to is not None and _utc(observation.valid_to) <= effective:
        return False
    if mode == KnowledgeMode.AS_KNOWN:
        if _utc(observation.first_observed_at) > cutoff:
            return False
        return observation.published_at is None or _utc(observation.published_at) <= cutoff
    if observation.published_at is None or _utc(observation.published_at) > cutoff:
        return False
    return PublicationTimeQuality(observation.publication_time_quality).supports_reconstruction


class SnapshotService:
    """Build immutable content-addressed cutoff manifests from eligible facts."""

    def __init__(self, session: AsyncSession, *, allow_test_fixtures: bool = False) -> None:
        self._session = session
        self._allow_test_fixtures = allow_test_fixtures

    async def create(self, request: SnapshotCreate) -> DataSnapshot:
        assert request.effective_at is not None
        rows = (
            await self._session.execute(
                select(Observation, RawSourceObject, DataProvider, DataSource)
                .join(RawSourceObject, RawSourceObject.id == Observation.raw_object_id)
                .join(DataProvider, DataProvider.id == Observation.provider_id)
                .join(DataSource, DataSource.id == Observation.source_id)
                .where(
                    DataProvider.enabled.is_(True),
                    DataProvider.admin_disabled_at.is_(None),
                    DataSource.enabled.is_(True),
                )
            )
        ).all()
        candidates: list[tuple[Observation, RawSourceObject, DataProvider]] = []
        requested_fact_types = set(request.fact_types)
        requested_sources = set(request.source_ids)
        requested_entities = set(request.canonical_entity_ids)
        for observation, raw, provider, _source in rows:
            if observation.is_synthetic and not self._allow_test_fixtures:
                continue
            if provider.environment_scope == "test" and not self._allow_test_fixtures:
                continue
            if requested_fact_types and observation.fact_type not in requested_fact_types:
                continue
            if requested_sources and observation.source_id not in requested_sources:
                continue
            if requested_entities and observation.canonical_entity_id not in requested_entities:
                continue
            if not _eligible(
                observation,
                cutoff_at=request.cutoff_at,
                effective_at=request.effective_at,
                mode=request.knowledge_mode,
            ):
                continue
            candidates.append((observation, raw, provider))

        selected = self._latest_source_revisions(candidates, request.knowledge_mode)
        selected.sort(key=self._manifest_order)
        resolution_versions = await self._resolution_versions(item[0] for item in selected)
        available_counts: dict[str, int] = {}
        for observation, _raw, _provider in selected:
            available_counts[observation.fact_type] = (
                available_counts.get(observation.fact_type, 0) + 1
            )
        required = sorted(set(request.required_fact_types))
        missing = [fact_type for fact_type in required if available_counts.get(fact_type, 0) == 0]
        completeness = {
            "required_fact_types": required,
            "available_counts": dict(sorted(available_counts.items())),
            "missing_fact_types": missing,
            "ratio": 1.0 if not required else (len(required) - len(missing)) / len(required),
            "synthetic_test_data": any(item[0].is_synthetic for item in selected),
        }
        observations_manifest = [
            {
                "ordinal": ordinal,
                "observation_id": str(observation.id),
                "observation_hash": observation.observation_hash,
                "raw_sha256": raw.sha256,
                "fact_type": observation.fact_type,
                "source_id": str(observation.source_id),
            }
            for ordinal, (observation, raw, _provider) in enumerate(selected)
        ]
        manifest: dict[str, Any] = {
            "purpose": request.purpose,
            "cutoff_at": _iso(request.cutoff_at),
            "effective_at": _iso(request.effective_at),
            "knowledge_mode": request.knowledge_mode,
            "target_match_id": (
                str(request.target_match_id) if request.target_match_id is not None else None
            ),
            "observations": observations_manifest,
            "resolution_versions": resolution_versions,
            "feature_definition_versions": dict(
                sorted(request.feature_definition_versions.items())
            ),
            "code_version": request.code_version,
            "configuration_hash": request.configuration_hash,
            "completeness": completeness,
        }
        manifest_sha256 = canonical_sha256(manifest)
        existing = await self._session.scalar(
            select(DataSnapshot).where(DataSnapshot.manifest_sha256 == manifest_sha256)
        )
        if existing is not None:
            return existing

        snapshot = DataSnapshot(
            id=uuid.uuid4(),
            purpose=request.purpose,
            cutoff_at=request.cutoff_at,
            effective_at=request.effective_at,
            knowledge_mode=request.knowledge_mode,
            target_match_id=request.target_match_id,
            feature_definition_versions=request.feature_definition_versions,
            code_version=request.code_version,
            configuration_hash=request.configuration_hash,
            completeness_report=completeness,
            manifest=manifest,
            manifest_sha256=manifest_sha256,
        )
        # Persist the parent snapshot before its items. The models declare no ORM
        # relationship(), so flush ordering is not guaranteed to insert the
        # parent first; flush explicitly to avoid violating
        # fk_data_snapshot_items_snapshot_id.
        self._session.add(snapshot)
        await self._session.flush()
        self._session.add_all(
            DataSnapshotItem(
                snapshot_id=snapshot.id,
                observation_id=observation.id,
                ordinal=ordinal,
                observation_hash=observation.observation_hash,
                raw_sha256=raw.sha256,
                resolution_versions=resolution_versions,
            )
            for ordinal, (observation, raw, _provider) in enumerate(selected)
        )
        await self._session.flush()
        return snapshot

    @staticmethod
    def _latest_source_revisions(
        candidates: Sequence[tuple[Observation, RawSourceObject, DataProvider]],
        mode: KnowledgeMode,
    ) -> list[tuple[Observation, RawSourceObject, DataProvider]]:
        revisions: dict[
            tuple[uuid.UUID, str], tuple[Observation, RawSourceObject, DataProvider]
        ] = {}
        for candidate in candidates:
            observation = candidate[0]
            key = (observation.source_id, observation.claim_key)
            current = revisions.get(key)
            if mode == KnowledgeMode.AS_KNOWN:
                sort_key = (
                    _utc(observation.first_observed_at),
                    _utc(observation.recorded_from),
                    str(observation.id),
                )
            else:
                assert observation.published_at is not None
                sort_key = (
                    _utc(observation.published_at),
                    _utc(observation.recorded_from),
                    str(observation.id),
                )
            if current is None:
                revisions[key] = candidate
                continue
            current_observation = current[0]
            if mode == KnowledgeMode.AS_KNOWN:
                current_key = (
                    _utc(current_observation.first_observed_at),
                    _utc(current_observation.recorded_from),
                    str(current_observation.id),
                )
            else:
                assert current_observation.published_at is not None
                current_key = (
                    _utc(current_observation.published_at),
                    _utc(current_observation.recorded_from),
                    str(current_observation.id),
                )
            if sort_key > current_key:
                revisions[key] = candidate
        return list(revisions.values())

    @staticmethod
    def _manifest_order(
        item: tuple[Observation, RawSourceObject, DataProvider],
    ) -> tuple[str, str, int, str, str]:
        observation, _raw, provider = item
        entity = (
            str(observation.canonical_entity_id)
            if observation.canonical_entity_id is not None
            else f"{observation.provider_entity_type}:{observation.provider_entity_id}"
        )
        return (
            observation.fact_type,
            entity,
            provider.priority,
            str(observation.source_id),
            str(observation.id),
        )

    async def _resolution_versions(
        self, observations: Iterable[Observation]
    ) -> list[dict[str, Any]]:
        materialized = list(observations)
        observation_ids = {str(item.id) for item in materialized}
        entity_ids = {item.canonical_entity_id for item in materialized if item.canonical_entity_id}
        decisions = (
            (
                await self._session.execute(
                    select(ResolutionDecision).order_by(
                        ResolutionDecision.conflict_id, ResolutionDecision.version
                    )
                )
            )
            .scalars()
            .all()
        )
        relevant = [
            decision
            for decision in decisions
            if observation_ids.intersection(decision.selected_observation_ids)
            or decision.selected_canonical_entity_id in entity_ids
        ]
        return [
            {
                "decision_id": str(decision.id),
                "conflict_id": str(decision.conflict_id),
                "version": decision.version,
                "policy": decision.policy,
                "policy_version": decision.policy_version,
            }
            for decision in relevant
        ]


class LeakageValidator:
    def __init__(
        self,
        session: AsyncSession,
        *,
        rules_version: str = LEAKAGE_RULES_VERSION,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._session = session
        self._rules_version = rules_version
        self._clock = clock or (lambda: datetime.now(UTC))

    async def validate(self, snapshot_id: uuid.UUID) -> LeakageReport:
        snapshot = await self._session.get(DataSnapshot, snapshot_id)
        if snapshot is None:
            raise LookupError("data snapshot not found")
        rows = (
            await self._session.execute(
                select(DataSnapshotItem, Observation, RawSourceObject, SourceFetch)
                .join(Observation, Observation.id == DataSnapshotItem.observation_id)
                .join(RawSourceObject, RawSourceObject.id == Observation.raw_object_id)
                .join(SourceFetch, SourceFetch.id == Observation.source_fetch_id)
                .where(DataSnapshotItem.snapshot_id == snapshot.id)
                .order_by(DataSnapshotItem.ordinal)
            )
        ).all()
        failures: list[LeakageFailure] = []
        mode = KnowledgeMode(snapshot.knowledge_mode)
        ordinals = [item.ordinal for item, _observation, _raw, _fetch in rows]
        if ordinals != list(range(len(rows))):
            failures.append(
                LeakageFailure(
                    rule="manifest.ordinal", detail="snapshot ordinals are not contiguous"
                )
            )
        if canonical_sha256(snapshot.manifest) != snapshot.manifest_sha256:
            failures.append(
                LeakageFailure(rule="manifest.hash", detail="stored manifest hash does not match")
            )

        max_published_at: datetime | None = None
        max_first_observed_at: datetime | None = None
        actual_manifest: list[dict[str, Any]] = []
        raw_hashes: list[str] = []
        for item, observation, raw, fetch in rows:
            actual_hash, actual_payload_hash = _observation_hash(observation)
            if (
                actual_payload_hash != observation.payload_sha256
                or actual_hash != observation.observation_hash
            ):
                failures.append(
                    LeakageFailure(
                        rule="input.content_hash",
                        observation_id=observation.id,
                        detail="observation content hash does not match normalized fields",
                    )
                )
            if (
                item.observation_hash != observation.observation_hash
                or item.raw_sha256 != raw.sha256
            ):
                failures.append(
                    LeakageFailure(
                        rule="manifest.item_hash",
                        observation_id=observation.id,
                        detail="snapshot item does not match immutable input hashes",
                    )
                )
            if fetch.response_sha256 != raw.sha256:
                failures.append(
                    LeakageFailure(
                        rule="raw.fetch_hash",
                        observation_id=observation.id,
                        detail="fetch and raw archive hashes differ",
                    )
                )
            if not _eligible(
                observation,
                cutoff_at=snapshot.cutoff_at,
                effective_at=snapshot.effective_at,
                mode=mode,
            ):
                failures.append(
                    LeakageFailure(
                        rule=f"temporal.{mode}",
                        observation_id=observation.id,
                        detail="input is not eligible under the snapshot cutoff policy",
                    )
                )
            if mode == KnowledgeMode.AS_KNOWN and _utc(fetch.fetched_at) > _utc(snapshot.cutoff_at):
                failures.append(
                    LeakageFailure(
                        rule="as_known.fetch_time",
                        observation_id=observation.id,
                        detail="raw evidence was fetched after cutoff",
                    )
                )
            if (
                snapshot.target_match_id is not None
                and observation.canonical_entity_type == "match"
                and observation.canonical_entity_id == snapshot.target_match_id
                and observation.data_class
                in {ObservationDataClass.OUTCOME, ObservationDataClass.POST_MATCH_EVENT}
            ):
                failures.append(
                    LeakageFailure(
                        rule="target.outcome_isolation",
                        observation_id=observation.id,
                        detail=(
                            "target-match outcome or post-match event entered a "
                            "pre-match snapshot"
                        ),
                    )
                )
            actual_manifest.append(
                {
                    "ordinal": item.ordinal,
                    "observation_id": str(observation.id),
                    "observation_hash": item.observation_hash,
                    "raw_sha256": item.raw_sha256,
                    "fact_type": observation.fact_type,
                    "source_id": str(observation.source_id),
                }
            )
            raw_hashes.append(raw.sha256)
            first = _utc(observation.first_observed_at)
            max_first_observed_at = (
                first if max_first_observed_at is None else max(max_first_observed_at, first)
            )
            if observation.published_at is not None:
                published = _utc(observation.published_at)
                max_published_at = (
                    published if max_published_at is None else max(max_published_at, published)
                )

        expected_manifest = snapshot.manifest.get("observations")
        if actual_manifest != expected_manifest:
            failures.append(
                LeakageFailure(
                    rule="manifest.membership",
                    detail="database snapshot items differ from the content-addressed manifest",
                )
            )
        evidence: dict[str, Any] = {
            "snapshot_manifest_sha256": snapshot.manifest_sha256,
            "knowledge_mode": mode,
            "cutoff_at": _iso(snapshot.cutoff_at),
            "effective_at": _iso(snapshot.effective_at),
            "observation_count": len(rows),
            "raw_sha256": sorted(set(raw_hashes)),
            "max_first_observed_at": _iso(max_first_observed_at),
            "max_published_at": _iso(max_published_at),
        }
        failure_documents = [failure.model_dump(mode="json") for failure in failures]
        validation_document = {
            "snapshot_id": str(snapshot.id),
            "snapshot_manifest_sha256": snapshot.manifest_sha256,
            "rules_version": self._rules_version,
            "failures": failure_documents,
            "evidence": evidence,
        }
        validation_sha256 = canonical_sha256(validation_document)
        passed = not failures
        pass_sha256 = (
            canonical_sha256({"validation_sha256": validation_sha256, "status": "passed"})
            if passed
            else None
        )
        validation = LeakageValidation(
            snapshot_id=snapshot.id,
            rules_version=self._rules_version,
            passed=passed,
            failures=failure_documents,
            input_evidence=evidence,
            validation_sha256=validation_sha256,
            pass_sha256=pass_sha256,
            validated_at=_utc(self._clock()),
        )
        self._session.add(validation)
        await self._session.flush()
        return LeakageReport(
            validation_id=validation.id,
            snapshot_id=snapshot.id,
            passed=passed,
            rules_version=self._rules_version,
            validation_hash=validation_sha256,
            pass_hash=pass_sha256,
            failures=tuple(failures),
            evidence=evidence,
        )
