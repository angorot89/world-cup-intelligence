from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from app.core.errors import AppError
from app.engines.prediction import (
    CompletenessInput,
    assess_confidence,
    build_score_matrix,
)
from app.ingestion.hashing import canonical_sha256
from app.models.auth import User
from app.models.intelligence import MatchPrediction, PredictionPublication
from app.repositories.product import ProductRepository
from app.schemas.product import PredictionCreate, PredictionRead
from app.schemas.provenance import KnowledgeMode
from app.services.audit import AuditService
from app.services.product_queries import ProductQueryService, not_found, prerequisites_missing


def _finite_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        raise prerequisites_missing(
            "The feature snapshot does not contain model-ready expected goals",
            missing=[field],
        )
    converted = float(value)
    if not math.isfinite(converted) or converted < 0:
        raise AppError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="invalid_feature_snapshot",
            title="Invalid feature snapshot",
            detail=f"{field} must be finite and non-negative",
        )
    return converted


def _unit_number(value: object, field: str, default: float) -> float:
    if value is None:
        return default
    converted = _finite_number(value, field)
    if converted > 1:
        raise AppError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="invalid_feature_snapshot",
            title="Invalid feature snapshot",
            detail=f"{field} must be in [0, 1]",
        )
    return converted


def _expected_goals(values: dict[str, Any]) -> tuple[float, float]:
    payload = values.get("expected_goals", values.get("expectedGoals"))
    if not isinstance(payload, dict):
        raise prerequisites_missing(
            "The feature snapshot has no expected-goals engine input",
            missing=["expected_goals.team_a", "expected_goals.team_b"],
        )
    team_a = payload.get("team_a", payload.get("teamA"))
    team_b = payload.get("team_b", payload.get("teamB"))
    return (
        _finite_number(team_a, "expected_goals.team_a"),
        _finite_number(team_b, "expected_goals.team_b"),
    )


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _knockout_draw_share(values: dict[str, Any]) -> float:
    """Estimate Team A's advancement share after a regulation draw.

    The draw branch must still produce a decisive knockout probability.  Reuse
    the frozen pre-match Elo ratings when they are present; fall back to an even
    split when the snapshot has no rating evidence.  Capping avoids presenting
    spurious certainty from a single baseline rating.
    """

    ratings: list[float] = []
    for key in ("team_a", "team_b"):
        payload = values.get(key)
        if not isinstance(payload, dict):
            return 0.5
        rating = payload.get("rating")
        if isinstance(rating, bool) or not isinstance(rating, (int, float)):
            return 0.5
        converted = float(rating)
        if not math.isfinite(converted):
            return 0.5
        ratings.append(converted)
    share = 1.0 / (1.0 + math.pow(10.0, -(ratings[0] - ratings[1]) / 400.0))
    return min(0.85, max(0.15, share))


