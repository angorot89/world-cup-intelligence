from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field, model_validator

from app.schemas.common import APIModel
from app.schemas.provenance import KnowledgeMode


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class TeamSummary(APIModel):
    id: uuid.UUID
    name: str
    short_name: str | None = None
    fifa_code: str | None = None
    confederation: str | None = None


class TournamentSummary(APIModel):
    id: uuid.UUID
    name: str
    edition: str
    status: str
    start_at: datetime | None
    end_at: datetime | None


class TournamentList(APIModel):
    items: list[TournamentSummary]
    total: int
    page: int
    page_size: int


class MatchScore(APIModel):
    score_a_final: int
    score_b_final: int
    score_a_90: int | None = None
    score_b_90: int | None = None
    score_a_extra_time: int | None = None
    score_b_extra_time: int | None = None
    score_a_penalties: int | None = None
    score_b_penalties: int | None = None
    provider_result_type: int | None = None
    confirmed_at: datetime


class MatchSummary(APIModel):
    id: uuid.UUID
    tournament_id: uuid.UUID
    stage_id: uuid.UUID
    group_id: uuid.UUID | None
    kickoff_at: datetime
    status: str
    round_label: str | None
    neutral_venue: bool
    team_a: TeamSummary | None
    team_b: TeamSummary | None
    source_slot_a: str | None = None
    source_slot_b: str | None = None
    score: MatchScore | None = None


class MatchDetail(MatchSummary):
    tournament: TournamentSummary
    stage_code: str
    stage_name: str
    group_code: str | None = None
    venue_name: str | None = None
    venue_city: str | None = None


class MatchList(APIModel):
    items: list[MatchSummary]
    total: int
    page: int
    page_size: int


class SourceReference(APIModel):
    observation_id: uuid.UUID
    provider_key: str
    provider_name: str
    source_name: str
    fact_type: str
    published_at: datetime | None
    first_observed_at: datetime
    fetched_at: datetime
    confidence: float
    attribution: str | None
    raw_sha256: str


class MatchSources(APIModel):
    match_id: uuid.UUID
    items: list[SourceReference]
    total: int


class CoverageGap(APIModel):
    code: str
    detail: str
    required_fact_types: list[str] = Field(default_factory=list)


class MatchFactEvidence(APIModel):
    observation_id: uuid.UUID
    fact_type: str
    data_class: str
    payload: dict[str, Any]
    source: SourceReference
    is_synthetic: bool


class MatchLineups(APIModel):
    match_id: uuid.UUID
    items: list[MatchFactEvidence]
    total: int
    coverage_gaps: list[CoverageGap]


class MatchAvailability(APIModel):
    match_id: uuid.UUID
    items: list[MatchFactEvidence]
    total: int
    coverage_gaps: list[CoverageGap]


class HeadToHeadMatch(APIModel):
    id: uuid.UUID
    observation_id: uuid.UUID
    played_at: datetime
    result_available_at: datetime
    team_a_id: uuid.UUID | None
    team_b_id: uuid.UUID | None
    team_a_name: str
    team_b_name: str
    score_a: int = Field(ge=0)
    score_b: int = Field(ge=0)
    competition: str
    city: str | None
    country: str | None
    neutral_venue: bool


class HeadToHeadRead(APIModel):
    match_id: uuid.UUID
    team_a_id: uuid.UUID | None
    team_b_id: uuid.UUID | None
    cutoff_at: datetime
    items: list[HeadToHeadMatch]
    total: int
    coverage_gaps: list[CoverageGap]


class ScorelineProbability(APIModel):
    score_a: int = Field(ge=0)
    score_b: int = Field(ge=0)
    probability: float = Field(ge=0, le=1)


class ProbabilityTriple(APIModel):
    win_a: float = Field(ge=0, le=1)
    draw: float = Field(ge=0, le=1)
    win_b: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def probabilities_sum_to_one(self) -> ProbabilityTriple:
        if abs((self.win_a + self.draw + self.win_b) - 1.0) > 1e-6:
            raise ValueError("outcome probabilities must sum to one")
        return self


class AggregatePrediction(APIModel):
    prediction_id: uuid.UUID
    probabilities: ProbabilityTriple
    expected_goals_a: float = Field(ge=0)
    expected_goals_b: float = Field(ge=0)
    confidence: str


