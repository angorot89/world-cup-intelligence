from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from httpx import AsyncClient

from app.ingestion.bootstrap import BootstrapMaterializationService
from app.ingestion.service import IngestionService
from app.models.competition import (
    Match,
    MatchParticipant,
    OfficialResult,
    Stage,
    Team,
    Tournament,
    TournamentFormat,
)
from app.models.intelligence import FeatureSnapshot, ModelVersion
from app.models.provenance import (
    DataConflict,
    DataProvider,
    DataSnapshot,
    LeakageValidation,
)
from app.schemas.provenance import (
    FetchPlan,
    NormalizedObservationInput,
    ObservationDataClass,
    PublicationTimeQuality,
)
from tests.conftest import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    VIEWER_EMAIL,
    VIEWER_PASSWORD,
    bearer_headers,
)
from tests.data.helpers import MemoryArchive, TestFixtureAdapter, register_test_provider


async def _seed_prediction_fixture(
    application: Any, *, regulation_score_available: bool = True
) -> dict[str, uuid.UUID]:
    ids = {
        key: uuid.uuid4()
        for key in (
            "format",
            "tournament",
            "stage",
            "team_a",
            "team_b",
            "match",
            "snapshot",
            "feature",
            "model",
            "leakage",
        )
    }
    kickoff = datetime(2026, 1, 20, 18, tzinfo=UTC)
    cutoff = kickoff - timedelta(days=1)
    async with application.state.database.session_factory() as session:
        tournament_format = TournamentFormat(
            id=ids["format"],
            name="TEST_FIXTURE: format",
            version=1,
            configuration={"fixture": "TEST_FIXTURE"},
        )
        tournament = Tournament(
            id=ids["tournament"],
            format_id=ids["format"],
            name="TEST_FIXTURE World Cup",
            edition="TEST_FIXTURE:2026",
            status="completed",
            start_at=kickoff - timedelta(days=10),
            end_at=kickoff + timedelta(days=10),
        )
        stage = Stage(
            id=ids["stage"],
            tournament_id=ids["tournament"],
            code="TEST_FIXTURE_GROUP",
            name="TEST_FIXTURE Group Stage",
            sequence=1,
            stage_type="group",
        )
        team_a = Team(
            id=ids["team_a"],
            name="TEST_FIXTURE Alpha",
            short_name="Alpha",
            fifa_code="TFA",
            confederation="TEST",
        )
        team_b = Team(
            id=ids["team_b"],
            name="TEST_FIXTURE Bravo",
            short_name="Bravo",
            fifa_code="TFB",
            confederation="TEST",
        )
        match = Match(
            id=ids["match"],
            tournament_id=ids["tournament"],
            stage_id=ids["stage"],
            kickoff_at=kickoff,
            status="completed",
            round_label="TEST_FIXTURE Round",
            neutral_venue=True,
        )
        session.add_all([tournament_format, tournament, stage, team_a, team_b, match])
        session.add_all(
            [
                MatchParticipant(match_id=ids["match"], team_id=ids["team_a"], side="A"),
                MatchParticipant(match_id=ids["match"], team_id=ids["team_b"], side="B"),
            ]
        )
        snapshot = DataSnapshot(
            id=ids["snapshot"],
            purpose="TEST_FIXTURE:prediction",
            cutoff_at=cutoff,
            effective_at=cutoff,
            knowledge_mode="as_known",
            target_match_id=ids["match"],
            feature_definition_versions={"expected_goals": "TEST_FIXTURE:v1"},
            code_version="TEST_FIXTURE:code",
            configuration_hash="a" * 64,
            completeness_report={
                "ratio": 1.0,
                "missing_fact_types": [],
                "synthetic_test_data": True,
            },
            manifest={"fixture": "TEST_FIXTURE", "observations": []},
            manifest_sha256="b" * 64,
        )
        feature = FeatureSnapshot(
            id=ids["feature"],
            data_snapshot_id=ids["snapshot"],
            match_id=ids["match"],
            cutoff_at=cutoff,
            definition_versions={"expected_goals": "TEST_FIXTURE:v1"},
            values={
                "expected_goals": {"team_a": 1.6, "team_b": 0.9},
                "normalized_rating_uncertainty": 0.2,
            },
            lineage=[{"fixture": "TEST_FIXTURE"}],
            manifest_sha256="c" * 64,
            max_input_published_at=cutoff - timedelta(hours=1),
            max_input_observed_at=cutoff - timedelta(hours=1),
        )
        model = ModelVersion(
            id=ids["model"],
            name="TEST_FIXTURE Poisson",
            version="TEST_FIXTURE:v1",
            engine_type="dixon_coles",
            status="validated",
            training_cutoff_at=cutoff - timedelta(days=1),
            configuration={"max_goals": 8, "rho": -0.08},
            metrics={"calibration_support": 0.8},
            code_revision="TEST_FIXTURE:code",
        )
        leakage = LeakageValidation(
            id=ids["leakage"],
            snapshot_id=ids["snapshot"],
            rules_version="TEST_FIXTURE:v1",
            passed=True,
            failures=[],
            input_evidence={"fixture": "TEST_FIXTURE"},
            validation_sha256="d" * 64,
            pass_sha256="d" * 64,
        )
        official = OfficialResult(
            match_id=ids["match"],
            score_a_final=2,
            score_b_final=1,
            score_a_90=2 if regulation_score_available else None,
            score_b_90=1 if regulation_score_available else None,
            score_a_extra_time=None if regulation_score_available else 2,
            score_b_extra_time=None if regulation_score_available else 1,
            provider_result_type=1 if regulation_score_available else 3,
            winner_team_id=ids["team_a"],
            confirmed_at=kickoff + timedelta(hours=2),
            locked_at=kickoff + timedelta(hours=2),
            source_reference="TEST_FIXTURE:official-result",
        )
        session.add_all([snapshot, feature, model, leakage, official])
        await session.commit()
    return ids


