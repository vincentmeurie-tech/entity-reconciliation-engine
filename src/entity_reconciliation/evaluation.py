"""Pairwise evaluation against independently retained entity truth."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from entity_reconciliation.matching import RecordPair
from entity_reconciliation.models import Dataset, RecordId
from entity_reconciliation.synthetic import RecordTruth


@dataclass(frozen=True, slots=True)
class PairMetrics:
    true_positives: int
    false_positives: int
    false_negatives: int
    true_negatives: int

    def __post_init__(self) -> None:
        if (
            min(
                self.true_positives,
                self.false_positives,
                self.false_negatives,
                self.true_negatives,
            )
            < 0
        ):
            raise ValueError("Confusion matrix counts cannot be negative.")

    @property
    def precision(self) -> float | None:
        denominator = self.true_positives + self.false_positives
        return self.true_positives / denominator if denominator else None

    @property
    def recall(self) -> float | None:
        denominator = self.true_positives + self.false_negatives
        return self.true_positives / denominator if denominator else None

    @property
    def f1(self) -> float | None:
        denominator = 2 * self.true_positives + self.false_positives + self.false_negatives
        return 2 * self.true_positives / denominator if denominator else None

    @property
    def total_pairs(self) -> int:
        return (
            self.true_positives + self.false_positives + self.false_negatives + self.true_negatives
        )


def evaluate_pairs(
    left: Dataset,
    right: Dataset | None,
    predictions: Iterable[RecordPair],
    truth: Iterable[RecordTruth],
) -> PairMetrics:
    """Evaluate predictions over a declared intra- or cross-dataset scope."""
    if right is not None:
        if right.id == left.id:
            raise ValueError("Cross-dataset evaluation requires distinct datasets.")

        if right.kind is not left.kind:
            raise ValueError("Cannot evaluate different entity categories.")

    left_ids = {record.record_id for record in left.records}

    right_ids = {record.record_id for record in right.records} if right is not None else None

    scope_ids = left_ids if right_ids is None else left_ids | right_ids

    entity_by_record: dict[RecordId, str] = {}

    for entry in truth:
        if entry.record_id in entity_by_record:
            raise ValueError("Duplicate ground truth record identifier.")

        if not entry.entity_id.strip():
            raise ValueError("Ground truth entity identifier is blank.")

        entity_by_record[entry.record_id] = entry.entity_id

    if not scope_ids.issubset(entity_by_record):
        raise ValueError("Ground truth is incomplete for the declared scope.")

    left_counts = Counter(entity_by_record[record_id] for record_id in left_ids)

    if right_ids is None:
        total_pairs = len(left_ids) * (len(left_ids) - 1) // 2

        actual_positives = sum(count * (count - 1) // 2 for count in left_counts.values())

    else:
        total_pairs = len(left_ids) * len(right_ids)

        right_counts = Counter(entity_by_record[record_id] for record_id in right_ids)

        actual_positives = sum(
            count * right_counts.get(entity_id, 0) for entity_id, count in left_counts.items()
        )

    seen: set[RecordPair] = set()
    true_positives = 0
    false_positives = 0

    for prediction in predictions:
        if prediction in seen:
            raise ValueError("Duplicate predicted pair.")

        seen.add(prediction)

        a, b = prediction.first, prediction.second

        if right_ids is None:
            valid = a in left_ids and b in left_ids
        else:
            valid = (a in left_ids and b in right_ids) or (b in left_ids and a in right_ids)

        if not valid:
            raise ValueError("Predicted pair is outside the evaluation scope.")

        if entity_by_record[a] == entity_by_record[b]:
            true_positives += 1
        else:
            false_positives += 1

    return PairMetrics(
        true_positives=true_positives,
        false_positives=false_positives,
        false_negatives=actual_positives - true_positives,
        true_negatives=total_pairs - actual_positives - false_positives,
    )
