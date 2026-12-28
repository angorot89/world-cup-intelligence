"""Versioned leakage-validation interfaces and default temporal rules."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Protocol

from .cutoff import CutoffFeatureSet, materialize_cutoff_features, record_failures


@dataclass(frozen=True, slots=True)
class LeakageViolation:
    rule_id: str
    record_id: str | None
    message: str


class LeakageRule(Protocol):
    rule_id: str
    version: str

    def evaluate(self, feature_set: CutoffFeatureSet) -> tuple[LeakageViolation, ...]: ...


@dataclass(frozen=True, slots=True)
class TemporalEligibilityRule:
    rule_id: str = "temporal-eligibility"
    version: str = "1.0.0"

    def evaluate(self, feature_set: CutoffFeatureSet) -> tuple[LeakageViolation, ...]:
        violations: list[LeakageViolation] = []
        for record in feature_set.records:
            violations.extend(
                LeakageViolation(rule_id=self.rule_id, record_id=record.record_id, message=failure)
                for failure in record_failures(
                    record,
                    feature_set.cutoff,
                    feature_set.knowledge_mode,
                )
            )
        return tuple(violations)


@dataclass(frozen=True, slots=True)
class SnapshotIntegrityRule:
    rule_id: str = "snapshot-integrity"
    version: str = "1.0.0"

    def evaluate(self, feature_set: CutoffFeatureSet) -> tuple[LeakageViolation, ...]:
        rematerialized = materialize_cutoff_features(
            feature_set.records,
            cutoff=feature_set.cutoff,
            knowledge_mode=feature_set.knowledge_mode,
        )
        violations: list[LeakageViolation] = []
        if rematerialized.records != feature_set.records:
            violations.append(
                LeakageViolation(
                    rule_id=self.rule_id,
                    record_id=None,
                    message="snapshot records are not the canonical eligible revisions",
                )
            )
        if rematerialized.fingerprint != feature_set.fingerprint:
            violations.append(
                LeakageViolation(
                    rule_id=self.rule_id,
                    record_id=None,
                    message="snapshot fingerprint does not match its manifest",
                )
            )
        return tuple(violations)


@dataclass(frozen=True, slots=True)
class LeakageValidation:
    passed: bool
    snapshot_fingerprint: str
    rule_versions: tuple[tuple[str, str], ...]
    evidence_ids: tuple[str, ...]
    violations: tuple[LeakageViolation, ...]
    validation_hash: str
    pass_hash: str | None


class LeakageValidator:
    def __init__(self, rules: tuple[LeakageRule, ...] | None = None) -> None:
        self.rules = rules or (TemporalEligibilityRule(), SnapshotIntegrityRule())
        identities = [(rule.rule_id, rule.version) for rule in self.rules]
        if not self.rules:
            raise ValueError("at least one leakage rule is required")
        if len(identities) != len(set(identities)):
            raise ValueError("leakage rule id/version pairs must be unique")

    def validate(self, feature_set: CutoffFeatureSet) -> LeakageValidation:
        violations = tuple(
            violation for rule in self.rules for violation in rule.evaluate(feature_set)
        )
        rule_versions = tuple((rule.rule_id, rule.version) for rule in self.rules)
        evidence_ids = tuple(
            sorted(
                {
                    evidence.evidence_id
                    for record in feature_set.records
                    for evidence in (record.evidence, *record.lineage)
                }
            )
        )
        manifest = {
            "evidence_ids": evidence_ids,
            "rules": rule_versions,
            "snapshot_fingerprint": feature_set.fingerprint,
            "violations": [
                {
                    "message": violation.message,
                    "record_id": violation.record_id,
                    "rule_id": violation.rule_id,
                }
                for violation in violations
            ],
        }
        canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
        validation_hash = hashlib.sha256(canonical.encode()).hexdigest()
        passed = not violations
        return LeakageValidation(
            passed=passed,
            snapshot_fingerprint=feature_set.fingerprint,
            rule_versions=rule_versions,
            evidence_ids=evidence_ids,
            violations=violations,
            validation_hash=validation_hash,
            pass_hash=validation_hash if passed else None,
        )
