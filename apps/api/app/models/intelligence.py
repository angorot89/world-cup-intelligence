from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    false,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class HistoricalMatchResult(UUIDPrimaryKeyMixin, Base):
    """A source-backed international result available to chronological models."""

    __tablename__ = "historical_match_results"
    __table_args__ = (
        UniqueConstraint("observation_id", name="uq_historical_results_observation"),
        CheckConstraint("length(external_key) = 64", name="external_key_sha256_length"),
        CheckConstraint("score_a >= 0 AND score_b >= 0", name="scores_nonnegative"),
        CheckConstraint(
            "result_available_at >= played_at", name="result_not_available_before_play"
        ),
    )

    observation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("observations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    external_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    played_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    result_available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    team_a_name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    team_b_name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    team_a_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("teams.id", ondelete="SET NULL"), index=True
    )
    team_b_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("teams.id", ondelete="SET NULL"), index=True
    )
    score_a: Mapped[int] = mapped_column(Integer, nullable=False)
    score_b: Mapped[int] = mapped_column(Integer, nullable=False)
    competition: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    city: Mapped[str | None] = mapped_column(String(160))
    country: Mapped[str | None] = mapped_column(String(160))
    neutral_venue: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    importance: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class TeamRatingSnapshot(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "team_rating_snapshots"
    __table_args__ = (
        UniqueConstraint("team_key", "model_version", "as_of", name="uq_team_rating_model_asof"),
        CheckConstraint("uncertainty >= 0", name="rating_uncertainty_nonnegative"),
        CheckConstraint("matches_played >= 0", name="rating_matches_nonnegative"),
    )

    team_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("teams.id", ondelete="SET NULL"), index=True
    )
    team_key: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    model_version: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    rating: Mapped[float] = mapped_column(Float, nullable=False)
    uncertainty: Mapped[float] = mapped_column(Float, nullable=False)
    matches_played: Mapped[int] = mapped_column(Integer, nullable=False)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    source_match_key: Mapped[str | None] = mapped_column(String(160))
    data_snapshot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_snapshots.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class FeatureSnapshot(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "feature_snapshots"
    __table_args__ = (
        UniqueConstraint("manifest_sha256", name="uq_feature_snapshots_manifest_sha256"),
        CheckConstraint("length(manifest_sha256) = 64", name="feature_manifest_sha256_length"),
    )

    data_snapshot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_snapshots.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    match_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("matches.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    cutoff_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    definition_versions: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    values: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    lineage: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    manifest_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    max_input_published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    max_input_observed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ModelVersion(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "model_versions"
    __table_args__ = (
        UniqueConstraint("name", "version", name="uq_model_versions_name_version"),
        CheckConstraint(
            "status IN ('draft', 'validated', 'published', 'retired')",
            name="valid_model_status",
        ),
    )

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    version: Mapped[str] = mapped_column(String(80), nullable=False)
    engine_type: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="draft", server_default="draft", index=True
    )
    training_cutoff_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    configuration: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    artifact_uri: Mapped[str | None] = mapped_column(String(2000))
    artifact_sha256: Mapped[str | None] = mapped_column(String(64))
    code_revision: Mapped[str] = mapped_column(String(160), nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


class MatchPrediction(UUIDPrimaryKeyMixin, Base):
    """Immutable numerical output; later publications point to this row."""

    __tablename__ = "match_predictions"
    __table_args__ = (
        CheckConstraint("win_a >= 0 AND win_a <= 1", name="win_a_probability_range"),
        CheckConstraint("draw >= 0 AND draw <= 1", name="draw_probability_range"),
        CheckConstraint("win_b >= 0 AND win_b <= 1", name="win_b_probability_range"),
        CheckConstraint(
            "abs((win_a + draw + win_b) - 1.0) < 0.000001",
            name="outcomes_sum_to_one",
        ),
        CheckConstraint("expected_goals_a >= 0", name="expected_goals_a_nonnegative"),
        CheckConstraint("expected_goals_b >= 0", name="expected_goals_b_nonnegative"),
        CheckConstraint(
            "data_completeness >= 0 AND data_completeness <= 1",
            name="prediction_completeness_range",
        ),
        CheckConstraint(
            "model_disagreement >= 0 AND model_disagreement <= 1",
            name="prediction_disagreement_range",
        ),
        CheckConstraint("seed >= 0", name="prediction_seed_nonnegative"),
        CheckConstraint("length(configuration_sha256) = 64", name="prediction_config_hash_length"),
    )

    match_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("matches.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    data_snapshot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_snapshots.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    feature_snapshot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("feature_snapshots.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    model_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("model_versions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    leakage_validation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("leakage_validations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    cutoff_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    knowledge_mode: Mapped[str] = mapped_column(String(24), nullable=False)
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    win_a: Mapped[float] = mapped_column(Float, nullable=False)
    draw: Mapped[float] = mapped_column(Float, nullable=False)
    win_b: Mapped[float] = mapped_column(Float, nullable=False)
    qualify_a: Mapped[float | None] = mapped_column(Float)
    qualify_b: Mapped[float | None] = mapped_column(Float)
    expected_goals_a: Mapped[float] = mapped_column(Float, nullable=False)
    expected_goals_b: Mapped[float] = mapped_column(Float, nullable=False)
    both_teams_score: Mapped[float] = mapped_column(Float, nullable=False)
    over_2_5: Mapped[float] = mapped_column(Float, nullable=False)
    clean_sheet_a: Mapped[float] = mapped_column(Float, nullable=False)
    clean_sheet_b: Mapped[float] = mapped_column(Float, nullable=False)
    scoreline_distribution: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    component_outputs: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    confidence: Mapped[str] = mapped_column(String(24), nullable=False)
    data_completeness: Mapped[float] = mapped_column(Float, nullable=False)
    model_disagreement: Mapped[float] = mapped_column(Float, nullable=False)
    coverage_gaps: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    explanation: Mapped[str] = mapped_column(String(4000), nullable=False)
    configuration_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    code_revision: Mapped[str] = mapped_column(String(160), nullable=False)
    locked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )


class PredictionPublication(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "prediction_publications"
    __table_args__ = (
        UniqueConstraint("prediction_id", "revision", name="uq_prediction_publication_revision"),
        CheckConstraint("revision >= 1", name="prediction_publication_revision_positive"),
    )

    prediction_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("match_predictions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="published")
    reason: Mapped[str] = mapped_column(String(1000), nullable=False)
    published_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    published_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )


class SimulationRun(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "simulation_runs"
    __table_args__ = (
        CheckConstraint("seed >= 0", name="simulation_seed_nonnegative"),
        CheckConstraint("iterations >= 1", name="simulation_iterations_positive"),
        CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed')",
            name="valid_simulation_status",
        ),
    )

    match_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("matches.id", ondelete="RESTRICT"), index=True
    )
    tournament_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tournaments.id", ondelete="RESTRICT"), index=True
    )
    prediction_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("match_predictions.id", ondelete="RESTRICT"), index=True
    )
    run_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    mode: Mapped[str] = mapped_column(String(32), nullable=False, default="natural")
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    iterations: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    engine_version: Mapped[str] = mapped_column(String(80), nullable=False)
    configuration: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="queued", server_default="queued", index=True
    )
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error_detail: Mapped[str | None] = mapped_column(String(2000))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SimulationEvent(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "simulation_events"
    __table_args__ = (
        UniqueConstraint("simulation_run_id", "sequence", name="uq_simulation_event_sequence"),
        CheckConstraint("sequence >= 0", name="simulation_event_sequence_nonnegative"),
        CheckConstraint("match_second >= 0", name="simulation_event_time_nonnegative"),
        CheckConstraint("duration_ms >= 0", name="simulation_event_duration_nonnegative"),
        CheckConstraint("score_a >= 0 AND score_b >= 0", name="simulation_event_score_nonnegative"),
        CheckConstraint("xg IS NULL OR (xg >= 0 AND xg <= 1)", name="simulation_event_xg_range"),
    )

    simulation_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("simulation_runs.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    event_key: Mapped[str] = mapped_column(String(160), nullable=False)
    match_second: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    acting_team_key: Mapped[str | None] = mapped_column(String(160), index=True)
    acting_player_key: Mapped[str | None] = mapped_column(String(160))
    secondary_player_key: Mapped[str | None] = mapped_column(String(160))
    start_coordinates: Mapped[dict[str, float] | None] = mapped_column(JSON)
    end_coordinates: Mapped[dict[str, float] | None] = mapped_column(JSON)
    ball_start_coordinates: Mapped[dict[str, float] | None] = mapped_column(JSON)
    ball_end_coordinates: Mapped[dict[str, float] | None] = mapped_column(JSON)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    outcome: Mapped[str] = mapped_column(String(160), nullable=False)
    xg: Mapped[float | None] = mapped_column(Float)
    score_a: Mapped[int] = mapped_column(Integer, nullable=False)
    score_b: Mapped[int] = mapped_column(Integer, nullable=False)
    commentary_token: Mapped[str | None] = mapped_column(String(300))
    importance: Mapped[str] = mapped_column(String(24), nullable=False)
    player_states: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class SimulationTeamStatistics(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "simulation_team_statistics"
    __table_args__ = (
        UniqueConstraint("simulation_run_id", "team_key", name="uq_simulation_team_statistics"),
    )

    simulation_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("simulation_runs.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    team_key: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    statistics: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


class TournamentSimulationSummary(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "tournament_simulation_summaries"
    __table_args__ = (
        UniqueConstraint("simulation_run_id", name="uq_tournament_summary_run"),
        CheckConstraint("completed_results_locked = true", name="completed_results_must_be_locked"),
        CheckConstraint("length(state_snapshot_sha256) = 64", name="tournament_state_hash_length"),
    )

    simulation_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("simulation_runs.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    tournament_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tournaments.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    state_snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    completed_results_locked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    summary: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class TeamAdvancementProbability(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "team_advancement_probabilities"
    __table_args__ = (
        UniqueConstraint("summary_id", "team_id", name="uq_advancement_summary_team"),
        CheckConstraint("round_of_32 >= 0 AND round_of_32 <= 1", name="round32_range"),
        CheckConstraint("round_of_16 >= 0 AND round_of_16 <= 1", name="round16_range"),
        CheckConstraint("quarterfinal >= 0 AND quarterfinal <= 1", name="quarterfinal_range"),
        CheckConstraint("semifinal >= 0 AND semifinal <= 1", name="semifinal_range"),
        CheckConstraint("final >= 0 AND final <= 1", name="final_range"),
        CheckConstraint("third_place >= 0 AND third_place <= 1", name="third_place_range"),
        CheckConstraint("champion >= 0 AND champion <= 1", name="champion_range"),
    )

    summary_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tournament_simulation_summaries.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    team_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("teams.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    round_of_32: Mapped[float] = mapped_column(Float, nullable=False)
    round_of_16: Mapped[float] = mapped_column(Float, nullable=False)
    quarterfinal: Mapped[float] = mapped_column(Float, nullable=False)
    semifinal: Mapped[float] = mapped_column(Float, nullable=False)
    final: Mapped[float] = mapped_column(Float, nullable=False)
    third_place: Mapped[float] = mapped_column(Float, nullable=False)
    champion: Mapped[float] = mapped_column(Float, nullable=False)
    group_position_probabilities: Mapped[dict[str, float]] = mapped_column(
        JSON, nullable=False, default=dict
    )


class BacktestRun(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "backtest_runs"
    __table_args__ = (
        UniqueConstraint("prediction_id", name="uq_backtest_prediction"),
        CheckConstraint("state IN ('locked', 'revealed')", name="valid_backtest_state"),
    )

    match_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("matches.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    prediction_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("match_predictions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    leakage_validation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("leakage_validations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    cutoff_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    knowledge_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    state: Mapped[str] = mapped_column(
        String(16), nullable=False, default="locked", server_default="locked", index=True
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
    revealed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ActualOutcomeComparison(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "actual_outcome_comparisons"
    __table_args__ = (UniqueConstraint("backtest_run_id", name="uq_backtest_actual_comparison"),)

    backtest_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("backtest_runs.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    official_result_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("official_results.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    evaluated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class GroupStanding(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "group_standings"
    __table_args__ = (
        UniqueConstraint("group_id", "team_id", "as_of", name="uq_group_standing_asof"),
        CheckConstraint(
            "played >= 0 AND won >= 0 AND drawn >= 0 AND lost >= 0",
            name="standing_counts_nonnegative",
        ),
        CheckConstraint("goals_for >= 0 AND goals_against >= 0", name="standing_goals_nonnegative"),
    )

    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tournament_groups.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    team_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("teams.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    observation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("observations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    played: Mapped[int] = mapped_column(Integer, nullable=False)
    won: Mapped[int] = mapped_column(Integer, nullable=False)
    drawn: Mapped[int] = mapped_column(Integer, nullable=False)
    lost: Mapped[int] = mapped_column(Integer, nullable=False)
    goals_for: Mapped[int] = mapped_column(Integer, nullable=False)
    goals_against: Mapped[int] = mapped_column(Integer, nullable=False)
    points: Mapped[int] = mapped_column(Integer, nullable=False)
    tiebreak_detail: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class KnockoutSlot(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "knockout_slots"
    __table_args__ = (
        UniqueConstraint("match_id", "side", name="uq_knockout_slot_match_side"),
        CheckConstraint("side IN ('A', 'B')", name="valid_knockout_slot_side"),
    )

    match_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("matches.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    side: Mapped[str] = mapped_column(String(1), nullable=False)
    source_slot: Mapped[str] = mapped_column(String(160), nullable=False)
    resolved_team_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("teams.id", ondelete="RESTRICT"), index=True
    )
    resolved_by_match_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("matches.id", ondelete="RESTRICT"), index=True
    )
    resolution_observation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("observations.id", ondelete="RESTRICT"), index=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
