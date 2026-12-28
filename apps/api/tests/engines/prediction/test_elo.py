from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.engines.prediction.elo import DynamicElo, EloConfig, EloMatch

BASE_TIME = datetime(2020, 1, 1, 15, tzinfo=UTC)


def match(
    match_id: str,
    *,
    played_at: datetime = BASE_TIME,
    delay: timedelta = timedelta(hours=2),
    home_goals: int = 2,
    away_goals: int = 0,
    importance: float = 1.0,
) -> EloMatch:
    return EloMatch(
        match_id=match_id,
        home_team_id="home",
        away_team_id="away",
        played_at=played_at,
        result_available_at=played_at + delay,
        home_goals=home_goals,
        away_goals=away_goals,
        importance=importance,
    )


def test_base_rating_and_neutral_home_expectation() -> None:
    engine = DynamicElo()
    home = engine.rating_at("home", BASE_TIME)
    away = engine.rating_at("away", BASE_TIME)

    assert home.rating == away.rating == 1500.0
    assert engine.expected_home_score(home, away, neutral_venue=True) == 0.5
    assert engine.expected_home_score(home, away) > 0.5


def test_result_is_not_visible_before_availability_cutoff() -> None:
    engine = DynamicElo()
    update = engine.update(match("m1"))

    before_result = engine.rating_at("home", BASE_TIME + timedelta(hours=1))
    at_result = engine.rating_at("home", BASE_TIME + timedelta(hours=2))
    assert before_result.rating == 1500.0
    assert before_result.source_match_id is None
    assert at_result.rating == pytest.approx(update.home_after.rating)
    assert at_result.source_match_id == "m1"


def test_updates_are_zero_sum_and_uncertainty_shrinks() -> None:
    engine = DynamicElo()
    update = engine.update(match("m1"))

    assert update.home_after.rating + update.away_after.rating == pytest.approx(3000.0)
    assert update.home_after.uncertainty < update.home_before.uncertainty
    assert update.away_after.uncertainty < update.away_before.uncertainty
    assert update.rating_delta > 0.0


def test_home_draw_costs_rating_because_home_was_favoured() -> None:
    update = DynamicElo().update(match("draw", home_goals=1, away_goals=1))
    assert update.actual_home_score == 0.5
    assert update.expected_home_score > 0.5
    assert update.rating_delta < 0.0


def test_margin_and_importance_scale_rating_change() -> None:
    narrow = DynamicElo().update(match("narrow", home_goals=1, away_goals=0))
    wide = DynamicElo().update(match("wide", home_goals=4, away_goals=0))
    important = DynamicElo().update(match("important", home_goals=1, away_goals=0, importance=2.0))

    assert wide.margin_multiplier > narrow.margin_multiplier
    assert wide.rating_delta > narrow.rating_delta
    assert important.rating_delta == pytest.approx(narrow.rating_delta * 2.0)


def test_inactivity_regresses_rating_and_increases_uncertainty() -> None:
    engine = DynamicElo(EloConfig(regression_half_life_days=100.0))
    update = engine.update(match("m1"))
    later = engine.rating_at("home", BASE_TIME + timedelta(days=100))

    assert later.rating < update.home_after.rating
    assert later.rating > 1500.0
    assert later.uncertainty > update.home_after.uncertainty


def test_confederation_offsets_change_expected_score() -> None:
    engine = DynamicElo(EloConfig(home_advantage=0.0, confederation_offsets={"A": 50.0}))
    home = engine.rating_at("home", BASE_TIME)
    away = engine.rating_at("away", BASE_TIME)
    expected = engine.expected_home_score(
        home,
        away,
        neutral_venue=True,
        home_confederation="A",
        away_confederation="B",
    )
    assert expected > 0.5


def test_history_is_dated_and_duplicate_updates_fail() -> None:
    engine = DynamicElo()
    engine.update(match("m1"))
    history = engine.history("home")

    assert len(history) == 1
    assert history[0].source_effective_at == BASE_TIME + timedelta(hours=2)
    with pytest.raises(ValueError, match="already been applied"):
        engine.update(match("m1", played_at=BASE_TIME + timedelta(days=1)))


def test_updates_require_chronological_play_and_availability() -> None:
    engine = DynamicElo()
    engine.update(match("m1"))
    with pytest.raises(ValueError, match="increasing"):
        engine.update(match("older", played_at=BASE_TIME - timedelta(days=1)))


def test_naive_datetime_is_rejected() -> None:
    naive = datetime(2020, 1, 1, 15)
    with pytest.raises(ValueError, match="timezone-aware"):
        match("naive", played_at=naive)