async def test_prediction_simulation_and_blind_reveal_are_source_snapshot_backed(
    application: Any,
    client: AsyncClient,
) -> None:
    ids = await _seed_prediction_fixture(application)
    headers = await bearer_headers(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    command_headers = {**headers, "Idempotency-Key": "TEST_FIXTURE-command-0001"}

    match_response = await client.get(f"/api/v1/matches/{ids['match']}")
    assert match_response.status_code == 200
    assert match_response.json()["score"] == {
        "scoreAFinal": 2,
        "scoreBFinal": 1,
        "scoreA90": 2,
        "scoreB90": 1,
        "scoreAExtraTime": None,
        "scoreBExtraTime": None,
        "scoreAPenalties": None,
        "scoreBPenalties": None,
        "providerResultType": 1,
        "confirmedAt": "2026-01-20T20:00:00Z",
    }
    head_to_head = await client.get(f"/api/v1/matches/{ids['match']}/head-to-head")
    assert head_to_head.status_code == 200
    assert head_to_head.json()["items"] == []
    assert head_to_head.json()["coverageGaps"][0]["code"] == (
        "head_to_head_data_unavailable"
    )
    lineups = await client.get(f"/api/v1/matches/{ids['match']}/lineups")
    assert lineups.status_code == 200
    assert lineups.json()["items"] == []
    assert lineups.json()["coverageGaps"][0]["code"] == "lineup_data_unavailable"
    availability = await client.get(f"/api/v1/matches/{ids['match']}/availability")
    assert availability.status_code == 200
    assert availability.json()["items"] == []
    assert availability.json()["coverageGaps"][0]["code"] == (
        "availability_data_unavailable"
    )

    prediction_response = await client.post(
        f"/api/v1/matches/{ids['match']}/predict",
        headers=command_headers,
        json={
            "featureSnapshotId": str(ids["feature"]),
            "modelVersionId": str(ids["model"]),
            "seed": 2026,
            "publish": True,
            "publicationReason": "TEST_FIXTURE validated publication",
        },
    )
    assert prediction_response.status_code == 201, prediction_response.text
    prediction = prediction_response.json()
    assert prediction["knowledgeMode"] == "as_known"
    assert abs(sum(prediction["probabilities"].values()) - 1.0) < 1e-10
    assert prediction["dataCompleteness"] > 0.9
    assert prediction["scorelineDistribution"]
    repeated_prediction = await client.post(
        f"/api/v1/matches/{ids['match']}/predict",
        headers={**headers, "Idempotency-Key": "TEST_FIXTURE-command-0001-repeat"},
        json={
            "featureSnapshotId": str(ids["feature"]),
            "modelVersionId": str(ids["model"]),
            "seed": 2026,
            "publish": True,
            "publicationReason": "TEST_FIXTURE validated publication",
        },
    )
    assert repeated_prediction.status_code == 201
    assert repeated_prediction.json()["id"] == prediction["id"]

    simulation_response = await client.post(
        f"/api/v1/matches/{ids['match']}/simulate",
        headers={**headers, "Idempotency-Key": "TEST_FIXTURE-command-0002"},
        json={
            "predictionId": prediction["id"],
            "seed": 2026,
            "iterations": 1000,
        },
    )
    assert simulation_response.status_code == 202, simulation_response.text
    simulation_id = simulation_response.json()["jobId"]
    replayed_command = await client.post(
        f"/api/v1/matches/{ids['match']}/simulate",
        headers={**headers, "Idempotency-Key": "TEST_FIXTURE-command-0002"},
        json={
            "predictionId": prediction["id"],
            "seed": 2026,
            "iterations": 1000,
        },
    )
    assert replayed_command.status_code == 202
    assert replayed_command.json()["jobId"] == simulation_id
    conflicting_command = await client.post(
        f"/api/v1/matches/{ids['match']}/simulate",
        headers={**headers, "Idempotency-Key": "TEST_FIXTURE-command-0002"},
        json={
            "predictionId": prediction["id"],
            "seed": 2026,
            "iterations": 1001,
        },
    )
    assert conflicting_command.status_code == 409
    assert conflicting_command.json()["code"] == "idempotency_key_reused"
    simulation_detail = await client.get(f"/api/v1/simulations/{simulation_id}")
    assert simulation_detail.status_code == 200
    simulation = simulation_detail.json()
    assert simulation["status"] == "completed"
    assert simulation["seed"] == 2026
    assert simulation["result"]["simulations"] == 1000
    sampled_total = sum(
        simulation["result"][key]["successes"] for key in ("home_win", "draw", "away_win")
    )
    assert sampled_total == 1000

    candidates = await client.get("/api/v1/backtests/matches", headers=headers)
    assert candidates.status_code == 200
    serialized_candidate = str(candidates.json())
    assert "scoreA" not in serialized_candidate
    assert "scoreB" not in serialized_candidate

    backtest_response = await client.post(
        "/api/v1/backtests",
        headers={**headers, "Idempotency-Key": "TEST_FIXTURE-command-0003"},
        json={
            "matchId": str(ids["match"]),
            "predictionId": prediction["id"],
            "knowledgeMode": "as_known",
        },
    )
    assert backtest_response.status_code == 201, backtest_response.text
    backtest = backtest_response.json()
    assert backtest["state"] == "locked"
    assert "scoreA90" not in str(backtest)

    locked_evaluation = await client.get(
        f"/api/v1/backtests/{backtest['id']}/evaluation", headers=headers
    )
    assert locked_evaluation.status_code == 409
    reveal_response = await client.post(
        f"/api/v1/backtests/{backtest['id']}/reveal",
        headers={**headers, "Idempotency-Key": "TEST_FIXTURE-command-0004"},
    )
    assert reveal_response.status_code == 200, reveal_response.text
    assert reveal_response.json()["metrics"]["outcome"] == "home-win"


async def test_backtest_reveal_fails_closed_without_a_regulation_score(
    application: Any,
    client: AsyncClient,
) -> None:
    ids = await _seed_prediction_fixture(application, regulation_score_available=False)
    headers = await bearer_headers(client, ADMIN_EMAIL, ADMIN_PASSWORD)

    prediction_response = await client.post(
        f"/api/v1/matches/{ids['match']}/predict",
        headers={**headers, "Idempotency-Key": "TEST_FIXTURE-et-prediction"},
        json={
            "featureSnapshotId": str(ids["feature"]),
            "modelVersionId": str(ids["model"]),
            "seed": 2026,
            "publish": False,
        },
    )
    assert prediction_response.status_code == 201, prediction_response.text

    backtest_response = await client.post(
        "/api/v1/backtests",
        headers={**headers, "Idempotency-Key": "TEST_FIXTURE-et-backtest"},
        json={
            "matchId": str(ids["match"]),
            "predictionId": prediction_response.json()["id"],
            "knowledgeMode": "as_known",
        },
    )
    assert backtest_response.status_code == 201, backtest_response.text
    backtest_id = backtest_response.json()["id"]

    reveal_response = await client.post(
        f"/api/v1/backtests/{backtest_id}/reveal",
        headers={**headers, "Idempotency-Key": "TEST_FIXTURE-et-reveal"},
    )
    assert reveal_response.status_code == 409
    problem = reveal_response.json()
    assert problem["code"] == "regulation_score_unavailable"
    assert problem["metadata"] == {
        "missing": ["official_result.score_a_90", "official_result.score_b_90"],
        "providerResultType": 3,
    }

    still_blind = await client.get(f"/api/v1/backtests/{backtest_id}", headers=headers)
    assert still_blind.status_code == 200
    assert still_blind.json()["state"] == "locked"


async def test_product_lists_are_empty_and_admin_provider_route_preserves_rbac(
    application: Any,
    client: AsyncClient,
) -> None:
    tournaments = await client.get("/api/v1/tournaments")
    matches = await client.get("/api/v1/matches")
    assert tournaments.json() == {"items": [], "total": 0, "page": 1, "pageSize": 25}
    assert matches.json() == {"items": [], "total": 0, "page": 1, "pageSize": 25}

    provider_id = uuid.uuid4()
    conflict_id = uuid.uuid4()
    evidence_id = uuid.uuid4()
    async with application.state.database.session_factory() as session:
        provider = DataProvider(
            id=provider_id,
            key="test.fixture.product-api",
            display_name="TEST_FIXTURE Product API provider",
            kind="open",
            priority=100,
            environment_scope="test",
            enabled=False,
            capabilities={"fixture": "TEST_FIXTURE"},
            entity_namespace="TEST_FIXTURE",
            temporal_semantics={"fixture": "TEST_FIXTURE"},
            license_name="TEST_FIXTURE only",
            adapter_version="TEST_FIXTURE:v1",
            requests_per_minute=1,
            cache_ttl_seconds=0,
        )
        conflict = DataConflict(
            id=conflict_id,
            provider_id=provider_id,
            source_id=None,
            entity_type="team",
            external_entity_id="TEST_FIXTURE:team-conflict",
            fact_type="team.identity",
            competing_claims=[
                {
                    "observation_id": str(evidence_id),
                    "claim": "TEST_FIXTURE conflicting identity",
                }
            ],
            status="open",
        )
        session.add_all([provider, conflict])
        await session.commit()

    viewer_headers = await bearer_headers(client, VIEWER_EMAIL, VIEWER_PASSWORD)
    denied = await client.get("/api/v1/admin/providers", headers=viewer_headers)
    assert denied.status_code == 403

    admin_headers = await bearer_headers(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    allowed = await client.get("/api/v1/admin/providers", headers=admin_headers)
    assert allowed.status_code == 200
    payload = allowed.json()
    assert payload["total"] == 1
    assert payload["items"][0]["key"] == "test.fixture.product-api"
    assert payload["items"][0]["enabled"] is False

    conflicts = await client.get("/api/v1/admin/data-conflicts", headers=admin_headers)
    assert conflicts.status_code == 200
    assert conflicts.json()["items"][0]["id"] == str(conflict_id)
    resolution = await client.patch(
        f"/api/v1/admin/data-conflicts/{conflict_id}",
        headers={**admin_headers, "Idempotency-Key": "TEST_FIXTURE-conflict-resolution"},
        json={
            "status": "resolved",
            "policy": "manual_review",
            "policyVersion": "TEST_FIXTURE:v1",
            "selectedObservationIds": [str(evidence_id)],
            "reason": "TEST_FIXTURE evidence reviewed by administrator",
        },
    )
    assert resolution.status_code == 200, resolution.text
    assert resolution.json()["conflictStatus"] == "resolved"
    assert resolution.json()["selectedObservationIds"] == [str(evidence_id)]
    closed_again = await client.patch(
        f"/api/v1/admin/data-conflicts/{conflict_id}",
        headers={**admin_headers, "Idempotency-Key": "TEST_FIXTURE-conflict-repeat"},
        json={
            "status": "dismissed",
            "policy": "manual_review",
            "policyVersion": "TEST_FIXTURE:v1",
            "reason": "TEST_FIXTURE duplicate resolution",
        },
    )
    assert closed_again.status_code == 409
    assert closed_again.json()["code"] == "data_conflict_closed"

    model_response = await client.post(
        "/api/v1/admin/model-versions",
        headers={**admin_headers, "Idempotency-Key": "TEST_FIXTURE-model-register"},
        json={
            "name": "TEST_FIXTURE admin model",
            "version": "TEST_FIXTURE:v1",
            "engineType": "dixon_coles",
            "status": "validated",
            "trainingCutoffAt": "2026-01-01T00:00:00Z",
            "configuration": {"maxGoals": 8},
            "metrics": {"brier": 0.42, "fixture": "TEST_FIXTURE"},
            "codeRevision": "TEST_FIXTURE:code",
        },
    )
    assert model_response.status_code == 201, model_response.text
    model = model_response.json()
    assert model["status"] == "validated"
    published = await client.post(
        f"/api/v1/admin/model-versions/{model['id']}/publish",
        headers={**admin_headers, "Idempotency-Key": "TEST_FIXTURE-model-publish"},
    )
    assert published.status_code == 200, published.text
    assert published.json()["status"] == "published"
    assert published.json()["publishedByUserId"] is not None


async def test_reconstructed_prediction_allows_later_observation_of_verified_public_input(
    application: Any,
    client: AsyncClient,
) -> None:
    ids = await _seed_prediction_fixture(application)
    reconstructed_snapshot_id = uuid.uuid4()
    reconstructed_feature_id = uuid.uuid4()
    cutoff = datetime(2026, 1, 19, 18, tzinfo=UTC)
    async with application.state.database.session_factory() as session:
        session.add(
            DataSnapshot(
                id=reconstructed_snapshot_id,
                purpose="TEST_FIXTURE:reconstructed",
                cutoff_at=cutoff,
                effective_at=cutoff,
                knowledge_mode="reconstructed",
                target_match_id=ids["match"],
                feature_definition_versions={"expected_goals": "TEST_FIXTURE:v1"},
                code_version="TEST_FIXTURE:code",
                configuration_hash="e" * 64,
                completeness_report={
                    "ratio": 1.0,
                    "missing_fact_types": [],
                    "synthetic_test_data": True,
                },
                manifest={"fixture": "TEST_FIXTURE", "observations": []},
                manifest_sha256="f" * 64,
            )
        )
        session.add(
            FeatureSnapshot(
                id=reconstructed_feature_id,
                data_snapshot_id=reconstructed_snapshot_id,
                match_id=ids["match"],
                cutoff_at=cutoff,
                definition_versions={"expected_goals": "TEST_FIXTURE:v1"},
                values={
                    "expected_goals": {"team_a": 1.5, "team_b": 1.1},
                    "normalized_rating_uncertainty": 0.2,
                },
                lineage=[{"fixture": "TEST_FIXTURE:reconstructed"}],
                manifest_sha256="1" * 64,
                max_input_published_at=cutoff - timedelta(hours=1),
                max_input_observed_at=cutoff + timedelta(days=5),
            )
        )
        session.add(
            LeakageValidation(
                snapshot_id=reconstructed_snapshot_id,
                rules_version="TEST_FIXTURE:v1",
                passed=True,
                failures=[],
                input_evidence={"fixture": "TEST_FIXTURE:reconstructed"},
                validation_sha256="2" * 64,
                pass_sha256="2" * 64,
            )
        )
        await session.commit()

    headers = await bearer_headers(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    response = await client.post(
        f"/api/v1/matches/{ids['match']}/predict",
        headers={**headers, "Idempotency-Key": "TEST_FIXTURE-reconstructed"},
        json={
            "featureSnapshotId": str(reconstructed_feature_id),
            "modelVersionId": str(ids["model"]),
            "seed": 2026,
            "publish": False,
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["knowledgeMode"] == "reconstructed"


async def test_backtest_without_prediction_auto_prepares_from_reconstructed_pinned_history(
    application: Any,
    client: AsyncClient,
) -> None:
    ids = await _seed_prediction_fixture(application)
    history = (
        ("2024-01-01", "TEST_FIXTURE Alpha", "TEST_FIXTURE X1", 2, 0),
        ("2024-02-01", "TEST_FIXTURE X2", "TEST_FIXTURE Alpha", 1, 1),
        ("2024-03-01", "TEST_FIXTURE Alpha", "TEST_FIXTURE X3", 1, 0),
        ("2024-04-01", "TEST_FIXTURE X4", "TEST_FIXTURE Alpha", 0, 2),
        ("2024-01-15", "TEST_FIXTURE Bravo", "TEST_FIXTURE Y1", 1, 0),
        ("2024-02-15", "TEST_FIXTURE Y2", "TEST_FIXTURE Bravo", 2, 1),
        ("2024-03-15", "TEST_FIXTURE Bravo", "TEST_FIXTURE Y3", 3, 1),
        ("2024-04-15", "TEST_FIXTURE Y4", "TEST_FIXTURE Bravo", 0, 0),
    )
    archive = MemoryArchive()
    async with application.state.database.session_factory() as session:
        provider, source, parser = await register_test_provider(session)
        ingestion = IngestionService(session, archive, allow_test_fixtures=True)
        for index, (date_text, team_a, team_b, score_a, score_b) in enumerate(history):
            played_at = datetime.fromisoformat(date_text).replace(tzinfo=UTC)
            external_id = hashlib.sha256(
                f"TEST_FIXTURE:{date_text}:{team_a}:{team_b}".encode()
            ).hexdigest()
            observation = NormalizedObservationInput(
                provider_entity_type="historical_match",
                provider_entity_id=external_id,
                claim_key=f"TEST_FIXTURE:historical:{external_id}",
                fact_type="match.historical_result",
                data_class=ObservationDataClass.OUTCOME,
                payload={
                    "match_date": date_text,
                    "home_team": team_a,
                    "away_team": team_b,
                    "home_score": score_a,
                    "away_score": score_b,
                    "tournament": "TEST_FIXTURE Cup",
                    "city": "TEST_FIXTURE City",
                    "country": "TEST_FIXTURE Country",
                    "neutral": True,
                },
                source_event_at=played_at,
                published_at=played_at + timedelta(days=1),
                publication_time_quality=PublicationTimeQuality.VERIFIED,
                valid_from=played_at,
                is_synthetic=True,
                fixture_label=f"TEST_FIXTURE:historical:{index}",
            )
            await ingestion.ingest(
                TestFixtureAdapter(
                    body=f'{{"TEST_FIXTURE":{index}}}'.encode(),
                    fetched_at=datetime(2026, 2, 1, tzinfo=UTC),
                    observations=(observation,),
                ),
                source_id=source.id,
                parser_version_id=parser.id,
                plan=FetchPlan(
                    resource_key=f"TEST_FIXTURE:history:{index}",
                    path=f"/TEST_FIXTURE/history/{index}",
                ),
            )
        await BootstrapMaterializationService(
            session, archive, allow_test_fixtures=True
        ).materialize(provider_id=provider.id, source_id=source.id)
        await session.commit()

    headers = await bearer_headers(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    response = await client.post(
        "/api/v1/backtests",
        headers={**headers, "Idempotency-Key": "TEST_FIXTURE-auto-backtest"},
        json={
            "matchId": str(ids["match"]),
            "knowledgeMode": "reconstructed",
            "seed": 2026,
        },
    )
    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["state"] == "locked"
    assert payload["prediction"]["knowledgeMode"] == "reconstructed"
    assert payload["prediction"]["cutoffAt"] == "2026-01-20T18:00:00Z"
