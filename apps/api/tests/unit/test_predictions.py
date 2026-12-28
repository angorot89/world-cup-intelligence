import pytest

from app.services.predictions import _knockout_draw_share


def test_knockout_draw_share_uses_frozen_ratings_and_is_symmetric() -> None:
    stronger = _knockout_draw_share(
        {"team_a": {"rating": 1_900.0}, "team_b": {"rating": 1_700.0}}
    )
    reversed_share = _knockout_draw_share(
        {"team_a": {"rating": 1_700.0}, "team_b": {"rating": 1_900.0}}
    )

    assert stronger == pytest.approx(1 - reversed_share)
    assert 0.5 < stronger <= 0.85


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"team_a": {}, "team_b": {"rating": 1_800}},
        {"team_a": {"rating": "unknown"}, "team_b": {"rating": 1_800}},
    ],
)
def test_knockout_draw_share_falls_back_to_even_when_rating_is_missing(
    values: dict[str, object],
) -> None:
    assert _knockout_draw_share(values) == 0.5
