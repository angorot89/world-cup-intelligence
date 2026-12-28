from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.engines.backtesting.walk_forward import TemporalSample, walk_forward_splits

START = datetime(2010, 1, 1, tzinfo=UTC)


def samples_with_simultaneous_match() -> tuple[TemporalSample, ...]:
    samples = [
        TemporalSample(sample_id=f"m{day}", occurred_at=START + timedelta(days=day))
        for day in range(12)
    ]
    samples.append(TemporalSample(sample_id="m4-other", occurred_at=START + timedelta(days=4)))
    return tuple(reversed(samples))


def test_walk_forward_is_chronological_disjoint_and_expanding() -> None:
    folds = walk_forward_splits(
        samples_with_simultaneous_match(),
        minimum_training_size=3,
        calibration_size=2,
        gap_size=1,
        validation_size=2,
    )

    assert len(folds) >= 2
    for fold in folds:
        all_ids = [
            sample.sample_id
            for partition in (fold.training, fold.calibration, fold.gap, fold.validation)
            for sample in partition
        ]
        assert len(all_ids) == len(set(all_ids))
        assert max(
            sample.occurred_at for sample in (*fold.training, *fold.calibration, *fold.gap)
        ) < min(sample.occurred_at for sample in fold.validation)
        assert len(fold.training) >= 3
        assert len(fold.calibration) >= 2
        assert len(fold.gap) >= 1
        assert len(fold.validation) >= 2
    assert len(folds[1].training) > len(folds[0].training)


def test_equal_timestamps_are_never_split_across_partitions() -> None:
    folds = walk_forward_splits(
        samples_with_simultaneous_match(),
        minimum_training_size=2,
        calibration_size=1,
        validation_size=2,
        step_size=1,
    )
    simultaneous_ids = {"m4", "m4-other"}
    for fold in folds:
        memberships = [
            simultaneous_ids.intersection(sample.sample_id for sample in partition)
            for partition in (fold.training, fold.calibration, fold.gap, fold.validation)
        ]
        assert sum(bool(membership) for membership in memberships) <= 1


def test_calibration_holdout_is_not_in_training_and_moves_forward() -> None:
    folds = walk_forward_splits(
        samples_with_simultaneous_match(),
        minimum_training_size=3,
        calibration_size=2,
        validation_size=2,
    )
    first_training_ids = {sample.sample_id for sample in folds[0].training}
    first_calibration_ids = {sample.sample_id for sample in folds[0].calibration}
    assert first_training_ids.isdisjoint(first_calibration_ids)
    assert first_calibration_ids.issubset({sample.sample_id for sample in folds[1].training})


def test_unsorted_input_produces_stable_splits() -> None:
    unsorted = samples_with_simultaneous_match()
    sorted_samples = tuple(sorted(unsorted, key=lambda sample: sample.occurred_at))
    kwargs = {
        "minimum_training_size": 3,
        "validation_size": 2,
        "calibration_size": 1,
    }
    assert walk_forward_splits(unsorted, **kwargs) == walk_forward_splits(  # type: ignore[arg-type]
        sorted_samples,
        **kwargs,  # type: ignore[arg-type]
    )


def test_insufficient_history_returns_no_fold() -> None:
    samples = tuple(
        TemporalSample(f"m{index}", START + timedelta(days=index)) for index in range(3)
    )
    assert walk_forward_splits(samples, minimum_training_size=3, validation_size=1) == ()


def test_invalid_split_inputs_are_rejected() -> None:
    duplicate = (
        TemporalSample("same", START),
        TemporalSample("same", START + timedelta(days=1)),
    )
    with pytest.raises(ValueError, match="unique"):
        walk_forward_splits(duplicate, minimum_training_size=1, validation_size=1)
    with pytest.raises(ValueError, match="positive"):
        walk_forward_splits((), minimum_training_size=0, validation_size=1)
    with pytest.raises(ValueError, match="timezone-aware"):
        TemporalSample("naive", datetime(2020, 1, 1))
