from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.core.errors import AppError
from app.engines.events import DetailedEventEngine, DetailedMatchConfig
from app.services.features import (
    HistoricalFeatureMatch,
    canonical_team_key,
    derive_baseline_features,
)
from app.services.simulations import _team_profile

CUTOFF = datetime(2026, 7, 15, 12, tzinfo=UTC)


def _result(
    index: int,
    team_a: str,
    team_b: str,
    score_a: int,
    score_b: int,
    *,
    played_at: datetime | None = None,
    available_at: datetime | None = None,
) -> HistoricalFeatureMatch:
    played = played_at or datetime(2024, 1, 1, tzinfo=UTC) + timedelta(days=index * 10)
    return HistoricalFeatureMatch(
        observation_id=uuid.uuid5(uuid.NAMESPACE_URL, f"observation:{index}"),
        external_key=f"match-{index}",
        played_at=played,
        result_available_at=available_at or played + timedelta(days=1),
        team_a_name=team_a,
        team_b_name=team_b,
        score_a=score_a,
        score_b=score_b,
        neutral_venue=True,
        importance=1.0,
        published_at=played + timedelta(days=1),
        first_observed_at=played + timedelta(days=2),
    )


def _history() -> list[HistoricalFeatureMatch]:
    return [
        _result(1, "England", "France", 2, 1),
        _result(2, "Argentina", "Brazil", 1, 0),
        _result(3, "Germany", "England", 0, 1),
        _result(4, "Uruguay", "Argentina", 1, 2),
        _result(5, "England", "Spain", 1, 1),
        _result(6, "Argentina", "Colombia", 3, 0),
        _result(7, "Netherlands", "England", 2, 2),
        _result(8, "Brazil", "Argentina", 0, 0),
    ]


def test_team_name_reconciliation_is_explicit_and_accent_insensitive() -> None:
    assert canonical_team_key("Korea Republic") == canonical_team_key("South Korea")
    assert canonical_team_key("Côte d'Ivoire") == canonical_team_key("Ivory Coast")
    assert canonical_team_key("USA") == canonical_team_key("United States")


def test_feature_derivation_is_deterministic_and_excludes_future_outcome_poison() -> None:
    history = _history()
    baseline = derive_baseline_features(
        history,
        team_a_name="England",
        team_b_name="Argentina",
        cutoff_at=CUTOFF,
        neutral_venue=True,
    )
    poisoned = derive_baseline_features(
        [
            *history,
            _result(
                99,
                "England",
                "Argentina",
                99,
                0,
                played_at=CUTOFF + timedelta(minutes=1),
                available_at=CUTOFF + timedelta(days=1),
            ),
        ],
        team_a_name="England",
        team_b_name="Argentina",
        cutoff_at=CUTOFF,
        neutral_venue=True,
    )

    assert poisoned.values == baseline.values
    assert poisoned.lineage == baseline.lineage
    expected = baseline.values["expected_goals"]
    assert 0.2 <= expected["team_a"] <= 4.5
    assert 0.2 <= expected["team_b"] <= 4.5
    assert baseline.values["team_a"]["rating_matches"] >= 3
    assert baseline.values["team_b"]["rating_matches"] >= 3


def test_feature_derivation_fails_closed_without_team_history() -> None:
    with pytest.raises(AppError, match="At least three historical results"):
        derive_baseline_features(
            [_result(1, "England", "France", 1, 0)],
            team_a_name="England",
            team_b_name="Argentina",
            cutoff_at=CUTOFF,
            neutral_venue=True,
        )


def test_feature_output_drives_detailed_engine_with_anonymous_model_roles() -> None:
    derived = derive_baseline_features(
        _history(),
        team_a_name="England",
        team_b_name="Argentina",
        cutoff_at=CUTOFF,
        neutral_venue=True,
        knockout=True,
    )
    event_input = derived.values["event_engine"]
    assert event_input["input_classification"] == "model_generated_anonymous_roles"
    assert event_input["uses_confirmed_players"] is False
    assert all(
        player["player_id"].startswith("anonymous:")
        for side in ("team_a", "team_b")
        for player in event_input[side]["starters"]
    )

    replay = DetailedEventEngine().simulate(
        DetailedMatchConfig(
            match_id="feature-contract",
            team_a=_team_profile(event_input["team_a"]),
            team_b=_team_profile(event_input["team_b"]),
            seed=2026,
            knockout=event_input["knockout"],
        )
    )
    assert replay.events
    simulated_xg = replay.statistics["england"].expected_goals
    regulation_xg = event_input["team_a"]["expected_goals_regulation"]
    extra_time_xg = event_input["team_a"]["expected_goals_extra_time"]
    assert simulated_xg == pytest.approx(regulation_xg) or simulated_xg == pytest.approx(
        regulation_xg + extra_time_xg
    )
