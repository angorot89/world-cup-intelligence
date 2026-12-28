from __future__ import annotations

import sys
from datetime import UTC
from typing import Any

import pytest

from app import cli


def test_cli_parser_exposes_operator_controlled_data_workflow() -> None:
    parser = cli.build_parser()

    register = parser.parse_args(["register-providers"])
    review = parser.parse_args(
        [
            "review-provider",
            "--provider-key",
            "fifa.official.calendar",
            "--reviewed-at",
            "2026-07-15T08:00:00Z",
            "--enable",
        ]
    )
    historical = parser.parse_args(
        ["sync-historical-snapshot", "--cutoff", "2026-07-15T19:00:00Z"]
    )
    current = parser.parse_args(["sync-current-data"])

    assert register.command == "register-providers"
    assert review.provider_key == "fifa.official.calendar"
    assert review.enable is True
    assert historical.cutoff == "2026-07-15T19:00:00Z"
    assert current.command == "sync-current-data"


def test_cli_rejects_naive_operator_review_timestamp() -> None:
    with pytest.raises(ValueError, match="timezone offset"):
        cli._aware_iso("2026-07-15T08:00:00")


def test_cli_normalizes_utc_timestamp() -> None:
    value = cli._aware_iso("2026-07-15T16:00:00+08:00")

    assert value.tzinfo is UTC
    assert value.isoformat() == "2026-07-15T08:00:00+00:00"


@pytest.mark.parametrize(
    ("arguments", "function_name", "expected_arguments"),
    [
        (
            ["create-admin", "--email", "admin@example.com", "--display-name", "Operator"],
            "create_admin",
            ("admin@example.com", "Operator"),
        ),
        (["register-providers"], "register_providers", ()),
        (
            [
                "review-provider",
                "--provider-key",
                "fifa.official.calendar",
                "--reviewed-at",
                "2026-07-15T08:00:00Z",
                "--enable",
            ],
            "review_provider",
            ("fifa.official.calendar", "2026-07-15T08:00:00Z"),
        ),
        (
            ["sync-historical-snapshot", "--cutoff", "2026-07-15T19:00:00Z"],
            "sync_historical_snapshot",
            ("2026-07-15T19:00:00Z",),
        ),
        (["sync-current-data"], "sync_current_data", ()),
    ],
)
def test_cli_main_dispatches_without_implicit_side_effects(
    monkeypatch: pytest.MonkeyPatch,
    arguments: list[str],
    function_name: str,
    expected_arguments: tuple[str, ...],
) -> None:
    captured: dict[str, Any] = {}

    async def command(*args: str, **kwargs: Any) -> int:
        captured["args"] = args
        captured["kwargs"] = kwargs
        return 7

    monkeypatch.setattr(cli, function_name, command)
    monkeypatch.setattr(sys, "argv", ["world-cup-api", *arguments])

    with pytest.raises(SystemExit) as exited:
        cli.main()

    assert exited.value.code == 7
    assert captured["args"] == expected_arguments
    if function_name == "review_provider":
        assert captured["kwargs"] == {"enable": True}
    else:
        assert captured["kwargs"] == {}
