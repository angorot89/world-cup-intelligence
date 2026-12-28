from app.services.health import HealthService


def test_expected_migration_head_is_latest_revision() -> None:
    assert HealthService.expected_migration_head() == "0005_official_result_semantics"
