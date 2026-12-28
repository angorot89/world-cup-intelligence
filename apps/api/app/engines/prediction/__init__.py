"""Deterministic statistical prediction engines."""

from .elo import DynamicElo, EloConfig, EloMatch, EloMatchUpdate, RatingSnapshot
from .ensemble import (
    CompletenessInput,
    ComponentOutput,
    ConfidenceAssessment,
    ConfidenceLevel,
    EnsemblePrediction,
    PredictionComponent,
    assess_confidence,
    blend_components,
)
from .monte_carlo import (
    ENGINE_VERSION,
    MonteCarloResult,
    ProbabilityEstimate,
    simulate_score_matrix,
    wilson_interval,
)
from .poisson import (
    DixonColesModel,
    IndependentPoissonModel,
    MatchProbabilitySummary,
    OutcomeProbabilities,
    ScoreMatrix,
    TotalsProbabilities,
    build_score_matrix,
    dixon_coles_tau,
    poisson_probabilities,
)

__all__ = [
    "ENGINE_VERSION",
    "ComponentOutput",
    "CompletenessInput",
    "ConfidenceAssessment",
    "ConfidenceLevel",
    "DixonColesModel",
    "DynamicElo",
    "EloConfig",
    "EloMatch",
    "EloMatchUpdate",
    "EnsemblePrediction",
    "IndependentPoissonModel",
    "MatchProbabilitySummary",
    "MonteCarloResult",
    "OutcomeProbabilities",
    "PredictionComponent",
    "ProbabilityEstimate",
    "RatingSnapshot",
    "ScoreMatrix",
    "TotalsProbabilities",
    "assess_confidence",
    "blend_components",
    "build_score_matrix",
    "dixon_coles_tau",
    "poisson_probabilities",
    "simulate_score_matrix",
    "wilson_interval",
]