class PredictionRead(APIModel):
    id: uuid.UUID
    match_id: uuid.UUID
    data_snapshot_id: uuid.UUID
    feature_snapshot_id: uuid.UUID
    model_version_id: uuid.UUID
    leakage_validation_id: uuid.UUID
    cutoff_at: datetime
    knowledge_mode: str
    seed: int
    probabilities: ProbabilityTriple
    qualify_a: float | None = Field(default=None, ge=0, le=1)
    qualify_b: float | None = Field(default=None, ge=0, le=1)
    expected_goals_a: float = Field(ge=0)
    expected_goals_b: float = Field(ge=0)
    both_teams_score: float = Field(ge=0, le=1)
    over_2_5: float = Field(ge=0, le=1)
    clean_sheet_a: float = Field(ge=0, le=1)
    clean_sheet_b: float = Field(ge=0, le=1)
    scoreline_distribution: list[ScorelineProbability]
    component_outputs: list[dict[str, Any]]
    confidence: str
    data_completeness: float = Field(ge=0, le=1)
    model_disagreement: float = Field(ge=0, le=1)
    coverage_gaps: list[dict[str, Any]]
    explanation: str
    configuration_sha256: str
    code_revision: str
    locked_at: datetime
    created_at: datetime
    publication_revision: int | None = None
    published_at: datetime | None = None


class PredictionList(APIModel):
    items: list[PredictionRead]
    total: int
    page: int
    page_size: int


class PredictionCreate(APIModel):
    feature_snapshot_id: uuid.UUID
    model_version_id: uuid.UUID
    seed: int = Field(default=2026, ge=0, le=2_147_483_647)
    publish: bool = False
    publication_reason: str = Field(
        default="Initial model publication", min_length=3, max_length=1000
    )


class PredictionPrepareCreate(APIModel):
    cutoff_at: datetime
    knowledge_mode: KnowledgeMode = KnowledgeMode.AS_KNOWN
    seed: int = Field(default=2026, ge=0, le=2_147_483_647)
    publish: bool = False
    publication_reason: str = Field(
        default="Prepared baseline publication", min_length=3, max_length=1000
    )


class GroupStandingRead(APIModel):
    team: TeamSummary
    position: int
    played: int
    won: int
    drawn: int
    lost: int
    goals_for: int
    goals_against: int
    goal_difference: int
    points: int
    as_of: datetime
    tiebreak_detail: dict[str, Any]


class TournamentGroupRead(APIModel):
    id: uuid.UUID
    code: str
    name: str
    teams: list[TeamSummary]
    standings: list[GroupStandingRead]


class TournamentGroups(APIModel):
    tournament_id: uuid.UUID
    items: list[TournamentGroupRead]
    total: int


class BracketSlotRead(APIModel):
    side: str
    source_slot: str
    resolved_team: TeamSummary | None
    resolved_at: datetime | None


class BracketMatchRead(APIModel):
    match: MatchSummary
    slots: list[BracketSlotRead]


class TournamentBracket(APIModel):
    tournament_id: uuid.UUID
    rounds: dict[str, list[BracketMatchRead]]


class TournamentState(APIModel):
    tournament: TournamentSummary
    matches: list[MatchSummary]
    groups: list[TournamentGroupRead]
    bracket: TournamentBracket
    completed_matches: int
    total_matches: int
    as_of: datetime


class TeamAdvancementRead(APIModel):
    team: TeamSummary
    round_of_32: float = Field(ge=0, le=1)
    round_of_16: float = Field(ge=0, le=1)
    quarterfinal: float = Field(ge=0, le=1)
    semifinal: float = Field(ge=0, le=1)
    final: float = Field(ge=0, le=1)
    third_place: float = Field(ge=0, le=1)
    champion: float = Field(ge=0, le=1)
    group_position_probabilities: dict[str, float]


class TournamentProbabilities(APIModel):
    tournament_id: uuid.UUID
    simulation_id: uuid.UUID
    seed: int
    iterations: int
    state_snapshot_sha256: str
    created_at: datetime
    teams: list[TeamAdvancementRead]


class Coordinate(APIModel):
    x: float
    y: float


