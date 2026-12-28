from dataclasses import replace

import pytest

from app.engines.events import EventEngineValidationError
from tests.engines.events.conftest import team_profile


def test_xg_target_cannot_exceed_shot_ceiling() -> None:
    with pytest.raises(EventEngineValidationError, match="shot ceiling"):
        team_profile(
            "invalid",
            expected_goals_regulation=2.0,
            expected_shots_regulation=2,
            max_shot_xg=0.5,
        )


def test_zero_shots_require_zero_xg() -> None:
    with pytest.raises(EventEngineValidationError, match="both be zero"):
        team_profile(
            "invalid",
            expected_goals_regulation=0.2,
            expected_shots_regulation=0,
        )


def test_match_player_identifiers_must_be_globally_unique(match_config: object) -> None:
    duplicated = replace(match_config, team_b=replace(match_config.team_b, team_id="other"))  # type: ignore[attr-defined]
    duplicated_player = replace(
        duplicated.team_b.starters[0],  # type: ignore[attr-defined]
        player_id=duplicated.team_a.starters[0].player_id,  # type: ignore[attr-defined]
    )
    with pytest.raises(EventEngineValidationError, match="unique across"):
        replace(
            duplicated,
            team_b=replace(
                duplicated.team_b,  # type: ignore[attr-defined]
                starters=(duplicated_player, *duplicated.team_b.starters[1:]),  # type: ignore[attr-defined]
            ),
        )
