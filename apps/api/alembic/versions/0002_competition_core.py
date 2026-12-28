"""Create provider-independent competition entities and isolated official results."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002_competition_core"
down_revision: str | None = "0001_auth_and_audit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def timestamp_columns() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "tournament_formats",
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("configuration", sa.JSON(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        *timestamp_columns(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tournament_formats")),
        sa.UniqueConstraint("name", "version", name="uq_tournament_formats_name_version"),
    )
    op.create_table(
        "teams",
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("short_name", sa.String(length=80), nullable=True),
        sa.Column("fifa_code", sa.String(length=3), nullable=True),
        sa.Column("confederation", sa.String(length=32), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        *timestamp_columns(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teams")),
        sa.UniqueConstraint("fifa_code", name="uq_teams_fifa_code"),
    )
    op.create_table(
        "venues",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("city", sa.String(length=120), nullable=True),
        sa.Column("country_code", sa.String(length=3), nullable=True),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column("altitude_meters", sa.Float(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        *timestamp_columns(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_venues")),
    )
    op.create_table(
        "tournaments",
        sa.Column("format_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("edition", sa.String(length=80), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="scheduled"),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        *timestamp_columns(),
        sa.CheckConstraint(
            "end_at IS NULL OR start_at IS NULL OR end_at >= start_at",
            name=op.f("ck_tournaments_date_order"),
        ),
        sa.ForeignKeyConstraint(
            ["format_id"],
            ["tournament_formats.id"],
            name=op.f("fk_tournaments_format_id_tournament_formats"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tournaments")),
    )
    op.create_index(op.f("ix_tournaments_format_id"), "tournaments", ["format_id"])
    op.create_table(
        "players",
        sa.Column("national_team_id", sa.Uuid(), nullable=True),
        sa.Column("display_name", sa.String(length=160), nullable=False),
        sa.Column("birth_date", sa.Date(), nullable=True),
        sa.Column("primary_position", sa.String(length=32), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        *timestamp_columns(),
        sa.ForeignKeyConstraint(
            ["national_team_id"],
            ["teams.id"],
            name=op.f("fk_players_national_team_id_teams"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_players")),
    )
    op.create_index(op.f("ix_players_national_team_id"), "players", ["national_team_id"])
    op.create_table(
        "coaches",
        sa.Column("national_team_id", sa.Uuid(), nullable=True),
        sa.Column("display_name", sa.String(length=160), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        *timestamp_columns(),
        sa.ForeignKeyConstraint(
            ["national_team_id"],
            ["teams.id"],
            name=op.f("fk_coaches_national_team_id_teams"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_coaches")),
    )
    op.create_index(op.f("ix_coaches_national_team_id"), "coaches", ["national_team_id"])
    op.create_table(
        "stages",
        sa.Column("tournament_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("stage_type", sa.String(length=32), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        *timestamp_columns(),
        sa.CheckConstraint("sequence >= 0", name=op.f("ck_stages_sequence_nonnegative")),
        sa.ForeignKeyConstraint(
            ["tournament_id"],
            ["tournaments.id"],
            name=op.f("fk_stages_tournament_id_tournaments"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stages")),
        sa.UniqueConstraint("tournament_id", "code", name="uq_stages_tournament_code"),
    )
    op.create_index(op.f("ix_stages_tournament_id"), "stages", ["tournament_id"])
    op.create_table(
        "tournament_groups",
        sa.Column("stage_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        *timestamp_columns(),
        sa.ForeignKeyConstraint(
            ["stage_id"],
            ["stages.id"],
            name=op.f("fk_tournament_groups_stage_id_stages"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tournament_groups")),
        sa.UniqueConstraint("stage_id", "code", name="uq_tournament_groups_stage_code"),
    )
    op.create_index(op.f("ix_tournament_groups_stage_id"), "tournament_groups", ["stage_id"])
    op.create_table(
        "group_memberships",
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("team_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["tournament_groups.id"],
            name=op.f("fk_group_memberships_group_id_tournament_groups"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["team_id"],
            ["teams.id"],
            name=op.f("fk_group_memberships_team_id_teams"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_group_memberships")),
        sa.UniqueConstraint("group_id", "team_id", name="uq_group_memberships_group_team"),
    )
    op.create_index(op.f("ix_group_memberships_group_id"), "group_memberships", ["group_id"])
    op.create_index(op.f("ix_group_memberships_team_id"), "group_memberships", ["team_id"])
    op.create_table(
        "matches",
        sa.Column("tournament_id", sa.Uuid(), nullable=False),
        sa.Column("stage_id", sa.Uuid(), nullable=False),
        sa.Column("group_id", sa.Uuid(), nullable=True),
        sa.Column("venue_id", sa.Uuid(), nullable=True),
        sa.Column("kickoff_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="scheduled"),
        sa.Column("round_label", sa.String(length=120), nullable=True),
        sa.Column("neutral_venue", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("id", sa.Uuid(), nullable=False),
        *timestamp_columns(),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["tournament_groups.id"],
            name=op.f("fk_matches_group_id_tournament_groups"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["stage_id"],
            ["stages.id"],
            name=op.f("fk_matches_stage_id_stages"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tournament_id"],
            ["tournaments.id"],
            name=op.f("fk_matches_tournament_id_tournaments"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["venue_id"],
            ["venues.id"],
            name=op.f("fk_matches_venue_id_venues"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_matches")),
    )
    for column in ("tournament_id", "stage_id", "group_id", "venue_id", "kickoff_at"):
        op.create_index(op.f(f"ix_matches_{column}"), "matches", [column])
    op.create_table(
        "match_participants",
        sa.Column("match_id", sa.Uuid(), nullable=False),
        sa.Column("team_id", sa.Uuid(), nullable=True),
        sa.Column("side", sa.String(length=1), nullable=False),
        sa.Column("source_slot", sa.String(length=160), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("side IN ('A', 'B')", name=op.f("ck_match_participants_valid_side")),
        sa.CheckConstraint(
            "team_id IS NOT NULL OR source_slot IS NOT NULL",
            name=op.f("ck_match_participants_team_or_source_slot"),
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name=op.f("fk_match_participants_match_id_matches"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["team_id"],
            ["teams.id"],
            name=op.f("fk_match_participants_team_id_teams"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_match_participants")),
        sa.UniqueConstraint("match_id", "side", name="uq_match_participants_match_side"),
        sa.UniqueConstraint("match_id", "team_id", name="uq_match_participants_match_team"),
    )
    op.create_index(op.f("ix_match_participants_match_id"), "match_participants", ["match_id"])
    op.create_index(op.f("ix_match_participants_team_id"), "match_participants", ["team_id"])
    op.create_table(
        "official_results",
        sa.Column("match_id", sa.Uuid(), nullable=False),
        sa.Column("score_a_90", sa.Integer(), nullable=False),
        sa.Column("score_b_90", sa.Integer(), nullable=False),
        sa.Column("score_a_extra_time", sa.Integer(), nullable=True),
        sa.Column("score_b_extra_time", sa.Integer(), nullable=True),
        sa.Column("score_a_penalties", sa.Integer(), nullable=True),
        sa.Column("score_b_penalties", sa.Integer(), nullable=True),
        sa.Column("winner_team_id", sa.Uuid(), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_reference", sa.String(length=500), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "score_a_90 >= 0 AND score_b_90 >= 0",
            name=op.f("ck_official_results_scores_90_nonnegative"),
        ),
        sa.CheckConstraint(
            "score_a_extra_time IS NULL OR score_a_extra_time >= 0",
            name=op.f("ck_official_results_score_a_extra_time_nonnegative"),
        ),
        sa.CheckConstraint(
            "score_b_extra_time IS NULL OR score_b_extra_time >= 0",
            name=op.f("ck_official_results_score_b_extra_time_nonnegative"),
        ),
        sa.CheckConstraint(
            "score_a_penalties IS NULL OR score_a_penalties >= 0",
            name=op.f("ck_official_results_score_a_penalties_nonnegative"),
        ),
        sa.CheckConstraint(
            "score_b_penalties IS NULL OR score_b_penalties >= 0",
            name=op.f("ck_official_results_score_b_penalties_nonnegative"),
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name=op.f("fk_official_results_match_id_matches"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["winner_team_id"],
            ["teams.id"],
            name=op.f("fk_official_results_winner_team_id_teams"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_official_results")),
        sa.UniqueConstraint("match_id", name="uq_official_results_match_id"),
    )
    op.create_index(op.f("ix_official_results_match_id"), "official_results", ["match_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_official_results_match_id"), table_name="official_results")
    op.drop_table("official_results")
    op.drop_index(op.f("ix_match_participants_team_id"), table_name="match_participants")
    op.drop_index(op.f("ix_match_participants_match_id"), table_name="match_participants")
    op.drop_table("match_participants")
    for column in reversed(("tournament_id", "stage_id", "group_id", "venue_id", "kickoff_at")):
        op.drop_index(op.f(f"ix_matches_{column}"), table_name="matches")
    op.drop_table("matches")
    op.drop_index(op.f("ix_group_memberships_team_id"), table_name="group_memberships")
    op.drop_index(op.f("ix_group_memberships_group_id"), table_name="group_memberships")
    op.drop_table("group_memberships")
    op.drop_index(op.f("ix_tournament_groups_stage_id"), table_name="tournament_groups")
    op.drop_table("tournament_groups")
    op.drop_index(op.f("ix_stages_tournament_id"), table_name="stages")
    op.drop_table("stages")
    op.drop_index(op.f("ix_coaches_national_team_id"), table_name="coaches")
    op.drop_table("coaches")
    op.drop_index(op.f("ix_players_national_team_id"), table_name="players")
    op.drop_table("players")
    op.drop_index(op.f("ix_tournaments_format_id"), table_name="tournaments")
    op.drop_table("tournaments")
    op.drop_table("venues")
    op.drop_table("teams")
    op.drop_table("tournament_formats")
