"""Candidate graph components and review-oriented clustering."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from entity_reconciliation.matching import (
    CandidateMatch,
    MatchingPolicy,
    RecordPair,
    prepare_scope,
)
from entity_reconciliation.models import Dataset, RecordId
from entity_reconciliation.normalization import NormalizedTaxIdentifier


def _record_key(record_id: RecordId) -> tuple[str, str]:
    return record_id.dataset_id.value, record_id.value


class UnionFind:
    """Disjoint-set structure over technical record identifiers."""

    def __init__(self, vertices: Iterable[RecordId]) -> None:
        self._parent: dict[RecordId, RecordId] = {}
        self._size: dict[RecordId, int] = {}

        for vertex in vertices:
            if vertex in self._parent:
                raise ValueError("Duplicate Union-Find vertex.")

            self._parent[vertex] = vertex
            self._size[vertex] = 1

    def find(self, vertex: RecordId) -> RecordId:
        """Return the representative of a component."""
        while self._parent[vertex] != vertex:
            self._parent[vertex] = self._parent[self._parent[vertex]]
            vertex = self._parent[vertex]

        return vertex

    def union(self, left: RecordId, right: RecordId) -> RecordId:
        """Join two components."""
        left_root = self.find(left)
        right_root = self.find(right)

        if left_root == right_root:
            return left_root

        if self._size[left_root] < self._size[right_root]:
            left_root, right_root = right_root, left_root

        self._parent[right_root] = left_root
        self._size[left_root] += self._size.pop(right_root)

        return left_root

    def components(self) -> tuple[tuple[RecordId, ...], ...]:
        """Return a deterministic partition."""
        groups: dict[RecordId, list[RecordId]] = defaultdict(list)

        for vertex in self._parent:
            groups[self.find(vertex)].append(vertex)

        components = [tuple(sorted(members, key=_record_key)) for members in groups.values()]

        return tuple(sorted(components, key=lambda members: _record_key(members[0])))


@dataclass(frozen=True, slots=True)
class NamespaceConflict:
    namespace: str
    values: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CandidateCluster:
    members: tuple[RecordId, ...]
    direct_matches: tuple[CandidateMatch, ...]
    eligible_pair_count: int
    out_of_scope_pair_count: int
    namespace_conflicts: tuple[NamespaceConflict, ...]

    @property
    def density(self) -> float:
        return len(self.direct_matches) / self.eligible_pair_count

    @property
    def unlinked_eligible_pairs(self) -> int:
        return self.eligible_pair_count - len(self.direct_matches)

    @property
    def complete_within_scope(self) -> bool:
        return self.unlinked_eligible_pairs == 0


@dataclass(frozen=True, slots=True)
class MultipleCandidates:
    record_id: RecordId
    candidates: tuple[RecordId, ...]


@dataclass(frozen=True, slots=True)
class ClusterReview:
    clusters: tuple[CandidateCluster, ...]
    singletons: tuple[RecordId, ...]
    conflicting_matches: tuple[CandidateMatch, ...]
    multiple_candidates: tuple[MultipleCandidates, ...]


def _namespace_conflicts(
    members: tuple[RecordId, ...],
    tax_by_id: dict[RecordId, NormalizedTaxIdentifier | None],
) -> tuple[NamespaceConflict, ...]:
    values: dict[str, set[str]] = defaultdict(set)

    for member in members:
        tax_id = tax_by_id[member]

        if tax_id is not None and tax_id.namespace is not None:
            values[tax_id.namespace].add(tax_id.value)

    return tuple(
        NamespaceConflict(namespace, tuple(sorted(identifiers)))
        for namespace, identifiers in sorted(values.items())
        if len(identifiers) > 1
    )


def review_clusters(
    left: Dataset,
    right: Dataset | None,
    matches: Iterable[CandidateMatch],
    policy: MatchingPolicy | None = None,
) -> ClusterReview:
    """Organize pairwise evidence without confirming or merging entities."""
    active_policy = policy if policy is not None else MatchingPolicy()
    source, target = prepare_scope(left, right, active_policy)

    left_ids = {record.record_id for record in source}

    right_ids = {record.record_id for record in target} if target is not None else None

    scope_ids = left_ids if right_ids is None else left_ids | right_ids

    tax_by_id = {record.record_id: record.tax_id for record in (*source, *(target or ()))}

    structure = UnionFind(scope_ids)
    seen: set[RecordPair] = set()

    admissible: list[CandidateMatch] = []
    conflicting: list[CandidateMatch] = []

    adjacency: dict[RecordId, set[RecordId]] = defaultdict(set)

    for match in matches:
        pair = match.pair
        a, b = pair.first, pair.second

        if pair in seen:
            raise ValueError("Duplicate candidate pair.")

        seen.add(pair)

        if right_ids is None:
            valid = a in left_ids and b in left_ids
        else:
            valid = (a in left_ids and b in right_ids) or (b in left_ids and a in right_ids)

        if not valid:
            raise ValueError("Candidate pair is outside the clustering scope.")

        if right_ids is not None:
            adjacency[a].add(b)
            adjacency[b].add(a)

        if match.conflicting:
            conflicting.append(match)
        else:
            admissible.append(match)
            structure.union(a, b)

    components = structure.components()

    member_to_component = {
        member: index for index, members in enumerate(components) for member in members
    }

    direct_by_component: dict[int, list[CandidateMatch]] = defaultdict(list)

    for match in admissible:
        index = member_to_component[match.pair.first]

        if index != member_to_component[match.pair.second]:
            raise RuntimeError("Union-Find component invariant violated.")

        direct_by_component[index].append(match)

    clusters: list[CandidateCluster] = []
    singletons: list[RecordId] = []

    for index, members in enumerate(components):
        size = len(members)

        if size == 1:
            singletons.append(members[0])
            continue

        all_pairs = size * (size - 1) // 2

        if right_ids is None:
            eligible_pairs = all_pairs
        else:
            left_count = sum(member in left_ids for member in members)
            eligible_pairs = left_count * (size - left_count)

        direct_matches = tuple(
            sorted(
                direct_by_component[index],
                key=lambda match: match.pair.sort_key(),
            )
        )

        clusters.append(
            CandidateCluster(
                members=members,
                direct_matches=direct_matches,
                eligible_pair_count=eligible_pairs,
                out_of_scope_pair_count=all_pairs - eligible_pairs,
                namespace_conflicts=_namespace_conflicts(members, tax_by_id),
            )
        )

    multiple = tuple(
        MultipleCandidates(
            record_id=record_id,
            candidates=tuple(sorted(candidates, key=_record_key)),
        )
        for record_id, candidates in sorted(
            adjacency.items(),
            key=lambda item: _record_key(item[0]),
        )
        if len(candidates) > 1
    )

    return ClusterReview(
        clusters=tuple(clusters),
        singletons=tuple(singletons),
        conflicting_matches=tuple(sorted(conflicting, key=lambda match: match.pair.sort_key())),
        multiple_candidates=multiple,
    )
