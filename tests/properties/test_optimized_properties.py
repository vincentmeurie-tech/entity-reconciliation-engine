import math

from hypothesis import given, settings
from hypothesis import strategies as st

from entity_reconciliation.matching import MatchingPolicy, exhaustive_matches
from entity_reconciliation.models import (
    Dataset,
    DatasetId,
    EntityKind,
    EntityRecord,
    RecordId,
)
from entity_reconciliation.optimized import optimized_matches
from entity_reconciliation.synthetic import SyntheticConfig, generate


def two_names(first: str, second: str) -> Dataset:
    identifier = DatasetId("comparison")

    return Dataset(
        identifier,
        EntityKind.VENDOR,
        (
            EntityRecord(
                RecordId(identifier, "1"),
                EntityKind.VENDOR,
                name=first,
            ),
            EntityRecord(
                RecordId(identifier, "2"),
                EntityKind.VENDOR,
                name=second,
            ),
        ),
    )


@settings(max_examples=100, derandomize=True, deadline=None)
@given(
    first=st.text(
        alphabet="abcdeABCDE0123 .,-",
        min_size=1,
        max_size=30,
    ),
    second=st.text(
        alphabet="abcdeABCDE0123 .,-",
        min_size=1,
        max_size=30,
    ),
)
def test_floating_point_threshold_boundaries(
    first: str,
    second: str,
) -> None:
    data = two_names(first, second)

    baseline = exhaustive_matches(
        data,
        policy=MatchingPolicy(threshold=0.0),
    )

    thresholds = {0.0, 85.0, 100.0}

    if baseline:
        score = baseline[0].evidence.name_similarity

        if score is not None:
            thresholds.add(score)

            if score < 100.0:
                thresholds.add(math.nextafter(score, math.inf))

    for threshold in thresholds:
        policy = MatchingPolicy(threshold=threshold)

        assert optimized_matches(data, policy=policy).matches == exhaustive_matches(
            data, policy=policy
        )


@settings(max_examples=80, derandomize=True, deadline=None)
@given(
    first=st.text(max_size=30),
    second=st.text(max_size=30),
    threshold=st.integers(min_value=0, max_value=100),
)
def test_unicode_fallback_equivalence(
    first: str,
    second: str,
    threshold: int,
) -> None:
    data = two_names(first, second)
    policy = MatchingPolicy(threshold=float(threshold))

    assert optimized_matches(data, policy=policy).matches == exhaustive_matches(data, policy=policy)


@settings(max_examples=50, derandomize=True, deadline=None)
@given(
    seed=st.integers(min_value=0, max_value=100_000),
    threshold=st.sampled_from([0.0, 75.0, 80.0, 85.0, 90.0, 100.0]),
    include_code=st.booleans(),
    include_unscoped=st.booleans(),
)
def test_optimized_results_match_exhaustive_results(
    seed: int,
    threshold: float,
    include_code: bool,
    include_unscoped: bool,
) -> None:
    batch = generate(
        SyntheticConfig(
            seed=seed,
            entity_count=12,
            local_entities_per_replica=2,
        )
    )

    policy = MatchingPolicy(
        threshold=threshold,
        include_business_code_matches=include_code,
        include_unscoped_tax_matches=include_unscoped,
    )

    for right in (None, batch.replicas[0]):
        optimized = optimized_matches(batch.reference, right, policy)

        assert optimized.matches == exhaustive_matches(
            batch.reference,
            right,
            policy,
        )

        assert optimized.stats.evaluated_pairs <= optimized.stats.possible_pairs
