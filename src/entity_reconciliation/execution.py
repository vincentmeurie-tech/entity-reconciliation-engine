"""Operational orchestration of existing reconciliation algorithms."""

from dataclasses import dataclass

from entity_reconciliation.adapters import ImportResult
from entity_reconciliation.clustering import ClusterReview, review_clusters
from entity_reconciliation.configuration import (
    JobConfig,
    MatchingStrategy,
    Operation,
)
from entity_reconciliation.indexing import exact_pairs_from_prepared
from entity_reconciliation.matching import (
    CandidateMatch,
    MatchingPolicy,
    evaluate_pair,
    exhaustive_matches,
    prepare_scope,
)
from entity_reconciliation.models import Dataset
from entity_reconciliation.optimized import (
    OptimizationStats,
    optimized_matches,
)
from entity_reconciliation.replication import (
    ReplicationPolicy,
    ReplicationReport,
    audit_replication,
)


@dataclass(frozen=True, slots=True)
class MatchingExecution:
    operation: Operation
    source: ImportResult
    target: ImportResult | None
    strategy: MatchingStrategy
    policy: MatchingPolicy
    matches: tuple[CandidateMatch, ...]
    review: ClusterReview
    possible_pairs: int
    evaluated_pairs: int
    optimization_stats: OptimizationStats | None


@dataclass(frozen=True, slots=True)
class ReplicationExecution:
    source: ImportResult
    target: ImportResult
    policy: ReplicationPolicy
    report: ReplicationReport


type ExecutionResult = MatchingExecution | ReplicationExecution


def _exact_matches(
    source: Dataset,
    target: Dataset | None,
    policy: MatchingPolicy,
) -> tuple[CandidateMatch, ...]:
    left, right = prepare_scope(source, target, policy)
    pairs = exact_pairs_from_prepared(left, right, policy)

    indexed = {record.record_id: record for record in (*left, *(right or ()))}

    matches: list[CandidateMatch] = []

    for pair in pairs:
        match = evaluate_pair(
            indexed[pair.first],
            indexed[pair.second],
            policy,
        )

        if match is None:
            raise RuntimeError("Exact candidate has no matching evidence.")

        matches.append(match)

    return tuple(sorted(matches, key=lambda item: item.pair.sort_key()))


def execute(config: JobConfig) -> ExecutionResult:
    """Load input datasets and delegate to the selected algorithm."""
    source = config.source.load()

    target = config.target.load() if config.target is not None else None

    if config.operation is Operation.DEDUPLICATE:
        if target is not None:
            raise ValueError("Deduplication requires one dataset.")

    elif target is None:
        raise ValueError("Cross-dataset operations require two datasets.")

    if config.operation is Operation.REPLICATION:
        if target is None:
            raise ValueError("Replication requires a target dataset.")

        report = audit_replication(
            source.dataset,
            target.dataset,
            config.replication,
        )

        return ReplicationExecution(
            source=source,
            target=target,
            policy=config.replication,
            report=report,
        )

    left = source.dataset
    right = target.dataset if target is not None else None

    size = len(left.records)

    possible_pairs = size * (size - 1) // 2 if right is None else size * len(right.records)

    stats: OptimizationStats | None = None

    if config.strategy is MatchingStrategy.EXACT:
        matches = _exact_matches(left, right, config.matching)
        evaluated_pairs = len(matches)

    elif config.strategy is MatchingStrategy.OPTIMIZED:
        optimized = optimized_matches(
            left,
            right,
            config.matching,
        )

        matches = optimized.matches
        stats = optimized.stats
        evaluated_pairs = stats.evaluated_pairs

    else:
        matches = exhaustive_matches(
            left,
            right,
            config.matching,
        )

        evaluated_pairs = possible_pairs

    review = review_clusters(
        left,
        right,
        matches,
        config.matching,
    )

    return MatchingExecution(
        operation=config.operation,
        source=source,
        target=target,
        strategy=config.strategy,
        policy=config.matching,
        matches=matches,
        review=review,
        possible_pairs=possible_pairs,
        evaluated_pairs=evaluated_pairs,
        optimization_stats=stats,
    )
