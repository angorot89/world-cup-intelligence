"""Typed numerical ensemble contract and non-probabilistic confidence assessment."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from .poisson import OutcomeProbabilities, ScoreMatrix


class PredictionComponent(Protocol):
    """Contract implemented by deterministic numerical model components."""

    component_id: str
    version: str

    def predict(self, features: Mapping[str, float]) -> ScoreMatrix: ...


@dataclass(frozen=True, slots=True)
class ComponentOutput:
    component_id: str
    version: str
    score_matrix: ScoreMatrix
    weight: float

    def __post_init__(self) -> None:
        if not self.component_id or not self.version:
            raise ValueError("component id and version cannot be empty")
        if not math.isfinite(self.weight) or self.weight <= 0.0:
            raise ValueError("component weight must be finite and positive")


@dataclass(frozen=True, slots=True)
class CompletenessInput:
    """Availability facts used to compute a transparent data-quality score."""

    required_available: int
    required_total: int
    optional_available: int = 0
    optional_total: int = 0
    stale_inputs: int = 0
    conflicting_inputs: int = 0
    missing_fields: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        counts = (
            self.required_available,
            self.required_total,
            self.optional_available,
            self.optional_total,
            self.stale_inputs,
            self.conflicting_inputs,
        )
        if any(value < 0 for value in counts):
            raise ValueError("completeness counts cannot be negative")
        if self.required_total == 0:
            raise ValueError("at least one required input must be declared")
        if self.required_available > self.required_total:
            raise ValueError("required availability cannot exceed total")
        if self.optional_available > self.optional_total:
            raise ValueError("optional availability cannot exceed total")

    @property
    def score(self) -> float:
        required_score = self.required_available / self.required_total
        optional_score = (
            self.optional_available / self.optional_total if self.optional_total else 1.0
        )
        penalty = min(0.4, 0.04 * self.stale_inputs + 0.08 * self.conflicting_inputs)
        return max(0.0, min(1.0, 0.85 * required_score + 0.15 * optional_score - penalty))


class ConfidenceLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


@dataclass(frozen=True, slots=True)
class ConfidenceAssessment:
    """Data/model support label. It is deliberately not an outcome probability."""

    level: ConfidenceLevel
    reasons: tuple[str, ...]
    completeness_score: float
    component_disagreement: float
    normalized_rating_uncertainty: float
    calibration_support: float


@dataclass(frozen=True, slots=True)
class EnsemblePrediction:
    score_matrix: ScoreMatrix
    outcomes: OutcomeProbabilities
    components: tuple[ComponentOutput, ...]
    component_disagreement: float
    completeness: CompletenessInput
    confidence: ConfidenceAssessment


def _validate_unit_interval(value: float, name: str) -> None:
    if not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise ValueError(f"{name} must be finite and in [0, 1]")


def _weighted_disagreement(components: tuple[ComponentOutput, ...]) -> float:
    """Weighted mean total-variation distance from the blended 1X2 output."""

    total_weight = sum(component.weight for component in components)
    component_outcomes = tuple(component.score_matrix.outcomes() for component in components)
    blended = tuple(
        sum(
            component.weight * outcome.as_tuple()[index]
            for component, outcome in zip(components, component_outcomes, strict=True)
        )
        / total_weight
        for index in range(3)
    )
    return (
        sum(
            component.weight
            * 0.5
            * sum(abs(value - blended[index]) for index, value in enumerate(outcome.as_tuple()))
            for component, outcome in zip(components, component_outcomes, strict=True)
        )
        / total_weight
    )


def assess_confidence(
    completeness: CompletenessInput,
    *,
    component_disagreement: float,
    normalized_rating_uncertainty: float,
    calibration_support: float,
) -> ConfidenceAssessment:
    _validate_unit_interval(component_disagreement, "component_disagreement")
    _validate_unit_interval(normalized_rating_uncertainty, "normalized_rating_uncertainty")
    _validate_unit_interval(calibration_support, "calibration_support")
    support_score = (
        0.45 * completeness.score
        + 0.20 * (1.0 - component_disagreement)
        + 0.20 * (1.0 - normalized_rating_uncertainty)
        + 0.15 * calibration_support
    )
    if support_score >= 0.78:
        level = ConfidenceLevel.HIGH
    elif support_score >= 0.52:
        level = ConfidenceLevel.MEDIUM
    else:
        level = ConfidenceLevel.LOW

    reasons: list[str] = []
    if completeness.score < 0.8:
        reasons.append("incomplete or stale input coverage")
    if completeness.missing_fields:
        reasons.append("missing: " + ", ".join(sorted(completeness.missing_fields)))
    if completeness.conflicting_inputs:
        reasons.append("unresolved source conflicts")
    if component_disagreement > 0.15:
        reasons.append("model components disagree")
    if normalized_rating_uncertainty > 0.5:
        reasons.append("team ratings have elevated uncertainty")
    if calibration_support < 0.5:
        reasons.append("limited out-of-time calibration support")
    if not reasons:
        reasons.append("complete inputs and consistent calibrated components")
    return ConfidenceAssessment(
        level=level,
        reasons=tuple(reasons),
        completeness_score=completeness.score,
        component_disagreement=component_disagreement,
        normalized_rating_uncertainty=normalized_rating_uncertainty,
        calibration_support=calibration_support,
    )


def blend_components(
    components: tuple[ComponentOutput, ...],
    completeness: CompletenessInput,
    *,
    normalized_rating_uncertainty: float,
    calibration_support: float,
) -> EnsemblePrediction:
    """Linearly pool component score matrices and assess confidence."""

    if not components:
        raise ValueError("at least one component is required")
    dimension = len(components[0].score_matrix.probabilities)
    if any(len(component.score_matrix.probabilities) != dimension for component in components):
        raise ValueError("all component matrices must use the same goal cap")
    identities = {(component.component_id, component.version) for component in components}
    if len(identities) != len(components):
        raise ValueError("component id/version pairs must be unique")
    total_weight = sum(component.weight for component in components)
    probabilities = tuple(
        tuple(
            sum(
                component.weight * component.score_matrix.probabilities[home][away]
                for component in components
            )
            / total_weight
            for away in range(dimension)
        )
        for home in range(dimension)
    )
    home_rate = (
        sum(component.weight * component.score_matrix.home_rate for component in components)
        / total_weight
    )
    away_rate = (
        sum(component.weight * component.score_matrix.away_rate for component in components)
        / total_weight
    )
    captured_mass = (
        sum(component.weight * component.score_matrix.captured_mass for component in components)
        / total_weight
    )
    matrix = ScoreMatrix(
        probabilities=probabilities,
        home_rate=home_rate,
        away_rate=away_rate,
        captured_mass=captured_mass,
        model="linear-pool",
    )
    disagreement = _weighted_disagreement(components)
    confidence = assess_confidence(
        completeness,
        component_disagreement=disagreement,
        normalized_rating_uncertainty=normalized_rating_uncertainty,
        calibration_support=calibration_support,
    )
    return EnsemblePrediction(
        score_matrix=matrix,
        outcomes=matrix.outcomes(),
        components=components,
        component_disagreement=disagreement,
        completeness=completeness,
        confidence=confidence,
    )
