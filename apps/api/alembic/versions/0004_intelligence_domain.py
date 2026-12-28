"""Create prediction, backtest, tournament, and simulation intelligence tables."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004_intelligence_domain"
down_revision: str | None = "0003_data_provenance"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "model_versions",
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("version", sa.String(length=80), nullable=False),
        sa.Column("engine_type", sa.String(length=80), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="draft", nullable=False),
        sa.Column("training_cutoff_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("configuration", sa.JSON(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("artifact_uri", sa.String(length=2000), nullable=True),
        sa.Column("artifact_sha256", sa.String(length=64), nullable=True),
        sa.Column("code_revision", sa.String(length=160), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'validated', 'published', 'retired')",
            name=op.f("ck_model_versions_valid_model_status"),
        ),
        sa.ForeignKeyConstraint(
            ["published_by_user_id"],
            ["users.id"],
            name=op.f("fk_model_versions_published_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_model_versions")),
        sa.UniqueConstraint("name", "version", name="uq_model_versions_name_version"),
    )
    op.create_index(
        op.f("ix_model_versions_published_by_user_id"),
        "model_versions",
        ["published_by_user_id"],
        unique=False,
    )
    op.create_index(op.f("ix_model_versions_status"), "model_versions", ["status"], unique=False)
    op.create_table(
        "team_rating_snapshots",
        sa.Column("team_id", sa.Uuid(), nullable=True),
        sa.Column("team_key", sa.String(length=160), nullable=False),
        sa.Column("model_version", sa.String(length=80), nullable=False),
        sa.Column("rating", sa.Float(), nullable=False),
        sa.Column("uncertainty", sa.Float(), nullable=False),
        sa.Column("matches_played", sa.Integer(), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_match_key", sa.String(length=160), nullable=True),
        sa.Column("data_snapshot_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "matches_played >= 0", name=op.f("ck_team_rating_snapshots_rating_matches_nonnegative")
        ),
        sa.CheckConstraint(
            "uncertainty >= 0", name=op.f("ck_team_rating_snapshots_rating_uncertainty_nonnegative")
        ),
        sa.ForeignKeyConstraint(
            ["data_snapshot_id"],
            ["data_snapshots.id"],
            name=op.f("fk_team_rating_snapshots_data_snapshot_id_data_snapshots"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["team_id"],
            ["teams.id"],
            name=op.f("fk_team_rating_snapshots_team_id_teams"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_team_rating_snapshots")),
        sa.UniqueConstraint("team_key", "model_version", "as_of", name="uq_team_rating_model_asof"),
    )
    op.create_index(
        op.f("ix_team_rating_snapshots_as_of"), "team_rating_snapshots", ["as_of"], unique=False
    )
    op.create_index(
        op.f("ix_team_rating_snapshots_data_snapshot_id"),
        "team_rating_snapshots",
        ["data_snapshot_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_team_rating_snapshots_model_version"),
        "team_rating_snapshots",
        ["model_version"],
        unique=False,
    )
    op.create_index(
        op.f("ix_team_rating_snapshots_team_id"), "team_rating_snapshots", ["team_id"], unique=False
    )
    op.create_index(
        op.f("ix_team_rating_snapshots_team_key"),
        "team_rating_snapshots",
        ["team_key"],
        unique=False,
    )
    op.create_table(
        "feature_snapshots",
        sa.Column("data_snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("match_id", sa.Uuid(), nullable=False),
        sa.Column("cutoff_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("definition_versions", sa.JSON(), nullable=False),
        sa.Column("values", sa.JSON(), nullable=False),
        sa.Column("lineage", sa.JSON(), nullable=False),
        sa.Column("manifest_sha256", sa.String(length=64), nullable=False),
        sa.Column("max_input_published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("max_input_observed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "length(manifest_sha256) = 64",
            name=op.f("ck_feature_snapshots_feature_manifest_sha256_length"),
        ),
        sa.ForeignKeyConstraint(
            ["data_snapshot_id"],
            ["data_snapshots.id"],
            name=op.f("fk_feature_snapshots_data_snapshot_id_data_snapshots"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name=op.f("fk_feature_snapshots_match_id_matches"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_feature_snapshots")),
        sa.UniqueConstraint("manifest_sha256", name="uq_feature_snapshots_manifest_sha256"),
    )
    op.create_index(
        op.f("ix_feature_snapshots_cutoff_at"), "feature_snapshots", ["cutoff_at"], unique=False
    )
    op.create_index(
        op.f("ix_feature_snapshots_data_snapshot_id"),
        "feature_snapshots",
        ["data_snapshot_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_feature_snapshots_manifest_sha256"),
        "feature_snapshots",
        ["manifest_sha256"],
        unique=False,
    )
    op.create_index(
        op.f("ix_feature_snapshots_match_id"), "feature_snapshots", ["match_id"], unique=False
    )
    op.create_index(
        op.f("ix_feature_snapshots_max_input_observed_at"),
        "feature_snapshots",
        ["max_input_observed_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_feature_snapshots_max_input_published_at"),
        "feature_snapshots",
        ["max_input_published_at"],
        unique=False,
    )
    op.create_table(
        "group_standings",
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("team_id", sa.Uuid(), nullable=False),
        sa.Column("observation_id", sa.Uuid(), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("played", sa.Integer(), nullable=False),
        sa.Column("won", sa.Integer(), nullable=False),
        sa.Column("drawn", sa.Integer(), nullable=False),
        sa.Column("lost", sa.Integer(), nullable=False),
        sa.Column("goals_for", sa.Integer(), nullable=False),
        sa.Column("goals_against", sa.Integer(), nullable=False),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.Column("tiebreak_detail", sa.JSON(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "goals_for >= 0 AND goals_against >= 0",
            name=op.f("ck_group_standings_standing_goals_nonnegative"),
        ),
        sa.CheckConstraint(
            "played >= 0 AND won >= 0 AND drawn >= 0 AND lost >= 0",
            name=op.f("ck_group_standings_standing_counts_nonnegative"),
        ),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["tournament_groups.id"],
            name=op.f("fk_group_standings_group_id_tournament_groups"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["observation_id"],
            ["observations.id"],
            name=op.f("fk_group_standings_observation_id_observations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["team_id"],
            ["teams.id"],
            name=op.f("fk_group_standings_team_id_teams"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_group_standings")),
        sa.UniqueConstraint("group_id", "team_id", "as_of", name="uq_group_standing_asof"),
    )
    op.create_index(op.f("ix_group_standings_as_of"), "group_standings", ["as_of"], unique=False)
    op.create_index(
        op.f("ix_group_standings_group_id"), "group_standings", ["group_id"], unique=False
    )
    op.create_index(
        op.f("ix_group_standings_observation_id"),
        "group_standings",
        ["observation_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_group_standings_team_id"), "group_standings", ["team_id"], unique=False
    )
    op.create_table(
        "historical_match_results",
        sa.Column("observation_id", sa.Uuid(), nullable=False),
        sa.Column("external_key", sa.String(length=64), nullable=False),
        sa.Column("played_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("result_available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("team_a_name", sa.String(length=160), nullable=False),
        sa.Column("team_b_name", sa.String(length=160), nullable=False),
        sa.Column("team_a_id", sa.Uuid(), nullable=True),
        sa.Column("team_b_id", sa.Uuid(), nullable=True),
        sa.Column("score_a", sa.Integer(), nullable=False),
        sa.Column("score_b", sa.Integer(), nullable=False),
        sa.Column("competition", sa.String(length=200), nullable=False),
        sa.Column("city", sa.String(length=160), nullable=True),
        sa.Column("country", sa.String(length=160), nullable=True),
        sa.Column("neutral_venue", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("importance", sa.Float(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "length(external_key) = 64",
            name=op.f("ck_historical_match_results_external_key_sha256_length"),
        ),
        sa.CheckConstraint(
            "result_available_at >= played_at",
            name=op.f("ck_historical_match_results_result_not_available_before_play"),
        ),
        sa.CheckConstraint(
            "score_a >= 0 AND score_b >= 0",
            name=op.f("ck_historical_match_results_scores_nonnegative"),
        ),
        sa.ForeignKeyConstraint(
            ["observation_id"],
            ["observations.id"],
            name=op.f("fk_historical_match_results_observation_id_observations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["team_a_id"],
            ["teams.id"],
            name=op.f("fk_historical_match_results_team_a_id_teams"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["team_b_id"],
            ["teams.id"],
            name=op.f("fk_historical_match_results_team_b_id_teams"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_historical_match_results")),
        sa.UniqueConstraint("observation_id", name="uq_historical_results_observation"),
    )
    op.create_index(
        op.f("ix_historical_match_results_external_key"),
        "historical_match_results",
        ["external_key"],
        unique=False,
    )
    op.create_index(
        op.f("ix_historical_match_results_competition"),
        "historical_match_results",
        ["competition"],
        unique=False,
    )
    op.create_index(
        op.f("ix_historical_match_results_observation_id"),
        "historical_match_results",
        ["observation_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_historical_match_results_played_at"),
        "historical_match_results",
        ["played_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_historical_match_results_result_available_at"),
        "historical_match_results",
        ["result_available_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_historical_match_results_team_a_id"),
        "historical_match_results",
        ["team_a_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_historical_match_results_team_a_name"),
        "historical_match_results",
        ["team_a_name"],
        unique=False,
    )
    op.create_index(
        op.f("ix_historical_match_results_team_b_id"),
        "historical_match_results",
        ["team_b_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_historical_match_results_team_b_name"),
        "historical_match_results",
        ["team_b_name"],
        unique=False,
    )
    op.create_table(
        "knockout_slots",
        sa.Column("match_id", sa.Uuid(), nullable=False),
        sa.Column("side", sa.String(length=1), nullable=False),
        sa.Column("source_slot", sa.String(length=160), nullable=False),
        sa.Column("resolved_team_id", sa.Uuid(), nullable=True),
        sa.Column("resolved_by_match_id", sa.Uuid(), nullable=True),
        sa.Column("resolution_observation_id", sa.Uuid(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "side IN ('A', 'B')", name=op.f("ck_knockout_slots_valid_knockout_slot_side")
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name=op.f("fk_knockout_slots_match_id_matches"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["resolution_observation_id"],
            ["observations.id"],
            name=op.f("fk_knockout_slots_resolution_observation_id_observations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["resolved_by_match_id"],
            ["matches.id"],
            name=op.f("fk_knockout_slots_resolved_by_match_id_matches"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["resolved_team_id"],
            ["teams.id"],
            name=op.f("fk_knockout_slots_resolved_team_id_teams"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_knockout_slots")),
        sa.UniqueConstraint("match_id", "side", name="uq_knockout_slot_match_side"),
    )
    op.create_index(
        op.f("ix_knockout_slots_match_id"), "knockout_slots", ["match_id"], unique=False
    )
    op.create_index(
        op.f("ix_knockout_slots_resolution_observation_id"),
        "knockout_slots",
        ["resolution_observation_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_knockout_slots_resolved_by_match_id"),
        "knockout_slots",
        ["resolved_by_match_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_knockout_slots_resolved_team_id"),
        "knockout_slots",
        ["resolved_team_id"],
        unique=False,
    )
    op.create_table(
        "match_predictions",
        sa.Column("match_id", sa.Uuid(), nullable=False),
        sa.Column("data_snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("feature_snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("model_version_id", sa.Uuid(), nullable=False),
        sa.Column("leakage_validation_id", sa.Uuid(), nullable=False),
        sa.Column("cutoff_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("knowledge_mode", sa.String(length=24), nullable=False),
        sa.Column("seed", sa.Integer(), nullable=False),
        sa.Column("win_a", sa.Float(), nullable=False),
        sa.Column("draw", sa.Float(), nullable=False),
        sa.Column("win_b", sa.Float(), nullable=False),
        sa.Column("qualify_a", sa.Float(), nullable=True),
        sa.Column("qualify_b", sa.Float(), nullable=True),
        sa.Column("expected_goals_a", sa.Float(), nullable=False),
        sa.Column("expected_goals_b", sa.Float(), nullable=False),
        sa.Column("both_teams_score", sa.Float(), nullable=False),
        sa.Column("over_2_5", sa.Float(), nullable=False),
        sa.Column("clean_sheet_a", sa.Float(), nullable=False),
        sa.Column("clean_sheet_b", sa.Float(), nullable=False),
        sa.Column("scoreline_distribution", sa.JSON(), nullable=False),
        sa.Column("component_outputs", sa.JSON(), nullable=False),
        sa.Column("confidence", sa.String(length=24), nullable=False),
        sa.Column("data_completeness", sa.Float(), nullable=False),
        sa.Column("model_disagreement", sa.Float(), nullable=False),
        sa.Column("coverage_gaps", sa.JSON(), nullable=False),
        sa.Column("explanation", sa.String(length=4000), nullable=False),
        sa.Column("configuration_sha256", sa.String(length=64), nullable=False),
        sa.Column("code_revision", sa.String(length=160), nullable=False),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "abs((win_a + draw + win_b) - 1.0) < 0.000001",
            name=op.f("ck_match_predictions_outcomes_sum_to_one"),
        ),
        sa.CheckConstraint(
            "data_completeness >= 0 AND data_completeness <= 1",
            name=op.f("ck_match_predictions_prediction_completeness_range"),
        ),
        sa.CheckConstraint(
            "draw >= 0 AND draw <= 1", name=op.f("ck_match_predictions_draw_probability_range")
        ),
        sa.CheckConstraint(
            "expected_goals_a >= 0", name=op.f("ck_match_predictions_expected_goals_a_nonnegative")
        ),
        sa.CheckConstraint(
            "expected_goals_b >= 0", name=op.f("ck_match_predictions_expected_goals_b_nonnegative")
        ),
        sa.CheckConstraint(
            "length(configuration_sha256) = 64",
            name=op.f("ck_match_predictions_prediction_config_hash_length"),
        ),
        sa.CheckConstraint(
            "model_disagreement >= 0 AND model_disagreement <= 1",
            name=op.f("ck_match_predictions_prediction_disagreement_range"),
        ),
        sa.CheckConstraint(
            "seed >= 0", name=op.f("ck_match_predictions_prediction_seed_nonnegative")
        ),
        sa.CheckConstraint(
            "win_a >= 0 AND win_a <= 1", name=op.f("ck_match_predictions_win_a_probability_range")
        ),
        sa.CheckConstraint(
            "win_b >= 0 AND win_b <= 1", name=op.f("ck_match_predictions_win_b_probability_range")
        ),
        sa.ForeignKeyConstraint(
            ["data_snapshot_id"],
            ["data_snapshots.id"],
            name=op.f("fk_match_predictions_data_snapshot_id_data_snapshots"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["feature_snapshot_id"],
            ["feature_snapshots.id"],
            name=op.f("fk_match_predictions_feature_snapshot_id_feature_snapshots"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["leakage_validation_id"],
            ["leakage_validations.id"],
            name=op.f("fk_match_predictions_leakage_validation_id_leakage_validations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name=op.f("fk_match_predictions_match_id_matches"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["model_version_id"],
            ["model_versions.id"],
            name=op.f("fk_match_predictions_model_version_id_model_versions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_match_predictions")),
    )
    op.create_index(
        op.f("ix_match_predictions_created_at"), "match_predictions", ["created_at"], unique=False
    )
    op.create_index(
        op.f("ix_match_predictions_cutoff_at"), "match_predictions", ["cutoff_at"], unique=False
    )
    op.create_index(
        op.f("ix_match_predictions_data_snapshot_id"),
        "match_predictions",
        ["data_snapshot_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_match_predictions_feature_snapshot_id"),
        "match_predictions",
        ["feature_snapshot_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_match_predictions_leakage_validation_id"),
        "match_predictions",
        ["leakage_validation_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_match_predictions_match_id"), "match_predictions", ["match_id"], unique=False
    )
    op.create_index(
        op.f("ix_match_predictions_model_version_id"),
        "match_predictions",
        ["model_version_id"],
        unique=False,
    )
    op.create_table(
        "backtest_runs",
        sa.Column("match_id", sa.Uuid(), nullable=False),
        sa.Column("prediction_id", sa.Uuid(), nullable=False),
        sa.Column("leakage_validation_id", sa.Uuid(), nullable=False),
        sa.Column("cutoff_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("knowledge_mode", sa.String(length=32), nullable=False),
        sa.Column("state", sa.String(length=16), server_default="locked", nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("revealed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "state IN ('locked', 'revealed')", name=op.f("ck_backtest_runs_valid_backtest_state")
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_backtest_runs_created_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["leakage_validation_id"],
            ["leakage_validations.id"],
            name=op.f("fk_backtest_runs_leakage_validation_id_leakage_validations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name=op.f("fk_backtest_runs_match_id_matches"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["prediction_id"],
            ["match_predictions.id"],
            name=op.f("fk_backtest_runs_prediction_id_match_predictions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_backtest_runs")),
        sa.UniqueConstraint("prediction_id", name="uq_backtest_prediction"),
    )
    op.create_index(
        op.f("ix_backtest_runs_created_at"), "backtest_runs", ["created_at"], unique=False
    )
    op.create_index(
        op.f("ix_backtest_runs_created_by_user_id"),
        "backtest_runs",
        ["created_by_user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_backtest_runs_cutoff_at"), "backtest_runs", ["cutoff_at"], unique=False
    )
    op.create_index(
        op.f("ix_backtest_runs_leakage_validation_id"),
        "backtest_runs",
        ["leakage_validation_id"],
        unique=False,
    )
    op.create_index(op.f("ix_backtest_runs_match_id"), "backtest_runs", ["match_id"], unique=False)
    op.create_index(
        op.f("ix_backtest_runs_prediction_id"), "backtest_runs", ["prediction_id"], unique=False
    )
    op.create_index(op.f("ix_backtest_runs_state"), "backtest_runs", ["state"], unique=False)
    op.create_table(
        "prediction_publications",
        sa.Column("prediction_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("reason", sa.String(length=1000), nullable=False),
        sa.Column("published_by_user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "published_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "revision >= 1",
            name=op.f("ck_prediction_publications_prediction_publication_revision_positive"),
        ),
        sa.ForeignKeyConstraint(
            ["prediction_id"],
            ["match_predictions.id"],
            name=op.f("fk_prediction_publications_prediction_id_match_predictions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["published_by_user_id"],
            ["users.id"],
            name=op.f("fk_prediction_publications_published_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_prediction_publications")),
        sa.UniqueConstraint("prediction_id", "revision", name="uq_prediction_publication_revision"),
    )
    op.create_index(
        op.f("ix_prediction_publications_prediction_id"),
        "prediction_publications",
        ["prediction_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_prediction_publications_published_at"),
        "prediction_publications",
        ["published_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_prediction_publications_published_by_user_id"),
        "prediction_publications",
        ["published_by_user_id"],
        unique=False,
    )
    op.create_table(
        "simulation_runs",
        sa.Column("match_id", sa.Uuid(), nullable=True),
        sa.Column("tournament_id", sa.Uuid(), nullable=True),
        sa.Column("prediction_id", sa.Uuid(), nullable=True),
        sa.Column("run_type", sa.String(length=40), nullable=False),
        sa.Column("mode", sa.String(length=32), nullable=False),
        sa.Column("seed", sa.Integer(), nullable=False),
        sa.Column("iterations", sa.Integer(), nullable=False),
        sa.Column("engine_version", sa.String(length=80), nullable=False),
        sa.Column("configuration", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="queued", nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("error_detail", sa.String(length=2000), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed')",
            name=op.f("ck_simulation_runs_valid_simulation_status"),
        ),
        sa.CheckConstraint(
            "iterations >= 1", name=op.f("ck_simulation_runs_simulation_iterations_positive")
        ),
        sa.CheckConstraint(
            "seed >= 0", name=op.f("ck_simulation_runs_simulation_seed_nonnegative")
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_simulation_runs_created_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name=op.f("fk_simulation_runs_match_id_matches"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["prediction_id"],
            ["match_predictions.id"],
            name=op.f("fk_simulation_runs_prediction_id_match_predictions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tournament_id"],
            ["tournaments.id"],
            name=op.f("fk_simulation_runs_tournament_id_tournaments"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_simulation_runs")),
    )
    op.create_index(
        op.f("ix_simulation_runs_created_at"), "simulation_runs", ["created_at"], unique=False
    )
    op.create_index(
        op.f("ix_simulation_runs_created_by_user_id"),
        "simulation_runs",
        ["created_by_user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_simulation_runs_match_id"), "simulation_runs", ["match_id"], unique=False
    )
    op.create_index(
        op.f("ix_simulation_runs_prediction_id"), "simulation_runs", ["prediction_id"], unique=False
    )
    op.create_index(
        op.f("ix_simulation_runs_run_type"), "simulation_runs", ["run_type"], unique=False
    )
    op.create_index(op.f("ix_simulation_runs_status"), "simulation_runs", ["status"], unique=False)
    op.create_index(
        op.f("ix_simulation_runs_tournament_id"), "simulation_runs", ["tournament_id"], unique=False
    )
    op.create_table(
        "actual_outcome_comparisons",
        sa.Column("backtest_run_id", sa.Uuid(), nullable=False),
        sa.Column("official_result_id", sa.Uuid(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column(
            "evaluated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["backtest_run_id"],
            ["backtest_runs.id"],
            name=op.f("fk_actual_outcome_comparisons_backtest_run_id_backtest_runs"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["official_result_id"],
            ["official_results.id"],
            name=op.f("fk_actual_outcome_comparisons_official_result_id_official_results"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_actual_outcome_comparisons")),
        sa.UniqueConstraint("backtest_run_id", name="uq_backtest_actual_comparison"),
    )
    op.create_index(
        op.f("ix_actual_outcome_comparisons_backtest_run_id"),
        "actual_outcome_comparisons",
        ["backtest_run_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_actual_outcome_comparisons_official_result_id"),
        "actual_outcome_comparisons",
        ["official_result_id"],
        unique=False,
    )
    op.create_table(
        "simulation_events",
        sa.Column("simulation_run_id", sa.Uuid(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("event_key", sa.String(length=160), nullable=False),
        sa.Column("match_second", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("acting_team_key", sa.String(length=160), nullable=True),
        sa.Column("acting_player_key", sa.String(length=160), nullable=True),
        sa.Column("secondary_player_key", sa.String(length=160), nullable=True),
        sa.Column("start_coordinates", sa.JSON(), nullable=True),
        sa.Column("end_coordinates", sa.JSON(), nullable=True),
        sa.Column("ball_start_coordinates", sa.JSON(), nullable=True),
        sa.Column("ball_end_coordinates", sa.JSON(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.String(length=160), nullable=False),
        sa.Column("xg", sa.Float(), nullable=True),
        sa.Column("score_a", sa.Integer(), nullable=False),
        sa.Column("score_b", sa.Integer(), nullable=False),
        sa.Column("commentary_token", sa.String(length=300), nullable=True),
        sa.Column("importance", sa.String(length=24), nullable=False),
        sa.Column("player_states", sa.JSON(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "duration_ms >= 0",
            name=op.f("ck_simulation_events_simulation_event_duration_nonnegative"),
        ),
        sa.CheckConstraint(
            "match_second >= 0", name=op.f("ck_simulation_events_simulation_event_time_nonnegative")
        ),
        sa.CheckConstraint(
            "score_a >= 0 AND score_b >= 0",
            name=op.f("ck_simulation_events_simulation_event_score_nonnegative"),
        ),
        sa.CheckConstraint(
            "sequence >= 0", name=op.f("ck_simulation_events_simulation_event_sequence_nonnegative")
        ),
        sa.CheckConstraint(
            "xg IS NULL OR (xg >= 0 AND xg <= 1)",
            name=op.f("ck_simulation_events_simulation_event_xg_range"),
        ),
        sa.ForeignKeyConstraint(
            ["simulation_run_id"],
            ["simulation_runs.id"],
            name=op.f("fk_simulation_events_simulation_run_id_simulation_runs"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_simulation_events")),
        sa.UniqueConstraint("simulation_run_id", "sequence", name="uq_simulation_event_sequence"),
    )
    op.create_index(
        op.f("ix_simulation_events_acting_team_key"),
        "simulation_events",
        ["acting_team_key"],
        unique=False,
    )
    op.create_index(
        op.f("ix_simulation_events_event_type"), "simulation_events", ["event_type"], unique=False
    )
    op.create_index(
        op.f("ix_simulation_events_match_second"),
        "simulation_events",
        ["match_second"],
        unique=False,
    )
    op.create_index(
        op.f("ix_simulation_events_simulation_run_id"),
        "simulation_events",
        ["simulation_run_id"],
        unique=False,
    )
    op.create_table(
        "simulation_team_statistics",
        sa.Column("simulation_run_id", sa.Uuid(), nullable=False),
        sa.Column("team_key", sa.String(length=160), nullable=False),
        sa.Column("statistics", sa.JSON(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["simulation_run_id"],
            ["simulation_runs.id"],
            name=op.f("fk_simulation_team_statistics_simulation_run_id_simulation_runs"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_simulation_team_statistics")),
        sa.UniqueConstraint("simulation_run_id", "team_key", name="uq_simulation_team_statistics"),
    )
    op.create_index(
        op.f("ix_simulation_team_statistics_simulation_run_id"),
        "simulation_team_statistics",
        ["simulation_run_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_simulation_team_statistics_team_key"),
        "simulation_team_statistics",
        ["team_key"],
        unique=False,
    )
    op.create_table(
        "tournament_simulation_summaries",
        sa.Column("simulation_run_id", sa.Uuid(), nullable=False),
        sa.Column("tournament_id", sa.Uuid(), nullable=False),
        sa.Column("state_snapshot_sha256", sa.String(length=64), nullable=False),
        sa.Column(
            "completed_results_locked", sa.Boolean(), server_default=sa.true(), nullable=False
        ),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "completed_results_locked = true",
            name=op.f("ck_tournament_simulation_summaries_completed_results_must_be_locked"),
        ),
        sa.CheckConstraint(
            "length(state_snapshot_sha256) = 64",
            name=op.f("ck_tournament_simulation_summaries_tournament_state_hash_length"),
        ),
        sa.ForeignKeyConstraint(
            ["simulation_run_id"],
            ["simulation_runs.id"],
            name=op.f("fk_tournament_simulation_summaries_simulation_run_id_simulation_runs"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tournament_id"],
            ["tournaments.id"],
            name=op.f("fk_tournament_simulation_summaries_tournament_id_tournaments"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tournament_simulation_summaries")),
        sa.UniqueConstraint("simulation_run_id", name="uq_tournament_summary_run"),
    )
    op.create_index(
        op.f("ix_tournament_simulation_summaries_simulation_run_id"),
        "tournament_simulation_summaries",
        ["simulation_run_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_tournament_simulation_summaries_tournament_id"),
        "tournament_simulation_summaries",
        ["tournament_id"],
        unique=False,
    )
    op.create_table(
        "team_advancement_probabilities",
        sa.Column("summary_id", sa.Uuid(), nullable=False),
        sa.Column("team_id", sa.Uuid(), nullable=False),
        sa.Column("round_of_32", sa.Float(), nullable=False),
        sa.Column("round_of_16", sa.Float(), nullable=False),
        sa.Column("quarterfinal", sa.Float(), nullable=False),
        sa.Column("semifinal", sa.Float(), nullable=False),
        sa.Column("final", sa.Float(), nullable=False),
        sa.Column("third_place", sa.Float(), nullable=False),
        sa.Column("champion", sa.Float(), nullable=False),
        sa.Column("group_position_probabilities", sa.JSON(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "champion >= 0 AND champion <= 1",
            name=op.f("ck_team_advancement_probabilities_champion_range"),
        ),
        sa.CheckConstraint(
            "final >= 0 AND final <= 1", name=op.f("ck_team_advancement_probabilities_final_range")
        ),
        sa.CheckConstraint(
            "quarterfinal >= 0 AND quarterfinal <= 1",
            name=op.f("ck_team_advancement_probabilities_quarterfinal_range"),
        ),
        sa.CheckConstraint(
            "round_of_16 >= 0 AND round_of_16 <= 1",
            name=op.f("ck_team_advancement_probabilities_round16_range"),
        ),
        sa.CheckConstraint(
            "round_of_32 >= 0 AND round_of_32 <= 1",
            name=op.f("ck_team_advancement_probabilities_round32_range"),
        ),
        sa.CheckConstraint(
            "semifinal >= 0 AND semifinal <= 1",
            name=op.f("ck_team_advancement_probabilities_semifinal_range"),
        ),
        sa.CheckConstraint(
            "third_place >= 0 AND third_place <= 1",
            name=op.f("ck_team_advancement_probabilities_third_place_range"),
        ),
        sa.ForeignKeyConstraint(
            ["summary_id"],
            ["tournament_simulation_summaries.id"],
            name=op.f(
                "fk_team_advancement_probabilities_summary_id_tournament_simulation_summaries"
            ),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["team_id"],
            ["teams.id"],
            name=op.f("fk_team_advancement_probabilities_team_id_teams"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_team_advancement_probabilities")),
        sa.UniqueConstraint("summary_id", "team_id", name="uq_advancement_summary_team"),
    )
    op.create_index(
        op.f("ix_team_advancement_probabilities_summary_id"),
        "team_advancement_probabilities",
        ["summary_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_team_advancement_probabilities_team_id"),
        "team_advancement_probabilities",
        ["team_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_team_advancement_probabilities_team_id"),
        table_name="team_advancement_probabilities",
    )
    op.drop_index(
        op.f("ix_team_advancement_probabilities_summary_id"),
        table_name="team_advancement_probabilities",
    )
    op.drop_table("team_advancement_probabilities")
    op.drop_index(
        op.f("ix_tournament_simulation_summaries_tournament_id"),
        table_name="tournament_simulation_summaries",
    )
    op.drop_index(
        op.f("ix_tournament_simulation_summaries_simulation_run_id"),
        table_name="tournament_simulation_summaries",
    )
    op.drop_table("tournament_simulation_summaries")
    op.drop_index(
        op.f("ix_simulation_team_statistics_team_key"), table_name="simulation_team_statistics"
    )
    op.drop_index(
        op.f("ix_simulation_team_statistics_simulation_run_id"),
        table_name="simulation_team_statistics",
    )
    op.drop_table("simulation_team_statistics")
    op.drop_index(op.f("ix_simulation_events_simulation_run_id"), table_name="simulation_events")
    op.drop_index(op.f("ix_simulation_events_match_second"), table_name="simulation_events")
    op.drop_index(op.f("ix_simulation_events_event_type"), table_name="simulation_events")
    op.drop_index(op.f("ix_simulation_events_acting_team_key"), table_name="simulation_events")
    op.drop_table("simulation_events")
    op.drop_index(
        op.f("ix_actual_outcome_comparisons_official_result_id"),
        table_name="actual_outcome_comparisons",
    )
    op.drop_index(
        op.f("ix_actual_outcome_comparisons_backtest_run_id"),
        table_name="actual_outcome_comparisons",
    )
    op.drop_table("actual_outcome_comparisons")
    op.drop_index(op.f("ix_simulation_runs_tournament_id"), table_name="simulation_runs")
    op.drop_index(op.f("ix_simulation_runs_status"), table_name="simulation_runs")
    op.drop_index(op.f("ix_simulation_runs_run_type"), table_name="simulation_runs")
    op.drop_index(op.f("ix_simulation_runs_prediction_id"), table_name="simulation_runs")
    op.drop_index(op.f("ix_simulation_runs_match_id"), table_name="simulation_runs")
    op.drop_index(op.f("ix_simulation_runs_created_by_user_id"), table_name="simulation_runs")
    op.drop_index(op.f("ix_simulation_runs_created_at"), table_name="simulation_runs")
    op.drop_table("simulation_runs")
    op.drop_index(
        op.f("ix_prediction_publications_published_by_user_id"),
        table_name="prediction_publications",
    )
    op.drop_index(
        op.f("ix_prediction_publications_published_at"), table_name="prediction_publications"
    )
    op.drop_index(
        op.f("ix_prediction_publications_prediction_id"), table_name="prediction_publications"
    )
    op.drop_table("prediction_publications")
    op.drop_index(op.f("ix_backtest_runs_state"), table_name="backtest_runs")
    op.drop_index(op.f("ix_backtest_runs_prediction_id"), table_name="backtest_runs")
    op.drop_index(op.f("ix_backtest_runs_match_id"), table_name="backtest_runs")
    op.drop_index(op.f("ix_backtest_runs_leakage_validation_id"), table_name="backtest_runs")
    op.drop_index(op.f("ix_backtest_runs_cutoff_at"), table_name="backtest_runs")
    op.drop_index(op.f("ix_backtest_runs_created_by_user_id"), table_name="backtest_runs")
    op.drop_index(op.f("ix_backtest_runs_created_at"), table_name="backtest_runs")
    op.drop_table("backtest_runs")
    op.drop_index(op.f("ix_match_predictions_model_version_id"), table_name="match_predictions")
    op.drop_index(op.f("ix_match_predictions_match_id"), table_name="match_predictions")
    op.drop_index(
        op.f("ix_match_predictions_leakage_validation_id"), table_name="match_predictions"
    )
    op.drop_index(op.f("ix_match_predictions_feature_snapshot_id"), table_name="match_predictions")
    op.drop_index(op.f("ix_match_predictions_data_snapshot_id"), table_name="match_predictions")
    op.drop_index(op.f("ix_match_predictions_cutoff_at"), table_name="match_predictions")
    op.drop_index(op.f("ix_match_predictions_created_at"), table_name="match_predictions")
    op.drop_table("match_predictions")
    op.drop_index(op.f("ix_knockout_slots_resolved_team_id"), table_name="knockout_slots")
    op.drop_index(op.f("ix_knockout_slots_resolved_by_match_id"), table_name="knockout_slots")
    op.drop_index(op.f("ix_knockout_slots_resolution_observation_id"), table_name="knockout_slots")
    op.drop_index(op.f("ix_knockout_slots_match_id"), table_name="knockout_slots")
    op.drop_table("knockout_slots")
    op.drop_index(
        op.f("ix_historical_match_results_team_b_name"), table_name="historical_match_results"
    )
    op.drop_index(
        op.f("ix_historical_match_results_team_b_id"), table_name="historical_match_results"
    )
    op.drop_index(
        op.f("ix_historical_match_results_team_a_name"), table_name="historical_match_results"
    )
    op.drop_index(
        op.f("ix_historical_match_results_team_a_id"), table_name="historical_match_results"
    )
    op.drop_index(
        op.f("ix_historical_match_results_result_available_at"),
        table_name="historical_match_results",
    )
    op.drop_index(
        op.f("ix_historical_match_results_played_at"), table_name="historical_match_results"
    )
    op.drop_index(
        op.f("ix_historical_match_results_observation_id"), table_name="historical_match_results"
    )
    op.drop_index(
        op.f("ix_historical_match_results_competition"), table_name="historical_match_results"
    )
    op.drop_index(
        op.f("ix_historical_match_results_external_key"),
        table_name="historical_match_results",
    )
    op.drop_table("historical_match_results")
    op.drop_index(op.f("ix_group_standings_team_id"), table_name="group_standings")
    op.drop_index(op.f("ix_group_standings_observation_id"), table_name="group_standings")
    op.drop_index(op.f("ix_group_standings_group_id"), table_name="group_standings")
    op.drop_index(op.f("ix_group_standings_as_of"), table_name="group_standings")
    op.drop_table("group_standings")
    op.drop_index(
        op.f("ix_feature_snapshots_max_input_published_at"), table_name="feature_snapshots"
    )
    op.drop_index(
        op.f("ix_feature_snapshots_max_input_observed_at"), table_name="feature_snapshots"
    )
    op.drop_index(op.f("ix_feature_snapshots_match_id"), table_name="feature_snapshots")
    op.drop_index(op.f("ix_feature_snapshots_manifest_sha256"), table_name="feature_snapshots")
    op.drop_index(op.f("ix_feature_snapshots_data_snapshot_id"), table_name="feature_snapshots")
    op.drop_index(op.f("ix_feature_snapshots_cutoff_at"), table_name="feature_snapshots")
    op.drop_table("feature_snapshots")
    op.drop_index(op.f("ix_team_rating_snapshots_team_key"), table_name="team_rating_snapshots")
    op.drop_index(op.f("ix_team_rating_snapshots_team_id"), table_name="team_rating_snapshots")
    op.drop_index(
        op.f("ix_team_rating_snapshots_model_version"), table_name="team_rating_snapshots"
    )
    op.drop_index(
        op.f("ix_team_rating_snapshots_data_snapshot_id"), table_name="team_rating_snapshots"
    )
    op.drop_index(op.f("ix_team_rating_snapshots_as_of"), table_name="team_rating_snapshots")
    op.drop_table("team_rating_snapshots")
    op.drop_index(op.f("ix_model_versions_status"), table_name="model_versions")
    op.drop_index(op.f("ix_model_versions_published_by_user_id"), table_name="model_versions")
    op.drop_table("model_versions")
