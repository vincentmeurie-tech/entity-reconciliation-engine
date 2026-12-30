from itertools import combinations, product

from hypothesis import given, settings
from hypothesis import strategies as st

from entity_reconciliation.evaluation import PairMetrics, evaluate_pairs
from entity_reconciliation.matching import RecordPair, exhaustive_matches
from entity_reconciliation.synthetic import SyntheticConfig, generate


@settings(max_examples=30, derandomize=True, deadline=None)
@given(seed=st.integers(min_value=0, max_value=100_000))
def test_evaluation_matches_naive_pairwise_oracle(seed: int) -> None:
    batch = generate(
        SyntheticConfig(
            seed=seed,
            entity_count=8,
            local_entities_per_replica=2,
        )
    )

    left = batch.reference

    truth = {item.record_id: item.entity_id for item in batch.truth}

    for right in (None, batch.replicas[0]):
        if right is None:
            pairs = combinations(left.records, 2)
        else:
            pairs = product(left.records, right.records)

        all_pairs = {RecordPair.of(a.record_id, b.record_id) for a, b in pairs}

        actual = {pair for pair in all_pairs if truth[pair.first] == truth[pair.second]}

        predicted = {match.pair for match in exhaustive_matches(left, right)}

        expected = PairMetrics(
            true_positives=len(predicted & actual),
            false_positives=len(predicted - actual),
            false_negatives=len(actual - predicted),
            true_negatives=len(all_pairs - (actual | predicted)),
        )

        assert (
            evaluate_pairs(
                left,
                right,
                predicted,
                batch.truth,
            )
            == expected
        )
