from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class TournamentFormat(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "tournament_formats"
    __table_args__ = (
        UniqueConstraint("name", "version", name="uq_tournament_formats_name_version"),
    )

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    configuration: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class Tournament(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "tournaments"
    __table_args__ = (
        CheckConstraint(
            "end_at IS NULL OR start_at IS NULL OR end_at >= start_at",
            name="date_order",
        ),
    )

    format_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tournament_formats.id", ondelete="RESTRICT"), index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    edition: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="scheduled", server_default=text("'scheduled'")
    )
    start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    stages: Mapped[list[Stage]] = relationship(back_populates="tournament", lazy="raise")


class Stage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "stages"
    __table_args__ = (
        UniqueConstraint("tournament_id", "code", name="uq_stages_tournament_code"),
        CheckConstraint("sequence >= 0", name="sequence_nonnegative"),
    )

    tournament_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tournaments.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    stage_type: Mapped[str] = mapped_column(String(32), nullable=False)

    tournament: Mapped[Tournament] = relationship(back_populates="stages", lazy="raise")
    groups: Mapped[list[TournamentGroup]] = relationship(back_populates="stage", lazy="raise")


class TournamentGroup(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "tournament_groups"
    __table_args__ = (UniqueConstraint("stage_id", "code", name="uq_tournament_groups_stage_code"),)

    stage_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("stages.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)

    stage: Mapped[Stage] = relationship(back_populates="groups", lazy="raise")


class Team(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "teams"
    __table_args__ = (UniqueConstraint("fifa_code", name="uq_teams_fifa_code"),)

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    short_name: Mapped[str | None] = mapped_column(String(80))
    fifa_code: Mapped[str | None] = mapped_column(String(3))
    confederation: Mapped[str | None] = mapped_column(String(32))


class GroupMembership(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "group_memberships"
    __table_args__ = (
        UniqueConstraint("group_id", "team_id", name="uq_group_memberships_group_team"),
    )

    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tournament_groups.id", ondelete="CASCADE"), nullable=False, index=True
    )
    team_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("teams.id", ondelete="RESTRICT"), nullable=False, index=True
    )


class Player(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "players"

    national_team_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("teams.id", ondelete="SET NULL"), index=True
    )
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    birth_date: Mapped[date | None] = mapped_column(Date)
    primary_position: Mapped[str | None] = mapped_column(String(32))


class Coach(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "coaches"

    national_team_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("teams.id", ondelete="SET NULL"), index=True
    )
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)


class Venue(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "venues"

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    city: Mapped[str | None] = mapped_column(String(120))
    country_code: Mapped[str | None] = mapped_column(String(3))
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    altitude_meters: Mapped[float | None] = mapped_column(Float)


class Match(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Fixture metadata only; official scores live in ``official_results``."""

    __tablename__ = "matches"

    tournament_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tournaments.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    stage_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("stages.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tournament_groups.id", ondelete="RESTRICT"), index=True
    )
    venue_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("venues.id", ondelete="SET NULL"), index=True
    )
    kickoff_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="scheduled", server_default=text("'scheduled'")
    )
    round_label: Mapped[str | None] = mapped_column(String(120))
    neutral_venue: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )

    participants: Mapped[list[MatchParticipant]] = relationship(
        back_populates="match", lazy="selectin"
    )
    official_result: Mapped[OfficialResult | None] = relationship(
        back_populates="match", uselist=False, lazy="raise"
    )


class MatchParticipant(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "match_participants"
    __table_args__ = (
        UniqueConstraint("match_id", "side", name="uq_match_participants_match_side"),
        UniqueConstraint("match_id", "team_id", name="uq_match_participants_match_team"),
        CheckConstraint("side IN ('A', 'B')", name="valid_side"),
        CheckConstraint(
            "team_id IS NOT NULL OR source_slot IS NOT NULL", name="team_or_source_slot"
        ),
    )

    match_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("matches.id", ondelete="CASCADE"), nullable=False, index=True
    )
    team_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("teams.id", ondelete="RESTRICT"), index=True
    )
    side: Mapped[str] = mapped_column(String(1), nullable=False)
    source_slot: Mapped[str | None] = mapped_column(String(160))

    match: Mapped[Match] = relationship(back_populates="participants", lazy="raise")


class OfficialResult(UUIDPrimaryKeyMixin, Base):
    """Official result isolated from normal fixture reads for anti-leakage boundaries."""

    __tablename__ = "official_results"
    __table_args__ = (
        UniqueConstraint("match_id", name="uq_official_results_match_id"),
        CheckConstraint(
            "score_a_final >= 0 AND score_b_final >= 0", name="final_scores_nonnegative"
        ),
        CheckConstraint(
            "(score_a_90 IS NULL AND score_b_90 IS NULL) OR (score_a_90 >= 0 AND score_b_90 >= 0)",
            name="scores_90_pair_nonnegative",
        ),
        CheckConstraint(
            "score_a_extra_time IS NULL OR score_a_extra_time >= 0",
            name="score_a_extra_time_nonnegative",
        ),
        CheckConstraint(
            "score_b_extra_time IS NULL OR score_b_extra_time >= 0",
            name="score_b_extra_time_nonnegative",
        ),
        CheckConstraint(
            "score_a_penalties IS NULL OR score_a_penalties >= 0",
            name="score_a_penalties_nonnegative",
        ),
        CheckConstraint(
            "score_b_penalties IS NULL OR score_b_penalties >= 0",
            name="score_b_penalties_nonnegative",
        ),
        CheckConstraint(
            "provider_result_type IS NULL OR provider_result_type >= 0",
            name="provider_result_type_nonnegative",
        ),
    )

    match_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("matches.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # The provider's full-time score is always retained. Regulation scores are
    # nullable because the FIFA calendar does not expose the 90-minute split for
    # matches decided after extra time or penalties.
    score_a_final: Mapped[int] = mapped_column(Integer, nullable=False)
    score_b_final: Mapped[int] = mapped_column(Integer, nullable=False)
    score_a_90: Mapped[int | None] = mapped_column(Integer)
    score_b_90: Mapped[int | None] = mapped_column(Integer)
    score_a_extra_time: Mapped[int | None] = mapped_column(Integer)
    score_b_extra_time: Mapped[int | None] = mapped_column(Integer)
    score_a_penalties: Mapped[int | None] = mapped_column(Integer)
    score_b_penalties: Mapped[int | None] = mapped_column(Integer)
    provider_result_type: Mapped[int | None] = mapped_column(Integer)
    winner_team_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("teams.id", ondelete="RESTRICT")
    )
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    locked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source_reference: Mapped[str | None] = mapped_column(String(500))

    match: Mapped[Match] = relationship(back_populates="official_result", lazy="raise")
