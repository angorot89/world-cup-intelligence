from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta, timezone

from app.engines.backtesting.cutoff import (
    CutoffFeatureSet,
    FeatureRecord,
    InformationClass,
    InputEvidence,
    KnowledgeMode,
    is_record_eligible,
    materialize_cutoff_features,
)
from app.engines.backtesting.leakage import (
    LeakageValidation,
    LeakageValidator,
    LeakageViolation,
)

CUTOFF = datetime(2022, 11, 20, 12, tzinfo=UTC)


def evidence(
    evidence_id: str,
    *,
    source_offset: timedelta = timedelta(days=-2),
    published_offset: timedelta | None = timedelta(days=-1),
    observed_offset: timedelta = timedelta(hours=-12),
    ingested_offset: timedelta = timedelta(hours=-11),
    reliable: bool = True,
    information_class: InformationClass = InformationClass.PRE_MATCH,
) -> InputEvidence:
    published_at = None if published_offset is None else CUTOFF + published_offset
    return InputEvidence(
        evidence_id=evidence_id,
        source_event_at=CUTOFF + source_offset,
        published_at=published_at,
        first_observed_at=CUTOFF + observed_offset,
        ingested_at=CUTOFF + ingested_offset,
        publication_time_reliable=reliable and published_at is not None,
        publication_evidence_id=f"proof-{evidence_id}" if reliable and published_at else None,
        information_class=information_class,
    )


def feature(
    record_id: str,
    *,
    value: float = 1.0,
    feature_name: str = "elo",
    input_evidence: InputEvidence | None = None,
    lineage: tuple[InputEvidence, ...] = (),
) -> FeatureRecord:
    return FeatureRecord(
        record_id=record_id,
        entity_id="team-a",
        feature_name=feature_name,
        feature_version="1",
        value=value,
        evidence=input_evidence or evidence(f"e-{record_id}"),
        valid_from=CUTOFF - timedelta(days=30),
        lineage=lineage,
    )


def test_poisoned_future_revision_does_not_change_snapshot() -> None:
    known = feature("known", value=1520.0)
    poisoned = feature(
        "future",
        value=9999.0,
        input_evidence=evidence(
            "future-evidence",
            source_offset=timedelta(days=1),
            published_offset=timedelta(days=1),
            observed_offset=timedelta(days=1),
            ingested_offset=timedelta(days=1, minutes=1),
        ),
    )
    baseline = materialize_cutoff_features(
        (known,), cutoff=CUTOFF, knowledge_mode=KnowledgeMode.AS_KNOWN
    )
    attacked = materialize_cutoff_features(
        (known, poisoned), cutoff=CUTOFF, knowledge_mode=KnowledgeMode.AS_KNOWN
    )

    assert attacked.records == baseline.records
    assert attacked.fingerprint == baseline.fingerprint
    assert attacked.values()[("team-a", "elo")] == 1520.0


def test_cutoff_equality_is_eligible_but_valid_to_is_exclusive() -> None:
    at_cutoff = evidence(
        "equal",
        source_offset=timedelta(0),
        published_offset=timedelta(0),
        observed_offset=timedelta(0),
        ingested_offset=timedelta(0),
    )
    eligible = feature("equal", input_evidence=at_cutoff)
    expired = replace(eligible, record_id="expired", valid_to=CUTOFF)

    assert is_record_eligible(eligible, CUTOFF, KnowledgeMode.AS_KNOWN)
    assert not is_record_eligible(expired, CUTOFF, KnowledgeMode.AS_KNOWN)


def test_reconstruction_allows_later_ingestion_only_with_durable_publication_evidence() -> None:
    reconstructed_evidence = evidence(
        "late-ingestion",
        observed_offset=timedelta(days=5),
        ingested_offset=timedelta(days=5, minutes=1),
        published_offset=timedelta(days=-3),
        reliable=True,
    )
    reconstructed = feature("reconstructed", input_evidence=reconstructed_evidence)
    unreliable = feature(
        "unreliable",
        input_evidence=replace(
            reconstructed_evidence,
            evidence_id="unreliable",
            publication_time_reliable=False,
            publication_evidence_id=None,
        ),
    )

    assert not is_record_eligible(reconstructed, CUTOFF, KnowledgeMode.AS_KNOWN)
    assert is_record_eligible(reconstructed, CUTOFF, KnowledgeMode.RECONSTRUCTED)
    assert not is_record_eligible(unreliable, CUTOFF, KnowledgeMode.RECONSTRUCTED)


