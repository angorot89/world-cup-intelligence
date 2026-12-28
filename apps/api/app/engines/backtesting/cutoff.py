"""Cutoff-enforced feature records for blind historical reconstruction."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Protocol

type FeatureValue = bool | int | float | str | None


def require_aware(value: datetime, name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(UTC)


class KnowledgeMode(StrEnum):
    AS_KNOWN = "as-known"
    RECONSTRUCTED = "reconstructed"


class InformationClass(StrEnum):
    PRE_MATCH = "pre-match"
    OUTCOME = "outcome"
    POST_MATCH_EVENT = "post-match-event"


@dataclass(frozen=True, slots=True)
class InputEvidence:
    evidence_id: str
    source_event_at: datetime
    published_at: datetime | None
    first_observed_at: datetime
    ingested_at: datetime
    publication_time_reliable: bool = False
    publication_evidence_id: str | None = None
    information_class: InformationClass = InformationClass.PRE_MATCH

    def __post_init__(self) -> None:
        if not self.evidence_id:
            raise ValueError("evidence_id cannot be empty")
        require_aware(self.source_event_at, "source_event_at")
        require_aware(self.first_observed_at, "first_observed_at")
        require_aware(self.ingested_at, "ingested_at")
        if self.published_at is not None:
            require_aware(self.published_at, "published_at")
        if self.first_observed_at > self.ingested_at:
            raise ValueError("first observation cannot be after ingestion")
        if self.publication_time_reliable and (
            self.published_at is None or not self.publication_evidence_id
        ):
            raise ValueError("reliable publication time requires a timestamp and evidence id")


@dataclass(frozen=True, slots=True)
class FeatureRecord:
    record_id: str
    entity_id: str
    feature_name: str
    feature_version: str
    value: FeatureValue
    evidence: InputEvidence
    valid_from: datetime
    valid_to: datetime | None = None
    lineage: tuple[InputEvidence, ...] = ()

    def __post_init__(self) -> None:
        if not all((self.record_id, self.entity_id, self.feature_name, self.feature_version)):
            raise ValueError("feature identifiers and version cannot be empty")
        valid_from = require_aware(self.valid_from, "valid_from")
        if self.valid_to is not None:
            valid_to = require_aware(self.valid_to, "valid_to")
            if valid_to <= valid_from:
                raise ValueError("valid_to must be later than valid_from")
        if isinstance(self.value, float) and not math.isfinite(self.value):
            raise ValueError("floating-point feature values must be finite")
        lineage_ids = [item.evidence_id for item in self.lineage]
        if len(lineage_ids) != len(set(lineage_ids)):
            raise ValueError("lineage evidence ids must be unique")

    @property
    def key(self) -> tuple[str, str]:
        return (self.entity_id, self.feature_name)


@dataclass(frozen=True, slots=True)
class CutoffFeatureSet:
    cutoff: datetime
    knowledge_mode: KnowledgeMode
    records: tuple[FeatureRecord, ...]
    fingerprint: str
    max_input_published_at: datetime | None
    max_input_observed_at: datetime | None

    def __post_init__(self) -> None:
        require_aware(self.cutoff, "cutoff")
        if not self.fingerprint:
            raise ValueError("fingerprint cannot be empty")

    def values(self) -> dict[tuple[str, str], FeatureValue]:
        return {record.key: record.value for record in self.records}


class CutoffFeatureRepository(Protocol):
    """Persistence boundary: implementations must return a cutoff feature set."""

    def get_features(
        self,
        *,
        entity_ids: tuple[str, ...],
        cutoff: datetime,
        knowledge_mode: KnowledgeMode,
    ) -> CutoffFeatureSet: ...


def evidence_failures(
    evidence: InputEvidence,
    cutoff: datetime,
    knowledge_mode: KnowledgeMode,
) -> tuple[str, ...]:
    cutoff_utc = require_aware(cutoff, "cutoff")
    failures: list[str] = []
    if evidence.information_class is not InformationClass.PRE_MATCH:
        failures.append(f"prohibited information class: {evidence.information_class.value}")
    if require_aware(evidence.source_event_at, "source_event_at") > cutoff_utc:
        failures.append("source event is after cutoff")

    first_observed = require_aware(evidence.first_observed_at, "first_observed_at")
    ingested = require_aware(evidence.ingested_at, "ingested_at")
    published = (
        require_aware(evidence.published_at, "published_at")
        if evidence.published_at is not None
        else None
    )
    known_by_cutoff = (
        first_observed <= cutoff_utc
        and ingested <= cutoff_utc
        and (published is None or published <= cutoff_utc)
    )
    if knowledge_mode is KnowledgeMode.AS_KNOWN:
        if first_observed > cutoff_utc:
            failures.append("first observation is after cutoff")
        if ingested > cutoff_utc:
            failures.append("ingestion is after cutoff")
        if published is not None and published > cutoff_utc:
            failures.append("publication is after cutoff")
    elif not known_by_cutoff:
        if published is None:
            failures.append("reconstruction lacks publication timestamp")
        elif published > cutoff_utc:
            failures.append("publication is after cutoff")
        if not evidence.publication_time_reliable or not evidence.publication_evidence_id:
            failures.append("reconstruction lacks reliable publication evidence")
    return tuple(failures)


def record_failures(
    record: FeatureRecord,
    cutoff: datetime,
    knowledge_mode: KnowledgeMode,
) -> tuple[str, ...]:
    cutoff_utc = require_aware(cutoff, "cutoff")
    failures = list(evidence_failures(record.evidence, cutoff_utc, knowledge_mode))
    if require_aware(record.valid_from, "valid_from") > cutoff_utc:
        failures.append("feature validity starts after cutoff")
    if record.valid_to is not None and require_aware(record.valid_to, "valid_to") <= cutoff_utc:
        failures.append("feature validity ended at or before cutoff")
    for evidence in record.lineage:
        failures.extend(
            f"lineage {evidence.evidence_id}: {failure}"
            for failure in evidence_failures(evidence, cutoff_utc, knowledge_mode)
        )
    return tuple(failures)


def is_record_eligible(
    record: FeatureRecord,
    cutoff: datetime,
    knowledge_mode: KnowledgeMode,
) -> bool:
    return not record_failures(record, cutoff, knowledge_mode)


def _selection_time(record: FeatureRecord, mode: KnowledgeMode) -> datetime:
    evidence = record.evidence
    if mode is KnowledgeMode.RECONSTRUCTED and evidence.published_at is not None:
        return require_aware(evidence.published_at, "published_at")
    return require_aware(evidence.ingested_at, "ingested_at")


def _fingerprint(cutoff: datetime, mode: KnowledgeMode, records: tuple[FeatureRecord, ...]) -> str:
    manifest = {
        "cutoff": require_aware(cutoff, "cutoff").isoformat(),
        "knowledge_mode": mode.value,
        "records": [
            {
                "entity_id": record.entity_id,
                "evidence_id": record.evidence.evidence_id,
                "feature_name": record.feature_name,
                "feature_version": record.feature_version,
                "lineage": sorted(item.evidence_id for item in record.lineage),
                "record_id": record.record_id,
                "value": record.value,
            }
            for record in records
        ],
    }
    canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


def materialize_cutoff_features(
    records: tuple[FeatureRecord, ...],
    *,
    cutoff: datetime,
    knowledge_mode: KnowledgeMode,
) -> CutoffFeatureSet:
    """Filter prohibited/future records and choose one eligible revision per key."""

    cutoff_utc = require_aware(cutoff, "cutoff")
    record_ids = [record.record_id for record in records]
    if len(record_ids) != len(set(record_ids)):
        raise ValueError("record ids must be unique")
    selected: dict[tuple[str, str], FeatureRecord] = {}
    for record in records:
        if not is_record_eligible(record, cutoff_utc, knowledge_mode):
            continue
        previous = selected.get(record.key)
        if previous is None or (_selection_time(record, knowledge_mode), record.record_id) > (
            _selection_time(previous, knowledge_mode),
            previous.record_id,
        ):
            selected[record.key] = record

    ordered = tuple(selected[key] for key in sorted(selected))
    published_times = tuple(
        require_aware(record.evidence.published_at, "published_at")
        for record in ordered
        if record.evidence.published_at is not None
    )
    observed_times = tuple(
        require_aware(record.evidence.first_observed_at, "first_observed_at") for record in ordered
    )
    return CutoffFeatureSet(
        cutoff=cutoff_utc,
        knowledge_mode=knowledge_mode,
        records=ordered,
        fingerprint=_fingerprint(cutoff_utc, knowledge_mode, ordered),
        max_input_published_at=max(published_times, default=None),
        max_input_observed_at=max(observed_times, default=None),
    )