class SimulationPlayerState(APIModel):
    player_id: str
    team_id: str
    shirt_number: int
    role: str
    position: Coordinate
    fatigue: float = Field(ge=0, le=1)
    yellow_cards: int = Field(ge=0)


class SimulationEventRead(APIModel):
    id: uuid.UUID
    sequence: int
    event_key: str
    match_second: int
    event_type: str
    acting_team_key: str | None
    acting_player_key: str | None
    secondary_player_key: str | None
    start: Coordinate | None
    end: Coordinate | None
    ball_start: Coordinate | None
    ball_end: Coordinate | None
    duration_ms: int
    outcome: str
    xg: float | None
    score_a: int
    score_b: int
    commentary_token: str | None
    importance: str
    player_states: list[SimulationPlayerState]


class SimulationStatisticsRead(APIModel):
    team_key: str
    statistics: dict[str, Any]


class SimulationCreate(APIModel):
    match_id: uuid.UUID
    prediction_id: uuid.UUID | None = None
    mode: str = Field(default="natural", pattern=r"^[a-z][a-z0-9_-]{1,31}$")
    seed: int = Field(default=2026, ge=0, le=2_147_483_647)
    iterations: int = Field(default=1, ge=1, le=250_000)


class MatchDetailedSimulationCreate(APIModel):
    prediction_id: uuid.UUID | None = None
    mode: str = Field(default="natural", pattern=r"^(natural|representative|upset|custom)$")
    seed: int = Field(default=2026, ge=0, le=2_147_483_647)


class MatchMonteCarloCreate(APIModel):
    prediction_id: uuid.UUID | None = None
    seed: int = Field(default=2026, ge=0, le=2_147_483_647)
    iterations: int = Field(default=50_000, ge=100, le=250_000)
    knockout_draw_win_a: float | None = Field(default=None, ge=0, le=1)


class TournamentSimulationCreate(APIModel):
    seed: int = Field(default=2026, ge=0, le=2_147_483_647)
    iterations: int = Field(default=10_000, ge=10_000, le=1_000_000)


class SimulationRead(APIModel):
    id: uuid.UUID
    match_id: uuid.UUID | None
    tournament_id: uuid.UUID | None
    prediction_id: uuid.UUID | None
    run_type: str
    mode: str
    seed: int
    iterations: int
    engine_version: str
    status: str
    score_a: int | None
    score_b: int | None
    events: list[SimulationEventRead]
    statistics: list[SimulationStatisticsRead]
    aggregate_prediction: AggregatePrediction | None
    result: dict[str, Any] | None
    error_detail: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class JobAccepted(APIModel):
    job_id: uuid.UUID
    status: str = "queued"
    status_url: str
    stream_url: str | None = None


class BacktestCandidate(APIModel):
    """A deliberately result-free historical match representation."""

    id: uuid.UUID
    tournament_id: uuid.UUID
    kickoff_at: datetime
    round_label: str | None
    team_a: TeamSummary | None
    team_b: TeamSummary | None
    prediction_available: bool


class BacktestCandidateList(APIModel):
    items: list[BacktestCandidate]
    total: int
    page: int
    page_size: int


class BacktestCreate(APIModel):
    match_id: uuid.UUID
    prediction_id: uuid.UUID | None = None
    cutoff_at: datetime | None = None
    knowledge_mode: KnowledgeMode = KnowledgeMode.RECONSTRUCTED
    seed: int = Field(default=2026, ge=0, le=2_147_483_647)


class BacktestRead(APIModel):
    id: uuid.UUID
    match_id: uuid.UUID
    prediction: PredictionRead
    leakage_validation_id: uuid.UUID
    cutoff_at: datetime
    knowledge_mode: str
    state: str
    created_at: datetime
    revealed_at: datetime | None


class BacktestList(APIModel):
    items: list[BacktestRead]
    total: int
    page: int
    page_size: int


class EvaluationRead(APIModel):
    backtest_id: uuid.UUID
    official_result_id: uuid.UUID
    metrics: dict[str, Any]
    evaluated_at: datetime


class MetricsSummary(APIModel):
    count: int
    brier: float | None
    log_loss: float | None
    ranked_probability: float | None


class CalibrationBucketRead(APIModel):
    outcome: str
    lower_bound: float
    upper_bound: float
    count: int
    mean_predicted: float | None
    observed_frequency: float | None
    absolute_gap: float | None