class PredictionService:
    """Create immutable predictions exclusively from frozen, validated inputs."""

    def __init__(self, session: AsyncSession, *, code_revision: str) -> None:
        self.session = session
        self.repository = ProductRepository(session)
        self.queries = ProductQueryService(session)
        self.audit = AuditService(session)
        self.code_revision = code_revision

    async def create(
        self,
        match_id: uuid.UUID,
        request: PredictionCreate,
        *,
        actor: User,
        request_id: str,
    ) -> PredictionRead:
        match_record = await self.repository.get_match(match_id)
        if match_record is None:
            raise not_found("match")
        feature = await self.repository.get_feature_snapshot(request.feature_snapshot_id)
        if feature is None or feature.match_id != match_id:
            raise AppError(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="feature_snapshot_mismatch",
                title="Feature snapshot mismatch",
                detail="The feature snapshot does not belong to the requested match",
            )
        snapshot = await self.repository.get_data_snapshot(feature.data_snapshot_id)
        if snapshot is None:
            raise prerequisites_missing(
                "The feature snapshot has no retained data snapshot",
                missing=["data_snapshot"],
            )
        model = await self.repository.get_model_version(request.model_version_id)
        if model is None:
            raise not_found("model_version")
        if model.status not in {"validated", "published"}:
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="model_not_validated",
                title="Model is not validated",
                detail="Only validated or published model versions may create predictions",
            )
        leakage = await self.repository.get_leakage_validation_for_snapshot(snapshot.id)
        if leakage is None or not leakage.passed or leakage.pass_sha256 is None:
            raise prerequisites_missing(
                "Prediction locking requires a passing leakage validation",
                missing=["passing_leakage_validation"],
            )
        if _utc(feature.cutoff_at) != _utc(snapshot.cutoff_at):
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="snapshot_cutoff_mismatch",
                title="Snapshot cutoff mismatch",
                detail="Feature and data snapshots must use the same cutoff",
            )
        if _utc(feature.cutoff_at) > _utc(match_record.match.kickoff_at):
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="post_kickoff_features_blocked",
                title="Post-kickoff features blocked",
                detail="A prediction cutoff cannot be later than kickoff",
            )
        mode = KnowledgeMode(snapshot.knowledge_mode)
        cutoff = _utc(feature.cutoff_at)
        leakage_times = (
            (feature.max_input_published_at, feature.max_input_observed_at)
            if mode is KnowledgeMode.AS_KNOWN
            else (feature.max_input_published_at,)
        )
        latest_input = max(
            (_utc(value) for value in leakage_times if value is not None),
            default=None,
        )
        if latest_input is not None and latest_input > cutoff:
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="feature_leakage_detected",
                title="Feature leakage detected",
                detail="Feature lineage includes an input later than the cutoff",
            )
        observations = snapshot.manifest.get("observations")
        is_test_snapshot = snapshot.completeness_report.get("synthetic_test_data") is True
        if not isinstance(observations, list) or (not observations and not is_test_snapshot):
            raise prerequisites_missing(
                "The data snapshot has no retained source observations",
                missing=["data_snapshot_items"],
            )
        if not feature.lineage:
            raise prerequisites_missing(
                "The feature snapshot has no input lineage",
                missing=["feature_lineage"],
            )

        home_rate, away_rate = _expected_goals(feature.values)
        configuration = model.configuration
        max_goals_value = configuration.get("max_goals", configuration.get("maxGoals", 12))
        if isinstance(max_goals_value, bool) or not isinstance(max_goals_value, int):
            raise AppError(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="invalid_model_configuration",
                title="Invalid model configuration",
                detail="max_goals must be an integer",
            )
        rho_value = configuration.get("rho")
        rho = None if rho_value is None else float(rho_value)
        if model.engine_type not in {"poisson", "dixon_coles", "dixon-coles"}:
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="unsupported_model_engine",
                title="Unsupported model engine",
                detail=(
                    "This API can materialize predictions only for the validated Poisson "
                    "engine contract"
                ),
            )
        if model.engine_type == "poisson":
            rho = None
        matrix = build_score_matrix(
            home_rate,
            away_rate,
            max_goals=max_goals_value,
            rho=rho,
        )
        outcomes = matrix.outcomes()
        knockout = match_record.match.group_id is None
        draw_advancement_a = _knockout_draw_share(feature.values) if knockout else None
        qualify_a = (
            outcomes.home_win + outcomes.draw * draw_advancement_a
            if draw_advancement_a is not None
            else None
        )
        qualify_b = 1.0 - qualify_a if qualify_a is not None else None
        expected_a, expected_b = matrix.expected_goals()
        clean_a, clean_b = matrix.clean_sheets()
        completeness_report = snapshot.completeness_report
        ratio = _unit_number(completeness_report.get("ratio"), "completeness.ratio", 0.0)
        missing_fields = tuple(
            str(item) for item in completeness_report.get("missing_fact_types", [])
        )
        optional_total = int(feature.values.get("optional_total", 0))
        optional_available = int(feature.values.get("optional_available", optional_total))
        completeness = CompletenessInput(
            required_available=round(ratio * 1000),
            required_total=1000,
            optional_available=optional_available,
            optional_total=optional_total,
            stale_inputs=int(feature.values.get("stale_inputs", 0)),
            conflicting_inputs=int(feature.values.get("conflicting_inputs", 0)),
            missing_fields=missing_fields,
        )
        rating_uncertainty = _unit_number(
            feature.values.get("normalized_rating_uncertainty"),
            "normalized_rating_uncertainty",
            1.0,
        )
        calibration_support = _unit_number(
            model.metrics.get("calibration_support"), "calibration_support", 0.0
        )
        confidence = assess_confidence(
            completeness,
            component_disagreement=0.0,
            normalized_rating_uncertainty=rating_uncertainty,
            calibration_support=calibration_support,
        )
        configuration_manifest = {
            "data_snapshot_sha256": snapshot.manifest_sha256,
            "feature_snapshot_sha256": feature.manifest_sha256,
            "model": {"name": model.name, "version": model.version},
            "model_configuration": model.configuration,
            "seed": request.seed,
            "engine": matrix.model,
            "rho": rho,
            "max_goals": max_goals_value,
            "code_revision": self.code_revision,
        }
        configuration_sha256 = canonical_sha256(configuration_manifest)
        locked_at = datetime.now(UTC)
        existing = await self.repository.prediction_by_configuration(
            match_id=match_id,
            configuration_sha256=configuration_sha256,
        )
        if existing is not None:
            publication = await self.repository.latest_publication(existing.id)
            if request.publish and publication is None:
                self.session.add(
                    PredictionPublication(
                        id=uuid.uuid4(),
                        prediction_id=existing.id,
                        revision=1,
                        status="published",
                        reason=request.publication_reason,
                        published_by_user_id=actor.id,
                        published_at=locked_at,
                    )
                )
                await self.audit.record(
                    "prediction.published",
                    actor_user_id=actor.id,
                    resource_type="match_prediction",
                    resource_id=str(existing.id),
                    request_id=request_id,
                    details={"revision": 1, "idempotentPredictionReuse": True},
                )
                await self.session.commit()
            return await self.queries.prediction_read(existing)
        prediction = MatchPrediction(
            id=uuid.uuid4(),
            match_id=match_id,
            data_snapshot_id=snapshot.id,
            feature_snapshot_id=feature.id,
            model_version_id=model.id,
            leakage_validation_id=leakage.id,
            cutoff_at=feature.cutoff_at,
            knowledge_mode=snapshot.knowledge_mode,
            seed=request.seed,
            win_a=outcomes.home_win,
            draw=outcomes.draw,
            win_b=outcomes.away_win,
            qualify_a=qualify_a,
            qualify_b=qualify_b,
            expected_goals_a=expected_a,
            expected_goals_b=expected_b,
            both_teams_score=matrix.both_teams_to_score(),
            over_2_5=matrix.totals(2.5).over,
            clean_sheet_a=clean_a,
            clean_sheet_b=clean_b,
            scoreline_distribution=[
                {
                    "score_a": home_goals,
                    "score_b": away_goals,
                    "probability": probability,
                }
                for home_goals, row in enumerate(matrix.probabilities)
                for away_goals, probability in enumerate(row)
            ],
            component_outputs=[
                {
                    "componentId": "expected-goals-score-model",
                    "version": f"{model.name}:{model.version}",
                    "model": matrix.model,
                    "homeRate": home_rate,
                    "awayRate": away_rate,
                    "capturedMass": matrix.captured_mass,
                    "truncationMass": matrix.truncation_mass,
                    "knockoutDrawAdvancementA": draw_advancement_a,
                }
            ],
            confidence=confidence.level.value,
            data_completeness=confidence.completeness_score,
            model_disagreement=confidence.component_disagreement,
            coverage_gaps=[{"field": field, "reason": "missing"} for field in missing_fields],
            explanation=(
                f"The {matrix.model} score model uses frozen expected-goals inputs "
                f"({home_rate:.3f}, {away_rate:.3f}). Confidence is "
                f"{confidence.level.value}: {'; '.join(confidence.reasons)}."
            ),
            configuration_sha256=configuration_sha256,
            code_revision=self.code_revision,
            locked_at=locked_at,
        )
        self.session.add(prediction)
        if request.publish:
            self.session.add(
                PredictionPublication(
                    id=uuid.uuid4(),
                    prediction_id=prediction.id,
                    revision=1,
                    status="published",
                    reason=request.publication_reason,
                    published_by_user_id=actor.id,
                    published_at=locked_at,
                )
            )
        await self.audit.record(
            "prediction.locked",
            actor_user_id=actor.id,
            resource_type="match_prediction",
            resource_id=str(prediction.id),
            request_id=request_id,
            details={
                "matchId": str(match_id),
                "featureSnapshotId": str(feature.id),
                "dataSnapshotId": str(snapshot.id),
                "modelVersionId": str(model.id),
                "configurationSha256": prediction.configuration_sha256,
                "published": request.publish,
            },
        )
        await self.session.commit()
        return await self.queries.prediction_read(prediction)
