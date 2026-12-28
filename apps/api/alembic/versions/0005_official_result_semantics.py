"""Preserve final scores without mislabeling extra-time results as regulation scores."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0005_official_result_semantics"
down_revision: str | None = "0004_intelligence_domain"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # An early, unreleased form of revision 0004 made ``external_key`` globally
    # unique.  That incorrectly prevented two provider snapshots of the same
    # historical match from coexisting.  Fresh databases never receive that
    # constraint, while this conditional cleanup keeps upgrades from those local
    # databases safe and repeatable.
    legacy_unique_constraints = [
        item
        for item in sa.inspect(op.get_bind()).get_unique_constraints(
            "historical_match_results"
        )
        if item.get("column_names") == ["external_key"] and item.get("name")
    ]
    if legacy_unique_constraints:
        with op.batch_alter_table("historical_match_results") as batch:
            for constraint in legacy_unique_constraints:
                batch.drop_constraint(str(constraint["name"]), type_="unique")

    op.add_column("official_results", sa.Column("score_a_final", sa.Integer(), nullable=True))
    op.add_column("official_results", sa.Column("score_b_final", sa.Integer(), nullable=True))
    op.add_column(
        "official_results", sa.Column("provider_result_type", sa.Integer(), nullable=True)
    )
    op.execute(
        sa.text(
            "UPDATE official_results SET score_a_final = score_a_90, score_b_final = score_b_90"
        )
    )
    with op.batch_alter_table("official_results") as batch:
        batch.drop_constraint(op.f("ck_official_results_scores_90_nonnegative"), type_="check")
        batch.alter_column("score_a_final", existing_type=sa.Integer(), nullable=False)
        batch.alter_column("score_b_final", existing_type=sa.Integer(), nullable=False)
        batch.alter_column("score_a_90", existing_type=sa.Integer(), nullable=True)
        batch.alter_column("score_b_90", existing_type=sa.Integer(), nullable=True)
        batch.create_check_constraint(
            op.f("ck_official_results_final_scores_nonnegative"),
            "score_a_final >= 0 AND score_b_final >= 0",
        )
        batch.create_check_constraint(
            op.f("ck_official_results_scores_90_pair_nonnegative"),
            "(score_a_90 IS NULL AND score_b_90 IS NULL) OR (score_a_90 >= 0 AND score_b_90 >= 0)",
        )
        batch.create_check_constraint(
            op.f("ck_official_results_provider_result_type_nonnegative"),
            "provider_result_type IS NULL OR provider_result_type >= 0",
        )


def downgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE official_results SET "
            "score_a_90 = COALESCE(score_a_90, score_a_final), "
            "score_b_90 = COALESCE(score_b_90, score_b_final)"
        )
    )
    with op.batch_alter_table("official_results") as batch:
        batch.drop_constraint(
            op.f("ck_official_results_provider_result_type_nonnegative"), type_="check"
        )
        batch.drop_constraint(op.f("ck_official_results_scores_90_pair_nonnegative"), type_="check")
        batch.drop_constraint(op.f("ck_official_results_final_scores_nonnegative"), type_="check")
        batch.alter_column("score_b_90", existing_type=sa.Integer(), nullable=False)
        batch.alter_column("score_a_90", existing_type=sa.Integer(), nullable=False)
        batch.create_check_constraint(
            op.f("ck_official_results_scores_90_nonnegative"),
            "score_a_90 >= 0 AND score_b_90 >= 0",
        )
    op.drop_column("official_results", "provider_result_type")
    op.drop_column("official_results", "score_b_final")
    op.drop_column("official_results", "score_a_final")
