from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic.config import Config

from alembic import command

DATABASE_URL = os.environ.get("TEST_DATABASE_URL") or (
    os.environ.get("DATABASE_URL") if os.environ.get("APP_ENV") == "test" else None
)


@pytest.mark.integration
@pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL is not configured")
def test_postgresql_migration_round_trip() -> None:
    api_root = Path(__file__).resolve().parents[2]
    config = Config(str(api_root / "alembic.ini"))
    config.set_main_option("script_location", str(api_root / "alembic"))
    config.set_main_option("sqlalchemy.url", DATABASE_URL or "")
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    command.upgrade(config, "head")
