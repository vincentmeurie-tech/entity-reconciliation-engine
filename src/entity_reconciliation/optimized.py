"""Conservative candidate selection for token-sort Indel matching."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

from entity_reconciliation.indexing import exact_pairs_from_prepared
from entity_reconciliation.matching import (
    CandidateMatch,
    MatchingPolicy,
    PreparedRecord,
    check_candidate_limit,
    evaluate_pair,
    prepare_scope,
)
from entity_reconciliation.models import Dataset, RecordId

type CharacterToken = tuple[str, int]


@dataclass(frozen=True, slots=True)
class OptimizationStats:
    possible_pairs: int
    exact_seed_pairs: int
    prefix_candidate_pairs: int
    length_rejected: int
    histogram_rejected: int
    fallback_pairs: int
    evaluated_pairs: int
    similarity_comparisons: int


@dataclass(frozen=True, slots=True)
class OptimizedResult:
    matches: tuple[CandidateMatch, ...]
    stats: OptimizationStats


@dataclass(frozen=True, slots=True)
class _Bound:
    numerator: int
    denominator: int

    @classmethod
    def from_threshold(cls, threshold: float) -> _Bound:
        # A conservative margin avoids rejecting a boundary score
        # because of floating-point rounding in the native scorer.
        effective = max(0.0, threshold - 1e-9)
        numerator, denominator = effective.as_integer_ratio()

        return cls(numerator, denominator)

    def minimum_overlap(self, length: int) -> int:
        divisor = 200 * self.denominator - self.numerator
        numerator = length * self.numerator

        return (numerator + divisor - 1) // divisor

    def allows(self, overlap: int, total_length: int) -> bool:
        return 200 * overlap * self.denominator >= self.numerator * total_length


@dataclass(frozen=True, slots=True)
class _NameProfile:
    length: int
    histogram: Counter[str]
    tokens: tuple[CharacterToken, ...]


def _profiles(
    records: tuple[PreparedRecord, ...],
) -> dict[int, _NameProfile]:
    profiles: dict[int, _NameProfile] = {}

    for index, record in enumerate(records):
        name = record.name

        if name is None or not name.isascii() or not name.isprintable():
            continue

        histogram = Counter(name)

        tokens = tuple(
            (char, occurrence)
            for char, count in histogram.items()
            for occurrence in range(1, count + 1)
        )

        profiles[index] = _NameProfile(len(name), histogram, tokens)

    return profiles


def _prefix(
    profile: _NameProfile,
    bound: _Bound,
    frequency: Counter[CharacterToken],
) -> tuple[CharacterToken, ...]:
    ordered = sorted(
        profile.tokens,
        key=lambda token: (frequency[token], token),
    )

    length = profile.length - bound.minimum_overlap(profile.length) + 1

    return tuple(ordered[:length])


def _histogram_intersection(
    first: _NameProfile,
    second: _NameProfile,
) -> int:
    left, right = first.histogram, second.histogram

    if len(left) > len(right):
        left, right = right, left

    return sum(min(count, right.get(char, 0)) for char, count in left.items())


def optimized_matches(
    left: Dataset,
    right: Dataset | None = None,
    policy: MatchingPolicy | None = None,
    *,
    max_candidates: int | None = None,
) -> OptimizedResult:
    """Select conservative candidates and retain complete pairwise evidence."""
    active_policy = policy if policy is not None else MatchingPolicy()
    source, target = prepare_scope(left, right, active_policy)

    intra_dataset = target is None
    search = source if target is None else target

    possible_pairs = (
        len(source) * (len(source) - 1) // 2 if intra_dataset else len(source) * len(search)
    )

    exact = exact_pairs_from_prepared(source, target, active_policy, max_candidates=max_candidates)

    by_id = {record.record_id: record for record in (*source, *(target or ()))}

    exact_neighbours: dict[RecordId, set[RecordId]] = defaultdict(set)

    results: list[CandidateMatch] = []
    evaluated = 0
    comparisons = 0

    def evaluate(first: PreparedRecord, second: PreparedRecord) -> bool:
        nonlocal evaluated, comparisons

        evaluated += 1

        if first.name is not None and second.name is not None:
            comparisons += 1

        result = evaluate_pair(first, second, active_policy)

        if result is None:
            return False

        results.append(result)
        if max_candidates is not None:
            check_candidate_limit(len(results), max_candidates)
        return True

    for pair in exact:
        exact_neighbours[pair.first].add(pair.second)
        exact_neighbours[pair.second].add(pair.first)

        if not evaluate(by_id[pair.first], by_id[pair.second]):
            raise RuntimeError("Exact candidate did not satisfy matching policy.")

    bound = _Bound.from_threshold(active_policy.threshold)

    source_profiles = _profiles(source)

    search_profiles = source_profiles if intra_dataset else _profiles(search)

    frequency: Counter[CharacterToken] = Counter()

    for profile in source_profiles.values():
        frequency.update(profile.tokens)

    if not intra_dataset:
        for profile in search_profiles.values():
            frequency.update(profile.tokens)

    postings: dict[CharacterToken, list[int]] = defaultdict(list)

    if bound.numerator > 0:
        for index, profile in search_profiles.items():
            for token in _prefix(profile, bound, frequency):
                postings[token].append(index)

    named_targets = [index for index, record in enumerate(search) if record.name is not None]

    fallback_targets = [index for index in named_targets if index not in search_profiles]

    prefix_candidates = 0
    length_rejected = 0
    histogram_rejected = 0
    fallback_pairs = 0

    for i, first in enumerate(source):
        if first.name is None:
            continue

        source_profile = source_profiles.get(i)
        neighbours = exact_neighbours.get(first.record_id, set())

        candidate_indices: list[int] | set[int]

        if source_profile is None or bound.numerator == 0:
            candidate_indices = named_targets

        else:
            candidate_indices = set(fallback_targets)

            for token in _prefix(source_profile, bound, frequency):
                candidate_indices.update(postings.get(token, []))

        for j in candidate_indices:
            if intra_dataset and j <= i:
                continue

            second = search[j]

            if second.record_id in neighbours:
                continue

            other = search_profiles.get(j)

            if source_profile is None or other is None:
                fallback_pairs += 1
                evaluate(first, second)
                continue

            prefix_candidates += 1
            total_length = source_profile.length + other.length

            if not bound.allows(
                min(source_profile.length, other.length),
                total_length,
            ):
                length_rejected += 1
                continue

            if not bound.allows(
                _histogram_intersection(source_profile, other),
                total_length,
            ):
                histogram_rejected += 1
                continue

            evaluate(first, second)

    return OptimizedResult(
        matches=tuple(sorted(results, key=lambda match: match.pair.sort_key())),
        stats=OptimizationStats(
            possible_pairs=possible_pairs,
            exact_seed_pairs=len(exact),
            prefix_candidate_pairs=prefix_candidates,
            length_rejected=length_rejected,
            histogram_rejected=histogram_rejected,
            fallback_pairs=fallback_pairs,
            evaluated_pairs=evaluated,
            similarity_comparisons=comparisons,
        ),
    )