class CalibrationRead(APIModel):
    count: int
    bins: int
    items: list[CalibrationBucketRead]


class ProviderRead(APIModel):
    id: uuid.UUID
    key: str
    display_name: str
    kind: str
    priority: int
    environment_scope: str
    enabled: bool
    capabilities: dict[str, Any]
    license_name: str
    license_url: str | None
    attribution: str | None
    adapter_version: str
    admin_disabled_at: datetime | None
    admin_disabled_reason: str | None
    latest_health_status: str | None = None
    latest_health_checked_at: datetime | None = None


class ProviderList(APIModel):
    items: list[ProviderRead]
    total: int
    page: int
    page_size: int


class SourceHealthRead(APIModel):
    id: uuid.UUID
    provider_id: uuid.UUID
    source_id: uuid.UUID | None
    status: str
    checked_at: datetime
    latency_ms: int
    status_code: int | None
    message: str | None
    consecutive_failures: int


class SourceHealthList(APIModel):
    items: list[SourceHealthRead]
    total: int
    page: int
    page_size: int


class ProviderSyncRequest(APIModel):
    source_key: str | None = Field(default=None, min_length=1, max_length=120)


class IngestionSyncRequest(ProviderSyncRequest):
    provider_id: uuid.UUID


class DataConflictRead(APIModel):
    id: uuid.UUID
    provider_id: uuid.UUID
    source_id: uuid.UUID | None
    entity_type: str
    external_entity_id: str
    fact_type: str | None
    competing_claims: list[dict[str, Any]]
    status: str
    detected_at: datetime
    resolved_at: datetime | None


class DataConflictList(APIModel):
    items: list[DataConflictRead]
    total: int
    page: int
    page_size: int


class DataConflictResolutionCreate(APIModel):
    status: str = Field(pattern=r"^(resolved|dismissed)$")
    policy: str = Field(min_length=2, max_length=120)
    policy_version: str = Field(min_length=1, max_length=80)
    selected_observation_ids: list[uuid.UUID] = Field(default_factory=list, max_length=100)
    reason: str = Field(min_length=3, max_length=1000)


class ResolutionDecisionRead(APIModel):
    id: uuid.UUID
    conflict_id: uuid.UUID
    version: int
    policy: str
    policy_version: str
    selected_observation_ids: list[uuid.UUID]
    actor_user_id: uuid.UUID | None
    reason: str
    decided_at: datetime
    conflict_status: str


class ModelVersionCreate(APIModel):
    name: str = Field(min_length=2, max_length=160)
    version: str = Field(min_length=1, max_length=80)
    engine_type: str = Field(min_length=2, max_length=80, pattern=r"^[a-z0-9._-]+$")
    status: str = Field(default="draft", pattern=r"^(draft|validated)$")
    training_cutoff_at: datetime | None = None
    configuration: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)
    artifact_uri: str | None = Field(default=None, max_length=2000)
    artifact_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    code_revision: str = Field(min_length=1, max_length=160)

    @model_validator(mode="after")
    def validated_model_has_evidence(self) -> ModelVersionCreate:
        if self.status == "validated" and not self.metrics:
            raise ValueError("validated model versions require evaluation metrics")
        if (self.artifact_uri is None) != (self.artifact_sha256 is None):
            raise ValueError("artifactUri and artifactSha256 must be supplied together")
        return self


class ModelVersionRead(APIModel):
    id: uuid.UUID
    name: str
    version: str
    engine_type: str
    status: str
    training_cutoff_at: datetime | None
    configuration: dict[str, Any]
    metrics: dict[str, Any]
    artifact_uri: str | None
    artifact_sha256: str | None
    code_revision: str
    published_at: datetime | None
    published_by_user_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class ModelVersionList(APIModel):
    items: list[ModelVersionRead]
    total: int
    page: int
    page_size: int


class ReplayEnvelope(APIModel):
    simulation: SimulationRead
    event_count: int
    first_sequence: int | None
    last_sequence: int | None


class StreamEnvelope(APIModel):
    version: str = "1"
    simulation_id: uuid.UUID
    sequence: int
    kind: str
    payload: dict[str, Any]
    persisted_at: datetime