def test_missing_publication_is_allowed_only_when_system_demonstrably_knew_record() -> None:
    known_without_publication = feature(
        "missing-publication",
        input_evidence=evidence("missing-pub", published_offset=None, reliable=False),
    )
    assert is_record_eligible(known_without_publication, CUTOFF, KnowledgeMode.AS_KNOWN)
    assert is_record_eligible(known_without_publication, CUTOFF, KnowledgeMode.RECONSTRUCTED)

    observed_late = replace(
        known_without_publication.evidence,
        evidence_id="missing-late",
        first_observed_at=CUTOFF + timedelta(days=1),
        ingested_at=CUTOFF + timedelta(days=1, minutes=1),
    )
    assert not is_record_eligible(
        replace(known_without_publication, record_id="late", evidence=observed_late),
        CUTOFF,
        KnowledgeMode.RECONSTRUCTED,
    )


def test_outcomes_postmatch_data_and_future_lineage_are_excluded() -> None:
    outcome = feature(
        "outcome",
        input_evidence=evidence("outcome-e", information_class=InformationClass.OUTCOME),
    )
    future_lineage = evidence(
        "future-lineage",
        source_offset=timedelta(hours=2),
        published_offset=timedelta(hours=2),
        observed_offset=timedelta(hours=2),
        ingested_offset=timedelta(hours=3),
    )
    derived = feature("derived", feature_name="form", lineage=(future_lineage,))
    selected = materialize_cutoff_features(
        (outcome, derived), cutoff=CUTOFF, knowledge_mode=KnowledgeMode.AS_KNOWN
    )
    assert selected.records == ()


def test_latest_eligible_revision_is_selected_deterministically() -> None:
    older = feature("a", value=1.0)
    newer = feature(
        "b",
        value=2.0,
        input_evidence=evidence(
            "newer",
            observed_offset=timedelta(hours=-2),
            ingested_offset=timedelta(hours=-1),
        ),
    )
    selected = materialize_cutoff_features(
        (newer, older), cutoff=CUTOFF, knowledge_mode=KnowledgeMode.AS_KNOWN
    )
    assert selected.records == (newer,)


def test_equivalent_timezone_cutoffs_create_same_fingerprint() -> None:
    record = feature("timezone")
    plus_eight = CUTOFF.astimezone(timezone(timedelta(hours=8)))
    utc_snapshot = materialize_cutoff_features(
        (record,), cutoff=CUTOFF, knowledge_mode=KnowledgeMode.AS_KNOWN
    )
    shifted_snapshot = materialize_cutoff_features(
        (record,), cutoff=plus_eight, knowledge_mode=KnowledgeMode.AS_KNOWN
    )
    assert shifted_snapshot.fingerprint == utc_snapshot.fingerprint


def test_default_leakage_validation_records_rules_evidence_and_stable_pass_hash() -> None:
    snapshot = materialize_cutoff_features(
        (feature("valid"),), cutoff=CUTOFF, knowledge_mode=KnowledgeMode.AS_KNOWN
    )
    validator = LeakageValidator()
    first = validator.validate(snapshot)
    second = validator.validate(snapshot)

    assert first == second
    assert first.passed
    assert first.pass_hash == first.validation_hash
    assert first.evidence_ids == ("e-valid",)
    assert first.rule_versions == (
        ("temporal-eligibility", "1.0.0"),
        ("snapshot-integrity", "1.0.0"),
    )


def test_forged_future_snapshot_fails_temporal_and_integrity_rules() -> None:
    valid = materialize_cutoff_features(
        (feature("valid"),), cutoff=CUTOFF, knowledge_mode=KnowledgeMode.AS_KNOWN
    )
    future = feature(
        "future",
        input_evidence=evidence(
            "future",
            source_offset=timedelta(days=1),
            published_offset=timedelta(days=1),
            observed_offset=timedelta(days=1),
            ingested_offset=timedelta(days=1, minutes=1),
        ),
    )
    forged = CutoffFeatureSet(
        cutoff=CUTOFF,
        knowledge_mode=KnowledgeMode.AS_KNOWN,
        records=(future,),
        fingerprint=valid.fingerprint,
        max_input_published_at=future.evidence.published_at,
        max_input_observed_at=future.evidence.first_observed_at,
    )
    report = LeakageValidator().validate(forged)

    assert not report.passed
    assert report.pass_hash is None
    assert {violation.rule_id for violation in report.violations} == {
        "temporal-eligibility",
        "snapshot-integrity",
    }


@dataclass(frozen=True)
class AlwaysFailRule:
    rule_id: str = "custom"
    version: str = "2"

    def evaluate(self, feature_set: CutoffFeatureSet) -> tuple[LeakageViolation, ...]:
        return (LeakageViolation(self.rule_id, None, feature_set.fingerprint),)


def test_custom_leakage_rule_contract_is_supported() -> None:
    snapshot = materialize_cutoff_features(
        (feature("valid"),), cutoff=CUTOFF, knowledge_mode=KnowledgeMode.AS_KNOWN
    )
    report: LeakageValidation = LeakageValidator((AlwaysFailRule(),)).validate(snapshot)
    assert not report.passed
    assert report.rule_versions == (("custom", "2"),)
