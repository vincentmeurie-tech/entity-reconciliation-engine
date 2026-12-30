import pytest

from entity_reconciliation.matching import (
    MatchingPolicy,
    exhaustive_matches,
)
from entity_reconciliation.models import (
    Dataset,
    DatasetId,
    EntityKind,
    EntityRecord,
    RecordId,
    TaxIdentifier,
)
from entity_reconciliation.optimized import optimized_matches
from entity_reconciliation.synthetic import SyntheticConfig, generate


def dataset(
    dataset_id: str,
    *records: tuple[str | None, str | None, str | None, str | None],
) -> Dataset:
    identifier = DatasetId(dataset_id)

    return Dataset(
        identifier,
        EntityKind.VENDOR,
        tuple(
            EntityRecord(
                record_id=RecordId(identifier, str(index)),
                kind=EntityKind.VENDOR,
                name=name,
                tax_id=(TaxIdentifier(tax, namespace) if tax is not None else None),
                business_code=code,
            )
            for index, (name, tax, namespace, code) in enumerate(records)
        ),
    )


def test_exact_tax_seed_bypasses_name_filters() -> None:
    data = dataset(
        "a",
        ("a", "001", "SYNTHETIC", None),
        ("a much longer business name", "001", "SYNTHETIC", None),
    )

    result = optimized_matches(data)

    assert result.matches == exhaustive_matches(data)
    assert result.stats.exact_seed_pairs == 1
    assert len(result.matches) == 1


def test_token_permutation_at_threshold_one_hundred() -> None:
    data = dataset(
        "a",
        ("alpha beta", None, None, None),
        ("beta alpha", None, None, None),
    )

    policy = MatchingPolicy(threshold=100.0)
    result = optimized_matches(data, policy=policy)

    assert result.matches == exhaustive_matches(data, policy=policy)
    assert len(result.matches) == 1
    assert result.stats.exact_seed_pairs == 0


def test_disjoint_character_sets_are_pruned() -> None:
    data = dataset(
        "a",
        ("aaaa", None, None, None),
        ("zzzz", None, None, None),
    )

    result = optimized_matches(data)

    assert not result.matches
    assert result.stats.possible_pairs == 1
    assert result.stats.evaluated_pairs == 0


def test_large_length_difference_is_pruned() -> None:
    data = dataset(
        "a",
        ("a", None, None, None),
        ("aaaaaaaaaaaaaaaaaaaa", None, None, None),
    )

    result = optimized_matches(data)

    assert result.matches == exhaustive_matches(data)
    assert result.stats.evaluated_pairs == 0


def test_inclusive_threshold_is_preserved() -> None:
    data = dataset(
        "a",
        ("abcde", None, None, None),
        ("abcdf", None, None, None),
    )

    for threshold in (80.0, 80.01):
        policy = MatchingPolicy(threshold=threshold)

        assert optimized_matches(data, policy=policy).matches == exhaustive_matches(
            data, policy=policy
        )


def test_zero_threshold_preserves_zero_similarity_pair() -> None:
    data = dataset(
        "a",
        ("aaaa", None, None, None),
        ("zzzz", None, None, None),
        (None, None, None, None),
    )

    policy = MatchingPolicy(threshold=0.0)

    result = optimized_matches(data, policy=policy)

    assert result.matches == exhaustive_matches(data, policy=policy)
    assert len(result.matches) == 1
    assert result.stats.similarity_comparisons == 1


def test_optional_exact_evidence_is_preserved() -> None:
    left = dataset(
        "a",
        (None, "001", None, None),
        (None, None, None, "V001"),
    )

    right = dataset(
        "b",
        (None, "001", "SYNTHETIC", None),
        (None, None, None, "V001"),
    )

    for policy in (
        MatchingPolicy(include_unscoped_tax_matches=False),
        MatchingPolicy(include_business_code_matches=True),
    ):
        result = optimized_matches(left, right, policy)

        assert result.matches == exhaustive_matches(left, right, policy)
        assert result.stats.similarity_comparisons == 0


def test_conflicting_evidence_is_preserved() -> None:
    data = dataset(
        "a",
        ("Alpha", "001", "SYNTHETIC", None),
        ("Alpha", "002", "SYNTHETIC", None),
    )

    result = optimized_matches(data)

    assert result.matches == exhaustive_matches(data)
    assert result.matches[0].conflicting


def test_unicode_fallback_preserves_matching() -> None:
    data = dataset(
        "a",
        ("\u6771\u4eac\u5546\u4e8b", None, None, None),
        ("\u6771\u4eac\u7269\u7523", None, None, None),
    )

    policy = MatchingPolicy(threshold=50.0)
    result = optimized_matches(data, policy=policy)

    assert result.matches == exhaustive_matches(data, policy=policy)
    assert result.stats.fallback_pairs == 1


def test_empty_singleton_and_invalid_scope() -> None:
    empty = dataset("a")
    singleton = dataset("b", ("Alpha", None, None, None))

    assert not optimized_matches(empty).matches
    assert not optimized_matches(singleton).matches

    with pytest.raises(ValueError):
        optimized_matches(singleton, singleton)


def test_optimization_counters_are_consistent() -> None:
    batch = generate(SyntheticConfig(seed=42, entity_count=20))
    result = optimized_matches(batch.reference)
    stats = result.stats

    assert result.matches == exhaustive_matches(batch.reference)

    assert stats.evaluated_pairs == (
        stats.exact_seed_pairs
        + stats.prefix_candidate_pairs
        - stats.length_rejected
        - stats.histogram_rejected
        + stats.fallback_pairs
    )

    assert 0 <= stats.similarity_comparisons <= stats.evaluated_pairs
    assert stats.evaluated_pairs <= stats.possible_pairs
