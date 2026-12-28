"""Leakage-safe expanding walk-forward split helpers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from itertools import groupby

from .cutoff import require_aware


@dataclass(frozen=True, slots=True)
class TemporalSample:
    sample_id: str
    occurred_at: datetime

    def __post_init__(self) -> None:
        if not self.sample_id:
            raise ValueError("sample_id cannot be empty")
        require_aware(self.occurred_at, "occurred_at")


@dataclass(frozen=True, slots=True)
class WalkForwardFold:
    fold_index: int
    training: tuple[TemporalSample, ...]
    calibration: tuple[TemporalSample, ...]
    gap: tuple[TemporalSample, ...]
    validation: tuple[TemporalSample, ...]

    def __post_init__(self) -> None:
        if self.fold_index < 0:
            raise ValueError("fold_index cannot be negative")
        if not self.training or not self.validation:
            raise ValueError("training and validation partitions cannot be empty")
        partitions = (self.training, self.calibration, self.gap, self.validation)
        ids = [sample.sample_id for partition in partitions for sample in partition]
        if len(ids) != len(set(ids)):
            raise ValueError("walk-forward partitions must be disjoint")
        validation_start = min(sample.occurred_at for sample in self.validation)
        prior = (*self.training, *self.calibration, *self.gap)
        if any(sample.occurred_at >= validation_start for sample in prior):
            raise ValueError("every pre-validation sample must precede validation")
        if self.calibration:
            calibration_start = min(sample.occurred_at for sample in self.calibration)
            if any(sample.occurred_at >= calibration_start for sample in self.training):
                raise ValueError("training must precede the calibration holdout")
        if self.gap:
            gap_start = min(sample.occurred_at for sample in self.gap)
            before_gap = (*self.training, *self.calibration)
            if any(sample.occurred_at >= gap_start for sample in before_gap):
                raise ValueError("training/calibration must precede the purge gap")

    @property
    def validation_cutoff(self) -> datetime:
        return min(sample.occurred_at for sample in self.validation)


def _sample_count(groups: tuple[tuple[TemporalSample, ...], ...]) -> int:
    return sum(len(group) for group in groups)


def _suffix_start(
    groups: tuple[tuple[TemporalSample, ...], ...],
    end: int,
    minimum_samples: int,
) -> int:
    if minimum_samples == 0:
        return end
    count = 0
    start = end
    while start > 0 and count < minimum_samples:
        start -= 1
        count += len(groups[start])
    return start


def _partition_prefix(
    groups: tuple[tuple[TemporalSample, ...], ...],
    validation_start: int,
    calibration_size: int,
    gap_size: int,
) -> tuple[
    tuple[tuple[TemporalSample, ...], ...],
    tuple[tuple[TemporalSample, ...], ...],
    tuple[tuple[TemporalSample, ...], ...],
]:
    gap_start = _suffix_start(groups, validation_start, gap_size)
    calibration_start = _suffix_start(groups, gap_start, calibration_size)
    return (
        groups[:calibration_start],
        groups[calibration_start:gap_start],
        groups[gap_start:validation_start],
    )


def _take_forward(
    groups: tuple[tuple[TemporalSample, ...], ...],
    start: int,
    minimum_samples: int,
) -> int:
    count = 0
    end = start
    while end < len(groups) and count < minimum_samples:
        count += len(groups[end])
        end += 1
    return end


def _flatten(groups: tuple[tuple[TemporalSample, ...], ...]) -> tuple[TemporalSample, ...]:
    return tuple(sample for group in groups for sample in group)


def walk_forward_splits(
    samples: tuple[TemporalSample, ...],
    *,
    minimum_training_size: int,
    validation_size: int,
    calibration_size: int = 0,
    gap_size: int = 0,
    step_size: int | None = None,
) -> tuple[WalkForwardFold, ...]:
    """Create expanding chronological folds without splitting equal timestamps.

    Sizes are minimum sample counts; a partition may be larger to keep all matches
    at an identical timestamp together. Calibration is a dedicated holdout directly
    before the optional purge gap, so it is never included in model fitting.
    """

    requested = (minimum_training_size, validation_size, calibration_size, gap_size)
    if minimum_training_size <= 0 or validation_size <= 0:
        raise ValueError("training and validation sizes must be positive")
    if any(value < 0 for value in requested):
        raise ValueError("partition sizes cannot be negative")
    effective_step = validation_size if step_size is None else step_size
    if effective_step <= 0:
        raise ValueError("step_size must be positive")
    ids = [sample.sample_id for sample in samples]
    if len(ids) != len(set(ids)):
        raise ValueError("sample ids must be unique")
    ordered = tuple(sorted(samples, key=lambda sample: (sample.occurred_at, sample.sample_id)))
    groups = tuple(
        tuple(group) for _, group in groupby(ordered, key=lambda sample: sample.occurred_at)
    )
    if len(groups) < 2:
        return ()

    validation_start: int | None = None
    for candidate in range(1, len(groups)):
        training, calibration, gap = _partition_prefix(
            groups,
            candidate,
            calibration_size,
            gap_size,
        )
        if (
            _sample_count(training) >= minimum_training_size
            and _sample_count(calibration) >= calibration_size
            and _sample_count(gap) >= gap_size
        ):
            validation_start = candidate
            break
    if validation_start is None:
        return ()

    folds: list[WalkForwardFold] = []
    while validation_start < len(groups):
        validation_end = _take_forward(groups, validation_start, validation_size)
        validation_groups = groups[validation_start:validation_end]
        if _sample_count(validation_groups) < validation_size:
            break
        training_groups, calibration_groups, gap_groups = _partition_prefix(
            groups,
            validation_start,
            calibration_size,
            gap_size,
        )
        if _sample_count(training_groups) < minimum_training_size:
            break
        folds.append(
            WalkForwardFold(
                fold_index=len(folds),
                training=_flatten(training_groups),
                calibration=_flatten(calibration_groups),
                gap=_flatten(gap_groups),
                validation=_flatten(validation_groups),
            )
        )
        next_start = _take_forward(groups, validation_start, effective_step)
        if next_start <= validation_start:
            break
        validation_start = next_start
    return tuple(folds)
