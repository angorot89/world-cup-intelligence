from __future__ import annotations

from dataclasses import replace

import pytest

from app.engines.events import (
    DetailedMatchConfig,
    FormationSlot,
    PlayerProfile,
    TeamProfile,
)

ROLES = ("GK", "DF", "DF", "DF", "DF", "MF", "MF", "MF", "FW", "FW", "FW")
FORMATION = (
    FormationSlot("GK", 6, 34),
    FormationSlot("DF", 25, 9),
    FormationSlot("DF", 22, 26),
    FormationSlot("DF", 22, 42),
    FormationSlot("DF", 25, 59),
    FormationSlot("MF", 45, 18),
    FormationSlot("MF", 40, 34),
    FormationSlot("MF", 45, 50),
    FormationSlot("FW", 68, 12),
    FormationSlot("FW", 72, 34),
    FormationSlot("FW", 68, 56),
)


def players(team_id: str, *, starters: bool) -> tuple[PlayerProfile, ...]:
    roles = ROLES if starters else ("GK", "DF", "DF", "MF", "MF", "FW", "FW")
    offset = 0 if starters else 20
    return tuple(
        PlayerProfile(
            player_id=f"{team_id}-p{offset + index + 1}",
            shirt_number=offset + index + 1,
            role=role,
            pass_skill=0.9 if role != "GK" else 0.8,
            shot_weight={"GK": 0.01, "DF": 0.3, "MF": 0.8, "FW": 1.5}[role],
            foul_tendency={"GK": 0.05, "DF": 0.6, "MF": 0.4, "FW": 0.2}[role],
            penalty_conversion={"GK": 0.55, "DF": 0.68, "MF": 0.75, "FW": 0.8}[role],
            stamina=0.85,
        )
        for index, role in enumerate(roles)
    )


def team_profile(team_id: str, **updates: object) -> TeamProfile:
    profile = TeamProfile(
        team_id=team_id,
        starters=players(team_id, starters=True),
        bench=players(team_id, starters=False),
        formation=FORMATION,
        expected_goals_regulation=1.4,
        expected_shots_regulation=10,
        expected_goals_extra_time=0.3,
        expected_shots_extra_time=3,
        max_shot_xg=0.5,
        possession_strength=1.0,
        pass_accuracy_base=0.93,
        foul_probability=0.08,
        yellow_probability_per_foul=0.45,
        red_probability_per_foul=0.02,
        corner_probability=0.06,
        non_goal_on_target_probability=0.35,
        blocked_shot_corner_probability=0.25,
        penalty_save_probability=0.18,
    )
    return replace(profile, **updates)


@pytest.fixture
def match_config() -> DetailedMatchConfig:
    return DetailedMatchConfig(
        match_id="test-match",
        team_a=team_profile("alpha"),
        team_b=team_profile("bravo", expected_goals_regulation=1.1),
        seed=2026,
        knockout=False,
    )
