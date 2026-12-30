import pytest

from entity_reconciliation.clustering import (
    ClusterReview,
    NamespaceConflict,
    UnionFind,
    review_clusters,
)
from entity_reconciliation.matching import MatchingPolicy, exhaustive_matches
from entity_reconciliation.models import (
    Dataset,
    DatasetId,
    EntityKind,
    EntityRecord,
    RecordId,
    TaxIdentifier,
)


def rid(dataset: str, key: str) -> RecordId:
    return RecordId(DatasetId(dataset), key)


def record(
    dataset: str,
    key: str,
    name: str,
    tax: str | None = None,
) -> EntityRecord:
    return EntityRecord(
        record_id=rid(dataset, key),
        kind=EntityKind.VENDOR,
        name=name,
        tax_id=TaxIdentifier(tax, "SYNTHETIC") if tax is not None else None,
    )


def dataset(name: str, *records: EntityRecord) -> Dataset:
    return Dataset(DatasetId(name), EntityKind.VENDOR, records)


def test_union_find_transitive_partition() -> None:
    a, b, c, d = (rid("a", key) for key in ("1", "2", "3", "4"))

    structure = UnionFind((d, c, b, a))

    structure.union(a, b)
    structure.union(b, c)
    structure.union(a, a)

    assert structure.find(a) == structure.find(c)
    assert structure.components() == ((a, b, c), (d,))


def test_union_find_rejects_unknown_vertex() -> None:
    structure = UnionFind((rid("a", "1"),))

    with pytest.raises(KeyError):
        structure.find(rid("a", "2"))


def test_union_find_rejects_duplicate_vertices() -> None:
    vertex = rid("a", "1")

    with pytest.raises(ValueError):
        UnionFind((vertex, vertex))


def test_transitive_chain_and_singleton() -> None:
    data = dataset(
        "a",
        record("a", "1", "abcde"),
        record("a", "2", "abcdf"),
        record("a", "3", "abxdf"),
        record("a", "4", "zzzzz"),
    )

    policy = MatchingPolicy(threshold=80.0)

    result = review_clusters(
        data,
        None,
        exhaustive_matches(data, policy=policy),
        policy,
    )

    (cluster,) = result.clusters

    assert len(cluster.members) == 3
    assert len(cluster.direct_matches) == 2
    assert cluster.eligible_pair_count == 3
    assert cluster.unlinked_eligible_pairs == 1
    assert cluster.density == pytest.approx(2 / 3)
    assert not cluster.complete_within_scope
    assert result.singletons == (rid("a", "4"),)


def test_conflicting_edge_is_retained_inside_component() -> None:
    data = dataset(
        "a",
        record("a", "1", "abcde", "T1"),
        record("a", "2", "abcdf"),
        record("a", "3", "abcde", "T2"),
    )

    policy = MatchingPolicy(threshold=80.0)
    matches = exhaustive_matches(data, policy=policy)

    result = review_clusters(data, None, matches, policy)

    (cluster,) = result.clusters

    assert len(cluster.members) == 3
    assert len(cluster.direct_matches) == 2
    assert len(result.conflicting_matches) == 1

    assert cluster.namespace_conflicts == (NamespaceConflict("SYNTHETIC", ("t1", "t2")),)


def test_indirect_fiscal_conflict_without_direct_candidate() -> None:
    data = dataset(
        "a",
        record("a", "1", "abcde", "T1"),
        record("a", "2", "abcdf"),
        record("a", "3", "abxdf", "T2"),
    )

    policy = MatchingPolicy(threshold=80.0)
    matches = exhaustive_matches(data, policy=policy)

    result = review_clusters(data, None, matches, policy)

    assert not result.conflicting_matches

    (cluster,) = result.clusters

    assert cluster.namespace_conflicts == (NamespaceConflict("SYNTHETIC", ("t1", "t2")),)


def test_conflicting_edge_does_not_merge_components() -> None:
    data = dataset(
        "a",
        record("a", "1", "Alpha", "T1"),
        record("a", "2", "Alpha", "T2"),
    )

    result = review_clusters(data, None, exhaustive_matches(data))

    assert not result.clusters
    assert len(result.singletons) == 2
    assert len(result.conflicting_matches) == 1


def test_cross_scope_density() -> None:
    left = dataset(
        "a",
        record("a", "1", "Alpha"),
        record("a", "2", "Alpha"),
    )

    right = dataset("b", record("b", "1", "Alpha"))

    result = review_clusters(left, right, exhaustive_matches(left, right))

    (cluster,) = result.clusters

    assert cluster.eligible_pair_count == 2
    assert cluster.out_of_scope_pair_count == 1
    assert cluster.density == 1.0
    assert cluster.complete_within_scope

    (multiple,) = result.multiple_candidates

    assert multiple.record_id == rid("b", "1")
    assert multiple.candidates == (rid("a", "1"), rid("a", "2"))


def test_cross_multiplicity_includes_conflicting_candidates() -> None:
    left = dataset("a", record("a", "1", "Alpha", "T1"))

    right = dataset(
        "b",
        record("b", "1", "Alpha", "T1"),
        record("b", "2", "Alpha", "T2"),
    )

    result = review_clusters(left, right, exhaustive_matches(left, right))

    assert len(result.clusters) == 1
    assert result.singletons == (rid("b", "2"),)
    assert len(result.conflicting_matches) == 1

    (multiple,) = result.multiple_candidates

    assert multiple.record_id == rid("a", "1")
    assert multiple.candidates == (rid("b", "1"), rid("b", "2"))


def test_empty_scope() -> None:
    assert review_clusters(dataset("a"), None, ()) == ClusterReview((), (), (), ())


def test_duplicate_candidate_pair_is_rejected() -> None:
    data = dataset(
        "a",
        record("a", "1", "Alpha"),
        record("a", "2", "Alpha"),
    )

    matches = exhaustive_matches(data)

    with pytest.raises(ValueError):
        review_clusters(data, None, matches + matches)


def test_candidate_outside_scope_is_rejected() -> None:
    left = dataset("a", record("a", "1", "Alpha"))
    right = dataset("b", record("b", "1", "Alpha"))

    matches = exhaustive_matches(left, right)

    with pytest.raises(ValueError):
        review_clusters(left, None, matches)


def test_review_is_independent_of_input_order() -> None:
    records = (
        record("a", "3", "Alpha"),
        record("a", "1", "Alpha"),
        record("a", "2", "Alpha"),
    )

    first = dataset("a", *records)
    second = dataset("a", *reversed(records))
    matches = exhaustive_matches(first)

    assert review_clusters(first, None, matches) == review_clusters(second, None, reversed(matches))


def test_invalid_cross_scope_is_rejected() -> None:
    data = dataset("a")

    with pytest.raises(ValueError):
        review_clusters(data, data, ())
