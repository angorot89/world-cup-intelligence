from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from app.core.errors import AppError
from app.engines.backtesting.metrics import (
    MatchOutcome,
    MulticlassObservation,
    evaluate_outcome,
    one_vs_rest_calibration,
    outcome_from_score,
)
from app.engines.prediction import OutcomeProbabilities
from app.models.auth import User
from app.models.intelligence import ActualOutcomeComparison, BacktestRun
from app.repositories.product import ProductRepository
from app.schemas.product import (
    BacktestCreate,
    BacktestList,
    BacktestRead,
    CalibrationBucketRead,
    CalibrationRead,
    EvaluationRead,
    MetricsSummary,
    PredictionCreate,
)
from app.services.audit import AuditService
from app.services.features import BaselineFeatureService
from app.services.predictions import PredictionService
from app.services.product_queries import ProductQueryService, not_found, prerequisites_missing


class BacktestService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        code_revision: str | None = None,
        allow_test_fixtures: bool = False,
    ) -> None:
        self.session = session
        self.repository = ProductRepository(session)
        self.queries = ProductQueryService(session)
        self.audit = AuditService(session)
        self.code_revision = code_revision
        self.allow_test_fixtures = allow_test_fixtures

    async def create(
        self,
        request: BacktestCreate,
        *,
        actor: User,
        request_id: str,
    ) -> BacktestRead:
        match = await self.repository.get_match(request.match_id)
        if match is None:
            raise not_found("match")
        prediction = (
            await self.repository.get_prediction(request.prediction_id)
            if request.prediction_id is not None
            else None
        )
        if request.prediction_id is not None and prediction is None:
            raise not_found("prediction")
        if prediction is None:
            if self.code_revision is None:
                raise RuntimeError("auto-prepared backtests require a code revision")
            cutoff_at = request.cutoff_at or match.match.kickoff_at
            prepared = await BaselineFeatureService(
                self.session,
                code_revision=self.code_revision,
                allow_test_fixtures=self.allow_test_fixtures,
            ).prepare(
                request.match_id,
                cutoff_at=cutoff_at,
                knowledge_mode=request.knowledge_mode,
            )
            created_prediction = await PredictionService(
                self.session, code_revision=self.code_revision
            ).create(
                request.match_id,
                PredictionCreate(
                    feature_snapshot_id=prepared.feature_snapshot.id,
                    model_version_id=prepared.model_version.id,
                    seed=request.seed,
                    publish=False,
                    publication_reason="Blind backtest lock",
                ),
                actor=actor,
                request_id=request_id,
            )
            prediction = await self.repository.get_prediction(created_prediction.id)
            if prediction is None:
                raise RuntimeError("auto-prepared prediction was not persisted")
        elif request.cutoff_at is not None:
            requested_cutoff = request.cutoff_at
            if requested_cutoff.tzinfo is None:
                requested_cutoff = requested_cutoff.replace(tzinfo=UTC)
            prediction_cutoff = prediction.cutoff_at
            if prediction_cutoff.tzinfo is None:
                prediction_cutoff = prediction_cutoff.replace(tzinfo=UTC)
            if requested_cutoff.astimezone(UTC) != prediction_cutoff.astimezone(UTC):
                raise AppError(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    code="prediction_cutoff_mismatch",
                    title="Prediction cutoff mismatch",
                    detail="The requested cutoff differs from the immutable prediction cutoff",
                )
        if prediction.match_id != request.match_id:
            raise AppError(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="prediction_match_mismatch",
                title="Prediction mismatch",
                detail="The locked prediction belongs to a different match",
            )
        if prediction.knowledge_mode != request.knowledge_mode.value:
            raise AppError(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="knowledge_mode_mismatch",
                title="Knowledge mode mismatch",
                detail="The backtest mode must match the immutable prediction snapshot",
            )
        if prediction.cutoff_at > match.match.kickoff_at:
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="invalid_backtest_cutoff",
                title="Invalid backtest cutoff",
                detail="The locked prediction cutoff is later than kickoff",
            )
        leakage = await self.repository.get_leakage_validation_for_snapshot(
            prediction.data_snapshot_id
        )
        if (
            leakage is None
            or leakage.id != prediction.leakage_validation_id
            or not leakage.passed
            or leakage.pass_sha256 is None
        ):
            raise prerequisites_missing(
                "The prediction has no matching passing leakage validation",
                missing=["passing_leakage_validation"],
            )
        if await self.repository.backtest_for_prediction(prediction.id) is not None:
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="backtest_already_exists",
                title="Backtest already exists",
                detail="This immutable prediction is already attached to a blind backtest",
            )
        run = BacktestRun(
            id=uuid.uuid4(),
            match_id=request.match_id,
            prediction_id=prediction.id,
            leakage_validation_id=leakage.id,
            cutoff_at=prediction.cutoff_at,
            knowledge_mode=request.knowledge_mode.value,
            state="locked",
            created_by_user_id=actor.id,
        )
        self.session.add(run)
        await self.audit.record(
            "backtest.locked",
            actor_user_id=actor.id,
            resource_type="backtest_run",
            resource_id=str(run.id),
            request_id=request_id,
            details={
                "matchId": str(request.match_id),
                "predictionId": str(prediction.id),
                "cutoffAt": prediction.cutoff_at.isoformat(),
                "knowledgeMode": request.knowledge_mode.value,
                "leakageValidationId": str(leakage.id),
            },
        )
        await self.session.commit()
        return await self.read_model(run)

    async def read_model(self, run: BacktestRun) -> BacktestRead:
        prediction = await self.repository.get_prediction(run.prediction_id)
        if prediction is None:
            raise RuntimeError("backtest prediction reference is broken")
        return BacktestRead(
            id=run.id,
            match_id=run.match_id,
            prediction=await self.queries.prediction_read(prediction),
            leakage_validation_id=run.leakage_validation_id,
            cutoff_at=run.cutoff_at,
            knowledge_mode=run.knowledge_mode,
            state=run.state,
            created_at=run.created_at,
            revealed_at=run.revealed_at,
        )

    async def list(self, *, page: int, page_size: int) -> BacktestList:
        rows, total = await self.repository.list_backtests(page=page, page_size=page_size)
        return BacktestList(
            items=[await self.read_model(row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def get(self, backtest_id: uuid.UUID) -> BacktestRead:
        run = await self.repository.get_backtest(backtest_id)
        if run is None:
            raise not_found("backtest")
        return await self.read_model(run)

    async def reveal(
        self,
        backtest_id: uuid.UUID,
        *,
        actor: User,
        request_id: str,
    ) -> EvaluationRead:
        run = await self.repository.get_backtest(backtest_id)
        if run is None:
            raise not_found("backtest")
        existing = await self.repository.comparison(backtest_id)
        if run.state == "revealed":
            if existing is None:
                raise RuntimeError("revealed backtest has no append-only comparison")
            return EvaluationRead(
                backtest_id=run.id,
                official_result_id=existing.official_result_id,
                metrics=existing.metrics,
                evaluated_at=existing.evaluated_at,
            )
        prediction = await self.repository.get_prediction(run.prediction_id)
        if prediction is None:
            raise RuntimeError("backtest prediction reference is broken")
        official = (
            await self.repository.official_results_for_matches({run.match_id})
        ).get(run.match_id)
        if official is None:
            raise prerequisites_missing(
                "The source-backed official result is not available for reveal",
                missing=["official_result"],
            )
        now = datetime.now(UTC)
        confirmed_at = official.confirmed_at
        if confirmed_at.tzinfo is None:
            confirmed_at = confirmed_at.replace(tzinfo=UTC)
        if confirmed_at > now:
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="result_not_yet_available",
                title="Result not yet available",
                detail="Reveal cannot happen before the official confirmation time",
            )
        if official.score_a_90 is None or official.score_b_90 is None:
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="regulation_score_unavailable",
                title="Regulation score unavailable",
                detail=(
                    "The official source does not provide a trustworthy 90-minute "
                    "score for this match, so a regulation 1X2 prediction cannot be "
                    "evaluated"
                ),
                metadata={
                    "missing": ["official_result.score_a_90", "official_result.score_b_90"],
                    "providerResultType": official.provider_result_type,
                },
            )
        outcome = outcome_from_score(official.score_a_90, official.score_b_90)
        probabilities = OutcomeProbabilities(
            home_win=prediction.win_a,
            draw=prediction.draw,
            away_win=prediction.win_b,
        )
        scores = evaluate_outcome(probabilities, outcome)
        metrics = {
            "brier": scores.brier,
            "logLoss": scores.log_loss,
            "rankedProbability": scores.ranked_probability,
            "outcome": outcome.value,
            "scoreA90": official.score_a_90,
            "scoreB90": official.score_b_90,
            "probabilities": {
                "winA": prediction.win_a,
                "draw": prediction.draw,
                "winB": prediction.win_b,
            },
            "knowledgeMode": run.knowledge_mode,
        }
        comparison = ActualOutcomeComparison(
            id=uuid.uuid4(),
            backtest_run_id=run.id,
            official_result_id=official.id,
            metrics=metrics,
            evaluated_at=now,
        )
        self.session.add(comparison)
        run.state = "revealed"
        run.revealed_at = now
        await self.audit.record(
            "backtest.revealed",
            actor_user_id=actor.id,
            resource_type="backtest_run",
            resource_id=str(run.id),
            request_id=request_id,
            details={
                "officialResultId": str(official.id),
                "comparisonId": str(comparison.id),
            },
        )
        await self.session.commit()
        return EvaluationRead(
            backtest_id=run.id,
            official_result_id=official.id,
            metrics=metrics,
            evaluated_at=now,
        )

    async def evaluation(self, backtest_id: uuid.UUID) -> EvaluationRead:
        run = await self.repository.get_backtest(backtest_id)
        if run is None:
            raise not_found("backtest")
        if run.state != "revealed":
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="backtest_not_revealed",
                title="Backtest is still blind",
                detail="Use the explicit reveal action before requesting an evaluation",
            )
        comparison = await self.repository.comparison(backtest_id)
        if comparison is None:
            raise RuntimeError("revealed backtest has no append-only comparison")
        return EvaluationRead(
            backtest_id=run.id,
            official_result_id=comparison.official_result_id,
            metrics=comparison.metrics,
            evaluated_at=comparison.evaluated_at,
        )

    async def metrics(self) -> MetricsSummary:
        comparisons = await self.repository.all_comparisons()
        if not comparisons:
            return MetricsSummary(
                count=0, brier=None, log_loss=None, ranked_probability=None
            )
        return MetricsSummary(
            count=len(comparisons),
            brier=sum(float(item.metrics["brier"]) for item in comparisons)
            / len(comparisons),
            log_loss=sum(float(item.metrics["logLoss"]) for item in comparisons)
            / len(comparisons),
            ranked_probability=sum(
                float(item.metrics["rankedProbability"]) for item in comparisons
            )
            / len(comparisons),
        )

    async def calibration(self, *, bins: int) -> CalibrationRead:
        comparisons = await self.repository.all_comparisons()
        observations: list[MulticlassObservation] = []
        for comparison in comparisons:
            probabilities = comparison.metrics.get("probabilities", {})
            outcome_value = comparison.metrics.get("outcome")
            if not isinstance(probabilities, dict) or not isinstance(outcome_value, str):
                continue
            observations.append(
                MulticlassObservation(
                    probabilities=OutcomeProbabilities(
                        home_win=float(probabilities["winA"]),
                        draw=float(probabilities["draw"]),
                        away_win=float(probabilities["winB"]),
                    ),
                    outcome=MatchOutcome(outcome_value),
                )
            )
        if not observations:
            return CalibrationRead(count=0, bins=bins, items=[])
        grouped = one_vs_rest_calibration(tuple(observations), bins=bins)
        items = [
            CalibrationBucketRead(
                outcome=outcome.value,
                lower_bound=bucket.lower_bound,
                upper_bound=bucket.upper_bound,
                count=bucket.count,
                mean_predicted=bucket.mean_predicted,
                observed_frequency=bucket.observed_frequency,
                absolute_gap=bucket.absolute_gap,
            )
            for outcome, buckets in grouped.items()
            for bucket in buckets
        ]
        return CalibrationRead(count=len(observations), bins=bins, items=items)
