import pytest

from entity_reconciliation.evaluation import PairMetrics, evaluate_pairs
from entity_reconciliation.matching import RecordPair
from entity_reconciliation.models import (
    Dataset,
    DatasetId,
    EntityKind,
    EntityRecord,
    RecordId,
)
from entity_reconciliation.synthetic import RecordTruth


def make_dataset(
    name: str,
    *entity_ids: str,
) -> tuple[Dataset, tuple[RecordTruth, ...]]:
    dataset_id = DatasetId(name)

    records = tuple(
        EntityRecord(
            RecordId(dataset_id, str(index)),
            EntityKind.VENDOR,
        )
        for index in range(len(entity_ids))
    )

    truth = tuple(
        RecordTruth(record.record_id, entity_id, ())
        for record, entity_id in zip(records, entity_ids, strict=True)
    )

    return Dataset(dataset_id, EntityKind.VENDOR, records), truth


def pair(data: Dataset, first: int, second: int) -> RecordPair:
    return RecordPair.of(
        data.records[first].record_id,
        data.records[second].record_id,
    )


def test_intra_dataset_confusion_matrix() -> None:
    data, truth = make_dataset("a", "e1", "e1", "e2", "e3")

    metrics = evaluate_pairs(
        data,
        None,
        (pair(data, 0, 1), pair(data, 0, 2)),
        truth,
    )

    assert metrics == PairMetrics(1, 1, 0, 4)
    assert metrics.precision == 0.5
    assert metrics.recall == 1.0
    assert metrics.f1 == pytest.approx(2 / 3)
    assert metrics.total_pairs == 6


def test_cross_dataset_confusion_matrix() -> None:
    left, left_truth = make_dataset("z", "e1", "e1", "e2")
    right, right_truth = make_dataset("a", "e1", "e2", "e3")

    predictions = (
        RecordPair.of(
            left.records[0].record_id,
            right.records[0].record_id,
        ),
        RecordPair.of(
            left.records[0].record_id,
            right.records[1].record_id,
        ),
    )

    metrics = evaluate_pairs(left, right, predictions, left_truth + right_truth)

    assert metrics == PairMetrics(1, 1, 2, 5)


def test_no_predictions_with_positive_truth() -> None:
    data, truth = make_dataset("a", "e1", "e1")
    metrics = evaluate_pairs(data, None, (), truth)

    assert metrics.precision is None
    assert metrics.recall == 0.0
    assert metrics.f1 == 0.0


def test_no_predicted_or_actual_positives() -> None:
    data, truth = make_dataset("a", "e1", "e2")
    metrics = evaluate_pairs(data, None, (), truth)

    assert metrics.precision is None
    assert metrics.recall is None
    assert metrics.f1 is None
    assert metrics.true_negatives == 1


def test_duplicate_predictions_are_rejected() -> None:
    data, truth = make_dataset("a", "e1", "e1")
    candidate = pair(data, 0, 1)

    with pytest.raises(ValueError):
        evaluate_pairs(data, None, (candidate, candidate), truth)


def test_foreign_prediction_is_rejected() -> None:
    left, left_truth = make_dataset("a", "e1")
    foreign, foreign_truth = make_dataset("b", "e1")

    prediction = RecordPair.of(
        left.records[0].record_id,
        foreign.records[0].record_id,
    )

    with pytest.raises(ValueError):
        evaluate_pairs(left, None, (prediction,), left_truth + foreign_truth)


def test_intra_pair_is_rejected_in_cross_scope() -> None:
    left, left_truth = make_dataset("a", "e1", "e1")
    right, right_truth = make_dataset("b", "e1")

    with pytest.raises(ValueError):
        evaluate_pairs(left, right, (pair(left, 0, 1),), left_truth + right_truth)


def test_missing_truth_is_rejected() -> None:
    data, truth = make_dataset("a", "e1", "e2")

    with pytest.raises(ValueError):
        evaluate_pairs(data, None, (), truth[:1])


def test_duplicate_truth_is_rejected() -> None:
    data, truth = make_dataset("a", "e1")

    with pytest.raises(ValueError):
        evaluate_pairs(data, None, (), truth + truth)


def test_truth_outside_scope_is_allowed() -> None:
    left, left_truth = make_dataset("a", "e1", "e1")
    _, other_truth = make_dataset("b", "e2")

    assert evaluate_pairs(left, None, (pair(left, 0, 1),), left_truth + other_truth) == PairMetrics(
        1, 0, 0, 0
    )


def test_same_dataset_cross_scope_is_rejected() -> None:
    data, truth = make_dataset("a", "e1")

    with pytest.raises(ValueError):
        evaluate_pairs(data, data, (), truth)


def test_blank_entity_truth_is_rejected() -> None:
    data, truth = make_dataset("a", " ")

    with pytest.raises(ValueError):
        evaluate_pairs(data, None, (), truth)
