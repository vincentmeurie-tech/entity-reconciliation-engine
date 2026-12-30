from collections import defaultdict
from itertools import combinations
from random import Random

from hypothesis import given, settings
from hypothesis import strategies as st

from entity_reconciliation.clustering import UnionFind, review_clusters
from entity_reconciliation.matching import exhaustive_matches
from entity_reconciliation.models import DatasetId, RecordId
from entity_reconciliation.synthetic import SyntheticConfig, generate


@settings(max_examples=100, derandomize=True, deadline=None)
@given(seed=st.integers(min_value=0, max_value=100_000))
def test_union_find_agrees_with_graph_traversal(seed: int) -> None:
    rng = Random(seed)

    vertices = tuple(RecordId(DatasetId("graph"), str(index)) for index in range(rng.randrange(16)))

    edges = [(a, b) for a, b in combinations(vertices, 2) if rng.random() < 0.3]

    adjacency: dict[RecordId, set[RecordId]] = defaultdict(set)

    for a, b in edges:
        adjacency[a].add(b)
        adjacency[b].add(a)

    unseen = set(vertices)
    expected: set[frozenset[RecordId]] = set()

    while unseen:
        start = unseen.pop()
        pending = [start]
        component = {start}

        while pending:
            vertex = pending.pop()

            for neighbour in adjacency[vertex]:
                if neighbour in unseen:
                    unseen.remove(neighbour)
                    component.add(neighbour)
                    pending.append(neighbour)

        expected.add(frozenset(component))

    structure = UnionFind(vertices)
    rng.shuffle(edges)

    for a, b in edges:
        structure.union(a, b)

    assert {frozenset(component) for component in structure.components()} == expected


@settings(max_examples=40, derandomize=True, deadline=None)
@given(seed=st.integers(min_value=0, max_value=100_000))
def test_clustering_preserves_records_and_evidence(seed: int) -> None:
    batch = generate(
        SyntheticConfig(
            seed=seed,
            entity_count=12,
            local_entities_per_replica=2,
        )
    )

    left = batch.reference

    for right in (None, batch.replicas[0]):
        matches = exhaustive_matches(left, right)
        review = review_clusters(left, right, matches)

        expected_records = {record.record_id for record in left.records}

        if right is not None:
            expected_records.update(record.record_id for record in right.records)

        observed_records = [
            member for cluster in review.clusters for member in cluster.members
        ] + list(review.singletons)

        assert set(observed_records) == expected_records
        assert len(observed_records) == len(expected_records)

        admissible = [match for cluster in review.clusters for match in cluster.direct_matches]

        observed_matches = admissible + list(review.conflicting_matches)

        assert set(observed_matches) == set(matches)
        assert len(observed_matches) == len(matches)

        assert all(not match.conflicting for match in admissible)
        assert all(match.conflicting for match in review.conflicting_matches)

        for cluster in review.clusters:
            assert 0.0 < cluster.density <= 1.0
            assert cluster.unlinked_eligible_pairs >= 0
